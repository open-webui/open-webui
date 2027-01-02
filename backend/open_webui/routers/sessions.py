"""Human session routes for browsers and native clients."""

import base64
import datetime as dt
import hashlib
import hmac
import time
from urllib.parse import urlencode, urlsplit, urlunsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from open_webui.config import BROWSER_SESSION_IDLE_SECONDS
from open_webui.models.auth_sessions import AuthSession, AuthSessions
from open_webui.routers.mfa import MfaRoute
from open_webui.utils.auth import (
    create_token,
    decode_token,
    get_http_authorization_cred,
    get_human_user,
    require_recent_auth,
    revoke_session,
    verification_methods,
    verify_proof,
)
from open_webui.utils.rate_limit import RateLimiter
from open_webui.utils.session_binding import BrowserProof
from open_webui.utils.sessions import (
    REFRESH_COOKIE,
    credentials,
    digest,
    is_browser_request,
    require_bearer_sessions,
    require_same_origin,
    rotate_session,
    session_expiry,
    set_browser_cookies,
    start_session,
)
from pydantic import BaseModel, ConfigDict, Field, field_validator

router = APIRouter(route_class=MfaRoute)
limiter = RateLimiter(limit=30, window=60)


class SessionForm(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)


class AuthorizationRequest(SessionForm):
    redirect_uri: str = Field(max_length=2048)
    state: str = Field(min_length=32, max_length=256, pattern=r'^[A-Za-z0-9_-]+$')
    code_challenge: str = Field(min_length=43, max_length=43, pattern=r'^[A-Za-z0-9_-]+$')

    @field_validator('redirect_uri')
    @classmethod
    def loopback(cls, value):
        parsed = urlsplit(value)
        try:
            port = parsed.port
        except ValueError:
            raise ValueError('Invalid callback port') from None
        if (
            parsed.scheme != 'http'
            or parsed.hostname != '127.0.0.1'
            or not port
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError('A loopback callback is required')
        return value


class ExchangeForm(BaseModel):
    session_id: UUID
    code: str = Field(max_length=8192)
    code_verifier: str = Field(min_length=43, max_length=128, pattern=r'^[A-Za-z0-9._~-]+$')
    redirect_uri: str = Field(max_length=2048)


class RefreshForm(BaseModel):
    refresh_token: str = Field(max_length=8192)
    request_id: UUID | None = None


def challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()


async def throttle(request, key: str | None = None):
    key = key or (request.client.host if request.client else 'unknown')
    if await limiter.is_limited(getattr(request.app.state, 'redis', None), 'sessions:' + digest(key)):
        raise HTTPException(429, 'Too many login attempts. Try again shortly.')


def require_native_client(request: Request):
    require_bearer_sessions()
    if is_browser_request(request):
        raise HTTPException(403, 'Use the browser session endpoints.')


async def confirm_session_proof(request: Request, proof: dict):
    proof['auth_time'] = await require_recent_auth(request)
    if proof['auth_time'] and proof['auth_method'] in ('oauth', 'trusted_header'):
        proof['auth_time_verified'] = True


@router.post('', dependencies=[Depends(require_native_client)])
async def create_session(form: SessionForm, request: Request, user=Depends(get_human_user)):
    await throttle(request)
    row = await AuthSessions.get(request.state.claims['sid'])
    if row and row.data.get('type') == 'browser':
        raise HTTPException(403, 'Use the browser session endpoints.')
    proof = await verify_proof(request.state.claims)
    await confirm_session_proof(request, proof)
    return await start_session(user.id, proof, name=form.name, renewable=True)


@router.post('/requests', dependencies=[Depends(require_bearer_sessions)])
async def authorization_request(form: AuthorizationRequest, request: Request):
    await throttle(request)
    row = await AuthSessions.create(
        data={
            'name': form.name,
            'authorization': {
                'redirect_uri': form.redirect_uri,
                'state': form.state,
                'code_challenge': form.code_challenge,
            },
        },
        expires_at=int(time.time()) + 600,
    )
    return {'session_id': row.id}


@router.post('/exchange', dependencies=[Depends(require_native_client)])
async def exchange(form: ExchangeForm, request: Request):
    await throttle(request)
    claims = decode_token(form.code)
    row = await AuthSessions.get(str(form.session_id))
    authorization = row.data.get('authorization', {}) if row else {}
    if (
        not claims
        or claims.get('typ') != 'session_code'
        or claims.get('sid') != str(form.session_id)
        or not row
        or row.refresh_token_id is not None
        or row.expires_at <= time.time()
        or claims.get('id') != row.user_id
        or not authorization.get('code_hash')
        or not hmac.compare_digest(authorization['code_hash'], digest(form.code))
        or authorization.get('redirect_uri') != form.redirect_uri
        or not hmac.compare_digest(authorization.get('code_challenge', ''), challenge(form.code_verifier))
    ):
        raise HTTPException(401, 'Invalid or expired login code.')
    proof = await verify_proof(claims)
    values = dict(
        refresh_token_id=str(uuid4()),
        expires_at=await session_expiry(),
        data={key: value for key, value in row.data.items() if key != 'authorization'},
    )
    if not await AuthSessions.change(
        row.id,
        [
            AuthSession.refresh_token_id.is_(None),
            AuthSession.user_id == row.user_id,
            AuthSession.data['authorization']['code_hash'].as_string() == authorization['code_hash'],
            AuthSession.expires_at > int(time.time()),
        ],
        **values,
    ):
        raise HTTPException(401, 'Login code has already been consumed.')
    return credentials(row.model_copy(update=values), proof)


@router.post('/refresh', dependencies=[Depends(require_native_client)])
async def refresh(form: RefreshForm, request: Request):
    await throttle(request)
    return await rotate_session(form.refresh_token, form.request_id, browser=False)


class BrowserRefreshForm(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_id: UUID
    proof: BrowserProof | None = None
    socket_id: str | None = Field(default=None, min_length=1, max_length=128)


@router.post('/refresh/browser')
async def refresh_browser(form: BrowserRefreshForm, request: Request, response: Response):
    await require_same_origin(request)
    token = request.cookies.get(REFRESH_COOKIE)
    if not token:
        # An ordinary visit to the sign-in page has no session to resume.
        return None
    # Every page load renews, so limit each session rather than a shared address.
    await throttle(request, (decode_token(token) or {}).get('sid'))
    result = await rotate_session(
        token, form.request_id, browser=True, browser_proof=form.proof, socket_id=form.socket_id
    )
    set_browser_cookies(request, response, result)
    return {'expires_at': result['expires_at']}


@router.post('/activity', status_code=204)
async def record_browser_activity(request: Request, user=Depends(get_human_user)):
    await require_same_origin(request)
    if not request.cookies.get('token') or get_http_authorization_cred(request.headers.get('authorization')):
        raise HTTPException(403, 'A browser session is required.')
    if BROWSER_SESSION_IDLE_SECONDS > 0:
        if not await AuthSessions.record_activity(request.state.claims['sid'], user.id):
            raise HTTPException(401, 'Session expired or revoked.')


@router.get('')
async def list_sessions(user=Depends(get_human_user)):
    return await AuthSessions.list(user.id)


@router.get('/{session_id}/request', dependencies=[Depends(require_bearer_sessions)])
async def request_info(session_id: UUID, user=Depends(get_human_user)):
    row = await AuthSessions.get(str(session_id))
    if not row or 'authorization' not in row.data or row.refresh_token_id is not None or row.expires_at <= time.time():
        raise HTTPException(404, 'Login request expired.')
    return {'name': row.data['name'], 'expires_at': row.expires_at}


@router.post('/{session_id}/login', dependencies=[Depends(require_bearer_sessions)], status_code=204)
async def begin_device_login(session_id: UUID, request: Request):
    # Remember the exact PKCE request in this browser *before* leaving for SSO.
    await require_same_origin(request)
    await throttle(request)
    row = await AuthSessions.get(str(session_id))
    if not row or row.user_id or 'authorization' not in row.data or row.expires_at <= time.time():
        raise HTTPException(404, 'Login request expired.')
    request.session['device_login'] = {'id': row.id, 'started_ns': time.time_ns()}


async def is_direct_device_login(request: Request, session_id: UUID, proof: dict) -> bool:
    # Some IdPs cannot attest to auth_time. They can sign in to this one
    # device with explicit approval, never confer general recent-auth status.
    intent = request.session.get('device_login')
    if (
        not intent
        or intent.get('id') != str(session_id)
        or proof['auth_method'] not in ('oauth', 'trusted_header')
        or proof['auth_time'] != 0
        or get_http_authorization_cred(request.headers.get('authorization'))
        or not request.cookies.get('token')
    ):
        return False
    await require_same_origin(request)
    browser = await AuthSessions.get(request.state.claims['sid'])
    return bool(
        browser
        and browser.data.get('type') == 'browser'
        and browser.data.get('sso_callback_ns', 0) > intent['started_ns']
    )


@router.post('/{session_id}/authorize', dependencies=[Depends(require_bearer_sessions)])
async def authorize(session_id: UUID, request: Request, user=Depends(get_human_user), confirm: bool = False):
    await throttle(request)
    proof = await verify_proof(request.state.claims)
    direct_login = await is_direct_device_login(request, session_id, proof)
    row = await AuthSessions.get(str(session_id))
    authorization = row.data.get('authorization', {}) if row else {}
    if (
        not row
        or row.refresh_token_id is not None
        or row.user_id is not None
        or row.expires_at <= time.time()
        or not authorization
        or authorization.get('code_hash')
    ):
        raise HTTPException(409, 'Login request expired or already authorized.')
    if direct_login:
        intent = request.session['device_login']
        sid = request.state.claims['sid']
        if not confirm or intent.get('sid') != sid:
            request.session['device_login'] = {**intent, 'sid': sid}
            raise HTTPException(403, {'code': 'confirm_device_login', 'name': row.data['name']})
    elif not confirm:
        options = await verification_methods(request, user)
        if not options['password'] and not options['factor'] and not options['providers']:
            await require_recent_auth(request)
        raise HTTPException(403, {'code': 'confirm_device_login', 'name': row.data['name']})
    else:
        await confirm_session_proof(request, proof)
    code = create_token({'typ': 'session_code', 'id': user.id, 'sid': row.id, **proof}, dt.timedelta(seconds=60))
    if not await AuthSessions.change(
        row.id,
        [
            AuthSession.refresh_token_id.is_(None),
            AuthSession.user_id.is_(None),
            AuthSession.data['authorization']['code_hash'].as_string().is_(None),
            AuthSession.expires_at > int(time.time()),
        ],
        user_id=user.id,
        data={**row.data, 'authorization': {**authorization, 'code_hash': digest(code)}},
    ):
        raise HTTPException(409, 'Login request changed.')
    if request.session.get('device_login', {}).get('id') == row.id:
        request.session.pop('device_login')
    callback = urlsplit(authorization['redirect_uri'])
    return {
        'redirect_uri': urlunsplit(callback._replace(query=urlencode({'code': code, 'state': authorization['state']})))
    }


@router.delete('/{session_id}')
async def revoke(session_id: UUID, user=Depends(get_human_user)):
    if not await revoke_session(str(session_id), user.id):
        raise HTTPException(404, 'Session not found.')
    return {'status': True}
