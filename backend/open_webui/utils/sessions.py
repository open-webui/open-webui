"""Issue and rotate credentials for human sessions. Only native clients receive refresh tokens in JSON."""

import hashlib
import hmac
import time
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import jwt
from fastapi import HTTPException, Request, Response
from open_webui.config import BROWSER_SESSION_MAX_AGE_KEY
from open_webui.env import WEBUI_AUTH_COOKIE_SAME_SITE, WEBUI_AUTH_COOKIE_SECURE
from open_webui.models.auth_sessions import AuthSession, AuthSessions
from open_webui.models.config import Config
from open_webui.utils.auth import ALGORITHM, SESSION_SECRET, create_token, decode_token, get_token_user
from open_webui.utils.misc import parse_duration

REFRESH_COOKIE = 'refresh_token'
AUTH_PATH = '/api/v1/auths'
ACCESS_LIFETIME = 15 * 60
PROOF_KEYS = ('auth_time', 'auth_method', 'session_stamp', 'mfa_verified')


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


async def idle_expiry():
    duration = parse_duration(await Config.get('auth.session_expiry'))
    if duration is None or duration.total_seconds() < 1:
        raise ValueError('SESSION_EXPIRES_IN must be at least 1 second')
    return int(time.time()) + int(duration.total_seconds())


async def verify_proof(claims, request, *, browser=False):
    # Codes and refresh tokens are never passed to ordinary API authentication.
    proof = {key: claims.get(key) for key in PROOF_KEYS}
    user_id = claims.get('id')
    if not user_id or not isinstance(proof['auth_time'], int) or not proof['auth_method']:
        raise HTTPException(401, 'Sign in again.')
    user = await get_token_user(
        {'id': user_id, 'typ': 'session', 'iat': claims.get('iat'), **proof},
        getattr(request.app.state, 'redis', None),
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
    data = {'name': name}
    expires_at = await idle_expiry()
    if browser:
        data['type'] = 'browser'
        # Keep existing deployments' browser sign-in deadline across rotations.
        lifetime = parse_duration(await Config.get(BROWSER_SESSION_MAX_AGE_KEY))
        if lifetime:
            data['deadline'] = int(time.time() + lifetime.total_seconds())
            expires_at = min(expires_at, data['deadline'])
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


async def require_same_origin(request: Request):
    # Fetch Metadata is supplied by the browser, including behind a reverse proxy.
    site = request.headers.get('sec-fetch-site')
    origin = request.headers.get('origin')
    if site == 'same-origin' and origin and origin != 'null':
        return
    expected = urlsplit(await Config.get('webui.url') or str(request.base_url))
    if site or origin != f'{expected.scheme}://{expected.netloc}':
        raise HTTPException(403, 'Invalid request origin.')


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
        expiry = await idle_expiry()
        if 'deadline' in data:
            expiry = min(expiry, data['deadline'])
        values = dict(refresh_token_id=str(uuid4()), expires_at=expiry, data=data)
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
