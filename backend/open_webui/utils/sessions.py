"""Issue and rotate credentials for human sessions. Only native clients receive credentials in JSON."""

import hashlib
import hmac
import time
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import jwt
from fastapi import HTTPException, Request, Response
from open_webui.config import BROWSER_SESSION_MAX_AGE_KEY, SESSION_MAX_AGE_KEY
from open_webui.env import ENABLE_BEARER_SESSIONS, WEBUI_AUTH_COOKIE_SAME_SITE, WEBUI_AUTH_COOKIE_SECURE
from open_webui.models.auth_sessions import AuthSession, AuthSessions
from open_webui.models.config import Config
from open_webui.utils.auth import ALGORITHM, SESSION_SECRET, create_token, decode_token, get_token_user
from open_webui.utils.misc import parse_duration
from starlette.requests import HTTPConnection

REFRESH_COOKIE = 'refresh_token'
AUTH_PATH = '/api/v1/auths'
ACCESS_LIFETIME = 15 * 60
PROOF_KEYS = ('auth_time', 'auth_method', 'session_stamp', 'mfa_verified')


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def require_bearer_sessions():
    if not ENABLE_BEARER_SESSIONS:
        raise HTTPException(403, 'Bearer sessions are disabled.')


async def session_expiry(*, browser=False) -> int:
    """Set the deadline once, when the session is issued."""
    duration = parse_duration(await Config.get(BROWSER_SESSION_MAX_AGE_KEY)) if browser else None
    if duration is None:
        duration = parse_duration(await Config.get(SESSION_MAX_AGE_KEY))
    if duration is None or duration.total_seconds() < 1:
        raise ValueError('Session max age must be at least 1 second')
    return int(time.time()) + int(duration.total_seconds())


async def verify_proof(claims, request, *, browser=False):
    # Codes and refresh tokens are never passed to ordinary API authentication.
    proof = {key: claims.get(key) for key in PROOF_KEYS}
    user_id = claims.get('id')
    if not user_id or not isinstance(proof['auth_time'], int) or not proof['auth_method']:
        raise HTTPException(401, 'Sign in again.')
    user = await get_token_user(
        {
            'id': user_id,
            'typ': 'session',
            'sid': claims.get('sid') if browser else None,
            'iat': claims.get('iat'),
            **proof,
        },
        getattr(request.app.state, 'redis', None),
        via_cookie=browser,
    )
    if not user:
        raise HTTPException(401, 'Sign in again.')
    if not browser and user.role not in ('user', 'admin'):
        raise HTTPException(403, 'Account approval is required.')
    return proof


def credentials(row, proof, refresh_issued_at=None):
    now = int(time.time())
    access_expiry = min(now + ACCESS_LIFETIME, row.expires_at)
    access = create_token(
        {'id': row.user_id, 'sid': row.id, 'typ': 'session', 'exp': access_expiry, **proof},
    )
    refresh = jwt.encode(
        {
            'id': row.user_id,
            'sid': row.id,
            'typ': 'refresh',
            **proof,
            'jti': row.refresh_token_id,
            'iat': now if refresh_issued_at is None else refresh_issued_at,
            'exp': row.expires_at,
        },
        SESSION_SECRET,
        algorithm=ALGORITHM,
    )
    return {
        'session_id': row.id,
        'token': access,
        'token_type': 'Bearer',
        'expires_at': access_expiry,
        'refresh_token': refresh,
        'refresh_expires_at': row.expires_at,
    }


async def start_session(user_id, proof, *, name, browser=False):
    if not browser:
        require_bearer_sessions()
    data = {'name': name}
    expires_at = await session_expiry(browser=browser)
    if browser:
        data['type'] = 'browser'
    row = await AuthSessions.create(user_id=user_id, data=data, expires_at=expires_at, refresh_token_id=str(uuid4()))
    return credentials(row, proof)


def set_browser_cookies(request: Request, response: Response, result: dict):
    now = int(time.time())
    options = dict(
        httponly=True,
        secure=WEBUI_AUTH_COOKIE_SECURE or request.url.scheme == 'https',
        samesite=WEBUI_AUTH_COOKIE_SAME_SITE,
    )
    # Same-origin media and file requests cannot attach a bearer header.
    response.set_cookie('token', result['token'], max_age=result['expires_at'] - now, **options)
    response.set_cookie(
        REFRESH_COOKIE, result['refresh_token'], path=AUTH_PATH, max_age=result['refresh_expires_at'] - now, **options
    )
    response.headers['Cache-Control'] = 'no-store'


def clear_browser_cookies(response: Response):
    response.delete_cookie('token')
    response.delete_cookie(REFRESH_COOKIE, path=AUTH_PATH)


def has_session_cookie(request: HTTPConnection) -> bool:
    return any(key in request.cookies for key in ('token', REFRESH_COOKIE, 'mfa_challenge'))


def is_browser_request(request: HTTPConnection) -> bool:
    # Fetch Metadata and Origin are set by the browser. Cookie credentials must
    # never be convertible into bearer credentials by choosing a different header.
    return (
        any(key in request.headers for key in ('sec-fetch-site', 'sec-fetch-mode', 'origin', 'referer'))
        or request.headers.get('x-webui-client') == 'browser'
        or has_session_cookie(request)
    )


async def same_origin(request: HTTPConnection) -> bool:
    site = request.headers.get('sec-fetch-site')
    origin = request.headers.get('origin')
    if site == 'same-origin' and origin != 'null':
        return True
    if site or not origin or origin == 'null':
        return False
    # WebSocket handshakes use an HTTP(S) Origin, including on WSS.
    expected = urlsplit(await Config.get('webui.url') or str(request.base_url))
    scheme = {'ws': 'http', 'wss': 'https'}.get(expected.scheme, expected.scheme)
    return origin == f'{scheme}://{expected.netloc}'


async def require_same_origin(request: Request):
    if not await same_origin(request):
        raise HTTPException(403, 'Invalid request origin.')


async def socket_token(connection: HTTPConnection, bearer: str | None) -> str | None:
    if bearer:
        return bearer if isinstance(bearer, str) else None
    cookie = connection.cookies.get('token')
    if cookie and await same_origin(connection):
        return cookie
    return None


async def rotate_session(request: Request, token: str, request_id: UUID | None, *, browser: bool):
    claims = decode_token(token)
    if not claims or claims.get('typ') != 'refresh' or not claims.get('jti') or not claims.get('sid'):
        raise HTTPException(401, 'Invalid refresh token.')
    session_id, token_id = claims['sid'], claims['jti']
    row = await AuthSessions.get(session_id)
    if not row or row.user_id != claims.get('id') or row.expires_at <= time.time():
        raise HTTPException(401, 'Session expired or revoked.')
    if (row.data.get('type') == 'browser') != browser:
        raise HTTPException(401, 'Invalid refresh token.')
    proof = await verify_proof(claims, request, browser=browser)
    if row.refresh_token_id == token_id:
        issued_at = int(time.time())
        data = {key: value for key, value in row.data.items() if key != 'refresh_retry'}
        if request_id:
            data['refresh_retry'] = {
                'token_hash': digest(token),
                'request_hash': digest(str(request_id)),
                'issued_at': issued_at,
            }
        values = dict(refresh_token_id=str(uuid4()), data=data)
        if await AuthSessions.change(
            row.id,
            [
                AuthSession.user_id == claims['id'],
                AuthSession.refresh_token_id == token_id,
                AuthSession.expires_at > int(time.time()),
            ],
            **values,
        ):
            return credentials(row.model_copy(update=values), proof, issued_at)
        # Another worker may have completed the same request while we were rotating.
        row = await AuthSessions.get(session_id)

    retry = row.data.get('refresh_retry', {}) if row else {}
    if (
        row
        and row.user_id == claims['id']
        and row.refresh_token_id is not None
        and row.expires_at > time.time()
        and request_id
        and (not browser or time.time() - retry.get('issued_at', 0) < 30)
        and hmac.compare_digest(retry.get('token_hash', ''), digest(token))
        and hmac.compare_digest(retry.get('request_hash', ''), digest(str(request_id)))
    ):
        # Only the last rotation is recoverable; token verification still enforces its original expiry.
        return credentials(row, proof, retry['issued_at'])
    # A signed, previously consumed credential outside its retry window is a replay.
    if row and row.user_id == claims['id'] and row.refresh_token_id != token_id:
        await AuthSessions.revoke(session_id, row.user_id)
    raise HTTPException(401, 'Invalid refresh token. Sign in again.')
