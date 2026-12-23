"""Issue and rotate credentials for human sessions. Only native clients receive credentials in JSON."""

import hashlib
import hmac
import logging
import time
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import jwt
from fastapi import HTTPException, Request, Response
from open_webui.config import (
    ACCESS_TOKEN_MAX_AGE_SECONDS,
    BROWSER_SESSION_IDLE_SECONDS,
    BROWSER_SESSION_MAX_AGE_KEY,
    SESSION_MAX_AGE_KEY,
)
from open_webui.env import ENABLE_BEARER_SESSIONS, WEBUI_AUTH_COOKIE_SAME_SITE, WEBUI_AUTH_COOKIE_SECURE
from open_webui.models.auth_sessions import AuthSession, AuthSessions, session_deadline
from open_webui.models.config import Config
from open_webui.utils.auth import (
    ALGORITHM,
    SESSION_SECRET,
    create_token,
    decode_session_token,
    decode_token,
    revoke_session,
    verify_proof,
)
from open_webui.utils.misc import parse_duration
from open_webui.utils.session_binding import BrowserProof, verify_browser_binding
from starlette.requests import HTTPConnection

log = logging.getLogger(__name__)

REFRESH_COOKIE = 'refresh_token'
AUTH_PATH = '/api/v1/auths'


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def require_bearer_sessions():
    if not ENABLE_BEARER_SESSIONS:
        raise HTTPException(403, 'Bearer sessions are disabled.')


async def session_max_age_seconds(browser_override: str | None = None) -> int:
    duration = parse_duration(browser_override) if browser_override is not None else None
    if duration is None:
        duration = parse_duration(await Config.get(SESSION_MAX_AGE_KEY))
    if duration is None or duration.total_seconds() < 1:
        raise ValueError('Session max age must be at least 1 second')
    return int(duration.total_seconds())


async def session_expiry(*, browser=False) -> int:
    """Set the deadline once, when the session is issued."""
    override = await Config.get(BROWSER_SESSION_MAX_AGE_KEY) if browser else None
    max_age = await session_max_age_seconds(override)
    return int(time.time()) + max_age


def credentials(row, proof, refresh_issued_at=None):
    now = int(time.time())
    access_expiry = min(now + ACCESS_TOKEN_MAX_AGE_SECONDS, session_deadline(row))
    if refresh_issued_at is not None:
        retry = row.data.get('refresh_retry', {})
        access_expiry = min(access_expiry, retry.get('access_expires_at', access_expiry))
    access = None
    if 'session_expires_at' not in row.data.get('browser_binding', {}):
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


async def start_session(
    user_id, proof, *, name, browser=False, sso_callback=False, bind_browser=False, renewable: bool = False
):
    if not browser:
        require_bearer_sessions()
    data = {'name': name}
    expires_at = await session_expiry(browser=browser)
    if not renewable:
        expires_at = min(expires_at, int(time.time()) + ACCESS_TOKEN_MAX_AGE_SECONDS)
    if browser:
        data['type'] = 'browser'
        if bind_browser:
            # OAuth redirects and form logins both finish enrollment on first refresh.
            # Abandoned registrations expire quickly, including the database row.
            data['browser_binding'] = {'session_expires_at': expires_at}
            expires_at = min(expires_at, int(time.time()) + 120)
        if sso_callback:
            # Only a browser provider callback may finish a pending native login.
            # This is not an authentication timestamp and refresh never updates it.
            data['sso_callback_ns'] = time.time_ns()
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
    if result['token'] is None:
        response.delete_cookie('token', **options)
        response.headers['X-WebUI-Session-Binding'] = 'required'
    else:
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
    # Plain HTTP polling sends neither header; cross-origin script cannot set a custom header without Origin.
    is_polling = connection.headers.get('x-webui-client') == 'browser' and not any(
        key in connection.headers for key in ('origin', 'sec-fetch-site')
    )
    if cookie and (is_polling or await same_origin(connection)):
        return cookie
    if cookie:
        log.warning('WebSocket sign-in ignored: Origin does not match. Set the WebUI URL or preserve the Host header.')
    return None


async def _refresh_browser_token(
    token: str, request_id: str, socket_id: str | None = None, *, allow_expired: bool = False
) -> str | None:
    claims = decode_session_token(token) if allow_expired else decode_token(token)
    if not claims or claims.get('typ') != 'session' or not claims.get('sid'):
        return None
    row = await AuthSessions.get(claims['sid'])
    if not row or row.user_id != claims.get('id') or row.data.get('type') != 'browser':
        return None
    retry = row.data.get('refresh_retry', {})
    if (
        (socket_id is not None and retry.get('socket_id') != socket_id)
        or time.time() - retry.get('issued_at', 0) >= 30
        or not hmac.compare_digest(retry.get('request_hash', ''), digest(request_id))
    ):
        return None
    expires_at = min(retry.get('access_expires_at', 0), session_deadline(row))
    if expires_at <= time.time():
        return None
    if expires_at <= claims['exp']:
        return token
    return create_token({**claims, 'exp': expires_at})


async def refresh_socket_token(socket_id: str, token: str, request_id: str) -> str | None:
    """Only the cookie socket named by the latest completed rotation may use its deadline."""
    if not socket_id:
        return None
    return await _refresh_browser_token(token, request_id, socket_id)


async def refresh_machine_token(token: str, request_id: str) -> str | None:
    """Only a cookie machine socket carrying the latest completed rotation's request id may renew."""
    return await _refresh_browser_token(token, request_id, allow_expired=True)


def matches_retry(row, token, request_id, browser):
    retry = row.data.get('refresh_retry', {})
    return (
        request_id is not None
        and (not browser or time.time() - retry.get('issued_at', 0) < 30)
        and hmac.compare_digest(retry.get('token_hash', ''), digest(token))
        and hmac.compare_digest(retry.get('request_hash', ''), digest(str(request_id)))
    )


async def commit_rotation(row, proof, token, request_id, browser, public_key, socket_id):
    issued_at = int(time.time())
    data = {key: value for key, value in row.data.items() if key != 'refresh_retry'}
    if request_id:
        data['refresh_retry'] = {
            'token_hash': digest(token),
            'request_hash': digest(str(request_id)),
            'issued_at': issued_at,
        }
    values = dict(refresh_token_id=str(uuid4()), data=data)
    if public_key:
        if 'session_expires_at' in data['browser_binding']:
            values['expires_at'] = data['browser_binding']['session_expires_at']
        data['browser_binding'] = {'public_key': public_key}
    result = credentials(row.model_copy(update=values), proof, issued_at)
    if browser and request_id:
        data['refresh_retry']['access_expires_at'] = result['expires_at']
        if socket_id:
            data['refresh_retry']['socket_id'] = socket_id
    conditions = [
        AuthSession.user_id == row.user_id,
        AuthSession.refresh_token_id == row.refresh_token_id,
        AuthSession.expires_at > issued_at,
    ]
    # With idle expiry enabled, updated_at tracks interaction only. Never
    # overwrite a concurrent activity update with the rotation's snapshot.
    track_idle = browser and BROWSER_SESSION_IDLE_SECONDS > 0
    if track_idle:
        conditions.append(AuthSession.updated_at > issued_at - BROWSER_SESSION_IDLE_SECONDS)
    if await AuthSessions.change(row.id, conditions, touch=not track_idle, **values):
        return result
    return None


async def rotate_session(
    token: str,
    request_id: UUID | None,
    *,
    browser: bool,
    browser_proof: BrowserProof | None = None,
    socket_id: str | None = None,
):
    claims = decode_token(token)
    if not claims or claims.get('typ') != 'refresh' or not claims.get('jti') or not claims.get('sid'):
        raise HTTPException(401, 'Invalid refresh token.')
    session_id, token_id = claims['sid'], claims['jti']
    row = await AuthSessions.get(session_id)
    if not row or row.user_id != claims.get('id') or session_deadline(row) <= time.time():
        raise HTTPException(401, 'Session expired or revoked.')
    if (row.data.get('type') == 'browser') != browser:
        raise HTTPException(401, 'Invalid refresh token.')
    proof = await verify_proof(claims, browser=browser)
    public_key = verify_browser_binding(row, token_id, request_id, browser_proof)

    # A bound retry must consume a fresh challenge by rotating again.
    if row.refresh_token_id == token_id or (public_key and matches_retry(row, token, request_id, browser)):
        result = await commit_rotation(row, proof, token, request_id, browser, public_key, socket_id)
        if result:
            return result
        if public_key:
            raise HTTPException(409, 'Browser session changed. Retry with a fresh challenge.')
        # Another worker may have completed the same request while we were rotating.
        row = await AuthSessions.get(session_id)

    if (
        not public_key
        and row
        and row.user_id == claims['id']
        and row.refresh_token_id is not None
        and session_deadline(row) > time.time()
        and matches_retry(row, token, request_id, browser)
    ):
        # Only the last rotation is recoverable; token verification still enforces its original expiry.
        return credentials(row, proof, row.data['refresh_retry']['issued_at'])
    # A signed, previously consumed credential outside its retry window is a replay.
    if row and row.user_id == claims['id'] and row.refresh_token_id != token_id:
        await revoke_session(session_id, row.user_id)
    raise HTTPException(401, 'Invalid refresh token. Sign in again.')
