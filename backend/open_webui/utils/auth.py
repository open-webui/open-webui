from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import logging
import os
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from threading import Lock
from time import monotonic
from typing import Annotated, Union

import bcrypt
import jwt
import requests
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import BackgroundTasks, Depends, HTTPException, Request, Response, status
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.security.utils import get_authorization_scheme_param
from open_webui.constants import ERROR_MESSAGES
from open_webui.env import (
    DATABASE_USER_ACTIVE_STATUS_UPDATE_INTERVAL,
    ENABLE_BEARER_SESSIONS,
    ENABLE_OTEL,
    ENABLE_PASSWORD_VALIDATION,
    LICENSE_BLOB,
    PASSWORD_HASH_ALGORITHM,
    PASSWORD_VALIDATION_HINT,
    PASSWORD_VALIDATION_REGEX_PATTERN,
    STATIC_DIR,
    TRUSTED_SIGNATURE_KEY,
    WEBUI_AUTH_TRUSTED_EMAIL_HEADER,
    WEBUI_SECRET_KEY,
    pk,
)
from open_webui.models.auth_sessions import AuthSessions, session_deadline
from open_webui.models.auths import PLACEHOLDER_HASH, Auths
from open_webui.models.config import Config
from open_webui.models.users import UserModel, Users
from open_webui.utils.access_control import has_permission
from open_webui.utils.json_codec import JSONCodec
from pydantic import ValidationError
from redis.exceptions import RedisClusterException, RedisError
from sqlalchemy.exc import SQLAlchemyError

log = logging.getLogger(__name__)

SESSION_SECRET = WEBUI_SECRET_KEY
ALGORITHM = 'HS256'
PASSWORD_BCRYPT_MAX_BYTES = 72

# Auth Utils


def verify_signature(payload: str, signature: str) -> bool:
    """
    Verifies the HMAC signature of the received payload.
    """
    try:
        expected_signature = base64.b64encode(
            hmac.new(TRUSTED_SIGNATURE_KEY, payload.encode(), hashlib.sha256).digest()
        ).decode()

        # Compare securely to prevent timing attacks
        return hmac.compare_digest(expected_signature, signature)

    except Exception:
        return False


def override_static(path: str, content: str):
    # Ensure path is safe
    if '/' in path or '..' in path:
        log.error(f'Invalid path: {path}')
        return

    file_path = os.path.join(STATIC_DIR, path)
    os.makedirs(os.path.dirname(file_path), exist_ok=True)

    with open(file_path, 'wb') as f:
        f.write(base64.b64decode(content))  # Convert Base64 back to raw binary


def get_license_data(app, key):
    def data_handler(data):
        for k, v in data.items():
            if k == 'resources':
                # LICENSE covers these Open WebUI branding assets.
                # Do not alter, remove, obscure, or replace them except as LICENSE permits:
                # https://docs.openwebui.com/license.
                for p, c in v.items():
                    globals().get('override_static', lambda a, b: None)(p, c)
            elif k == 'count':
                setattr(app.state, 'USER_COUNT', v)
            elif k == 'name':
                # LICENSE covers this Open WebUI product name.
                # Do not alter, remove, obscure, or replace it except as LICENSE permits:
                # https://docs.openwebui.com/license.
                setattr(app.state, 'WEBUI_NAME', v)
            elif k == 'metadata':
                setattr(app.state, 'LICENSE_METADATA', v)

    def handler(u):
        try:
            res = requests.post(
                f'{u}/api/v1/license/',
                json={'key': key, 'version': '1'},
                timeout=5,
            )
        except Exception as ex:
            log.error(f'License: retrieval issue from {u}: {ex}')
            return False

        if getattr(res, 'ok', False):
            payload = getattr(res, 'json', lambda: {})()
            data_handler(payload)
            return True
        else:
            log.error(f'License: retrieval issue: {getattr(res, "text", "unknown error")}')

    if key:
        us = [
            'https://api.openwebui.com',
            'https://licenses.api.openwebui.com',
        ]
        try:
            for u in us:
                if handler(u):
                    return True
        except Exception as ex:
            log.exception(f'License: Uncaught Exception: {ex}')

    try:
        if LICENSE_BLOB:
            nl = 12
            kb = hashlib.sha256((key.replace('-', '').upper()).encode()).digest()

            def nt(b):
                return b[:nl], b[nl:]

            lb = base64.b64decode(LICENSE_BLOB)
            ln, lt = nt(lb)

            aesgcm = AESGCM(kb)
            p = JSONCodec.loads(aesgcm.decrypt(ln, lt, None))
            pk.verify(base64.b64decode(p['s']), p['p'].encode())

            pb = base64.b64decode(p['p'])
            pn, pt = nt(pb)

            data = JSONCodec.loads(aesgcm.decrypt(pn, pt, None).decode())

            exp = data.get('exp')
            if exp:
                if isinstance(exp, str):
                    from datetime import date

                    exp = date.fromisoformat(exp)
                if exp < datetime.now().date():
                    return False

            data_handler(data)
            return True
    except Exception as e:
        log.error(f'License: {e}')

    return False


bearer_security = HTTPBearer(auto_error=False)


async def get_password_hash(password: str) -> str:
    """Hash a password using the configured algorithm in a thread pool."""
    if PASSWORD_HASH_ALGORITHM == 'argon2':
        from argon2 import PasswordHasher

        return await asyncio.to_thread(PasswordHasher().hash, password)
    if PASSWORD_HASH_ALGORITHM == 'bcrypt':
        return (await asyncio.to_thread(bcrypt.hashpw, password.encode('utf-8'), bcrypt.gensalt())).decode('utf-8')

    raise ValueError(f'Unsupported PASSWORD_HASH_ALGORITHM: {PASSWORD_HASH_ALGORITHM}')


def validate_password(password: str) -> bool:
    # bcrypt only accepts 72 bytes; reject long new passwords instead of storing an unusable hash.
    if PASSWORD_HASH_ALGORITHM == 'bcrypt' and len(password.encode('utf-8')) > PASSWORD_BCRYPT_MAX_BYTES:
        raise Exception(
            ERROR_MESSAGES.PASSWORD_TOO_LONG,
        )

    if ENABLE_PASSWORD_VALIDATION:
        if not PASSWORD_VALIDATION_REGEX_PATTERN.match(password):
            raise Exception(ERROR_MESSAGES.INVALID_PASSWORD(PASSWORD_VALIDATION_HINT))

    return True


async def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a password using the algorithm encoded in its hash."""
    if not hashed_password:
        await verify_password(plain_password, PLACEHOLDER_HASH)
        return False

    if hashed_password.startswith('$argon2'):
        from argon2 import PasswordHasher
        from argon2.exceptions import InvalidHashError, VerificationError

        try:
            return await asyncio.to_thread(PasswordHasher().verify, hashed_password, plain_password)
        except (InvalidHashError, VerificationError):
            return False

    password_bytes = plain_password.encode('utf-8')[:PASSWORD_BCRYPT_MAX_BYTES]
    try:
        return await asyncio.to_thread(
            bcrypt.checkpw,
            password_bytes,
            hashed_password.encode('utf-8'),
        )
    except ValueError:
        await verify_password(plain_password, PLACEHOLDER_HASH)
        return False


# Let this token open only the doors it should,
# and have the good manners to expire before overstaying its welcome.
def create_token(data: dict, expires_delta: Union[timedelta, None] = None) -> str:
    payload = data.copy()

    if expires_delta:
        expire = datetime.now(UTC) + expires_delta
        payload.update({'exp': expire})

    jti = str(uuid.uuid4())
    payload.update({'jti': jti, 'iat': datetime.now(UTC)})

    encoded_jwt = jwt.encode(payload, SESSION_SECRET, algorithm=ALGORITHM)
    return encoded_jwt


def decode_token(token: str, *, verify_exp: bool = True) -> dict | None:
    try:
        decoded = jwt.decode(token, SESSION_SECRET, algorithms=[ALGORITHM], options={'verify_exp': verify_exp})
        return decoded
    except Exception:
        return None


class RateLimitFilter(logging.Filter):
    """Limit a logger to one record per interval per process."""

    def __init__(self, interval=60):
        super().__init__()
        self.interval = interval
        self.next_allowed = float('-inf')
        self.lock = Lock()

    def filter(self, record):
        with self.lock:
            now = monotonic()
            if now < self.next_allowed:
                return False
            self.next_allowed = now + self.interval
        return True


revocation_log = logging.getLogger(f'{__name__}.revocation')
revocation_log.addFilter(RateLimitFilter())


async def get_token_user(decoded: dict, *, via_cookie: bool = False) -> UserModel | None:
    """Only access tokens can authenticate ordinary HTTP and socket requests."""
    if decoded.get('typ', 'session') not in {'session', 'automation', 'subagent'}:
        return None
    return await _get_user_for_claims(decoded, via_cookie=via_cookie)


def is_recent_auth(auth_time, max_age: int) -> bool:
    return type(auth_time) is int and auth_time > 0 and 0 <= int(time.time()) - auth_time <= max_age


def verified_auth_time(claims: dict) -> int:
    # Older SSO sessions recorded the callback time even for silent sign-ins.
    if claims.get('auth_method') in ('oauth', 'trusted_header') and not (
        claims.get('mfa_verified') is True or claims.get('auth_time_verified') is True
    ):
        return 0
    return claims.get('auth_time', 0)


async def require_recent_auth(request: Request) -> int:
    """Only an interactive login or a confirmation bound to this session counts."""
    claims = getattr(request.state, 'claims', None) or {}
    if request.state.auth_type != 'jwt' or claims.get('typ') != 'session' or not claims.get('sid'):
        raise HTTPException(403, 'A human session is required.')
    from open_webui.config import ENABLE_REAUTHENTICATION_KEY, REAUTHENTICATION_MAX_AGE_KEY, reauthentication_seconds

    policy = await Config.get_many(ENABLE_REAUTHENTICATION_KEY, REAUTHENTICATION_MAX_AGE_KEY)
    authenticated = verified_auth_time(claims)
    # Disabling the check must never make an old or unverified login fresh.
    if policy[ENABLE_REAUTHENTICATION_KEY] is False:
        return authenticated
    max_age = reauthentication_seconds(policy[REAUTHENTICATION_MAX_AGE_KEY])
    if is_recent_auth(authenticated, max_age):
        return authenticated
    # Keep confirmation in the existing HttpOnly middleware session. A copied
    # access token alone must not inherit a later confirmation on another device.
    confirmation = request.session.get('recent_auth', {})
    if confirmation.get('sid') == claims['sid'] and is_recent_auth(confirmation.get('time'), max_age):
        return confirmation['time']
    raise HTTPException(403, 'reauthentication_required')


async def verify_proof(claims: dict, *, browser: bool = False) -> dict:
    """Recheck the signed login proof before creating, exchanging or refreshing a session."""
    proof = {key: claims.get(key) for key in ('auth_time', 'auth_method', 'session_stamp', 'mfa_verified')}
    if (
        claims.get('typ', 'session') not in {'session', 'session_code', 'refresh'}
        or not isinstance(proof['auth_time'], int)
        or not proof['auth_method']
    ):
        raise HTTPException(401, 'Sign in again.')
    proof['auth_time'] = verified_auth_time(claims)
    if claims.get('auth_time_verified') is True:
        proof['auth_time_verified'] = True
    user = await _get_user_for_claims(claims, via_cookie=browser)
    if not user:
        raise HTTPException(401, 'Sign in again.')
    if not browser and user.role not in ('user', 'admin'):
        raise HTTPException(403, 'Account approval is required.')
    return proof


async def _get_user_for_claims(decoded: dict, *, via_cookie: bool) -> UserModel | None:
    from open_webui.internal.db import get_async_db
    from open_webui.utils.mfa import get_mfa_config, is_mfa_required

    user_id = decoded.get('id')
    session_id = decoded.get('sid')
    token_type = decoded.get('typ', 'session')
    human = token_type in {'session', 'session_code', 'refresh'}
    if not user_id or (human and (not isinstance(session_id, str) or not session_id)):
        return None
    try:
        async with get_async_db() as db:
            auth, user, session = await Auths.get_auth_user_session(user_id, session_id, db=db)
            if auth is None or user is None or user.archived_at:
                return None

            if decoded.get('session_stamp') != auth.session_stamp:
                return None
            if session_id:
                if not session or session.user_id != user_id or session_deadline(session) <= int(time.time()):
                    return None
                # Only a validated authorization code can reference a pending session.
                if token_type == 'session_code':
                    if session.refresh_token_id is not None or not session.data.get('authorization'):
                        return None
                elif session.refresh_token_id is None and session.data.get('type') != 'browser':
                    return None
            if human:
                if not ENABLE_BEARER_SESSIONS and (not via_cookie or session.data.get('type') != 'browser'):
                    return None
                # Completed MFA satisfies any MFA policy, so the settings only matter without it.
                mfa_completed = (
                    decoded.get('mfa_verified') is True and auth.mfa and auth.mfa.secret and not auth.mfa.reset_required
                )
                if not mfa_completed and is_mfa_required(decoded.get('auth_method', ''), await get_mfa_config(db=db)):
                    return None
            return user
    except (SQLAlchemyError, ValidationError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail='Authentication is temporarily unavailable.',
        ) from None


async def revoke_session(session_id: str, user_id: str) -> bool:
    """Revoke the session before notifying any live connections."""
    if not await AuthSessions.revoke(session_id, user_id):
        return False

    from open_webui.socket.main import disconnect_user_sessions

    try:
        await disconnect_user_sessions(user_id)
    except (RedisClusterException, RedisError) as e:
        revocation_log.warning('Session revoked but could not notify live connections: %s', e)
    return True


async def revoke_user_tokens(request, user_id: str):
    """Persist account-wide revocation, whether or not Redis is configured."""
    from open_webui.internal.db import get_async_db
    from open_webui.socket.main import disconnect_user_sessions

    async with get_async_db() as db:
        await Auths.revoke_sessions_by_user_id(user_id, db=db)
        await db.commit()
    await disconnect_user_sessions(user_id)


def extract_token_from_auth_header(auth_header: str):
    return auth_header[len('Bearer ') :]


def create_api_key():
    key = str(uuid.uuid4()).replace('-', '')
    return f'sk-{key}'


def get_http_authorization_cred(auth_header: str | None):
    scheme, credentials = get_authorization_scheme_param(auth_header)
    if not credentials or scheme.lower() != 'bearer':
        return None
    return HTTPAuthorizationCredentials(scheme=scheme, credentials=credentials)


def _request_token(request: Request, auth_token: HTTPAuthorizationCredentials | None) -> str | None:
    if auth_token is not None:
        return auth_token.credentials
    if 'token' in request.cookies:
        return request.cookies.get('token')
    # Middleware may have supplied credentials via x-api-key.
    token = getattr(request.state, 'token', None)
    return token.credentials if token else None


class TrustedUserMismatch(HTTPException):
    """A conflicting proxy identity must not be treated as a missing OAuth session."""


async def get_current_user(
    request: Request,
    response: Response,
    background_tasks: BackgroundTasks,
    auth_token: HTTPAuthorizationCredentials = Depends(bearer_security),
    # Use short-lived auth sessions so streaming requests do not retain DB connections.
):
    # A request from a machine through its tunnel (utils/machines/tunnel.py) acts as the machine's user.
    tunnel = getattr(request.state, 'tunnel', None)
    if tunnel:
        auth, user, _ = await Auths.get_auth_user_session(tunnel['user_id'])
        if not auth or user is None or user.archived_at:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.INVALID_TOKEN)
        # A machine reaches what its user's API key could, within the same endpoint limits admins set for keys.
        check_api_key_endpoint(
            request,
            await Config.get_many('auth.api_key.endpoint_restrictions', 'auth.api_key.allowed_endpoints'),
        )
        request.state.user = user
        request.state.auth_type = 'tunnel'
        return user

    token = _request_token(request, auth_token)
    if token is None:
        raise HTTPException(status_code=401, detail='Not authenticated')

    # auth by api key
    if token.startswith('sk-'):
        user = await get_current_user_by_api_key(request, token)

        # Add user info to current span
        if ENABLE_OTEL:
            from opentelemetry import trace

            current_span = trace.get_current_span()
            if current_span:
                current_span.set_attribute('client.user.id', user.id)
                current_span.set_attribute('client.user.email', user.email)
                current_span.set_attribute('client.user.role', user.role)
                current_span.set_attribute('client.auth.type', 'api_key')

        # Scope-backed, so outer middleware (audit) can reuse the resolved user
        request.state.user = user
        request.state.auth_type = 'api_key'
        request.state.api_key_hash = hashlib.sha256(token.encode()).hexdigest()
        return user

    # auth by jwt token
    try:
        try:
            data = decode_token(token)
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail='Invalid token',
            )

        if data is not None and 'id' in data:
            user = await get_token_user(
                data,
                via_cookie=auth_token is None and 'token' in request.cookies,
            )
            if user is None:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail='Invalid token',
                )
            else:
                if WEBUI_AUTH_TRUSTED_EMAIL_HEADER:
                    trusted_email = request.headers.get(WEBUI_AUTH_TRUSTED_EMAIL_HEADER, '').lower()
                    if trusted_email and user.email != trusted_email:
                        raise TrustedUserMismatch(
                            status_code=status.HTTP_401_UNAUTHORIZED,
                            detail='User mismatch. Please sign in again.',
                        )

                # Add user info to current span
                if ENABLE_OTEL:
                    from opentelemetry import trace

                    current_span = trace.get_current_span()
                    if current_span:
                        current_span.set_attribute('client.user.id', user.id)
                        current_span.set_attribute('client.user.email', user.email)
                        current_span.set_attribute('client.user.role', user.role)
                        current_span.set_attribute('client.auth.type', 'jwt')

                # Passive session lookups (e.g. socket reconnects) are not user activity.
                if (
                    response is not None
                    and time.time() - user.last_active_at >= DATABASE_USER_ACTIVE_STATUS_UPDATE_INTERVAL
                ):
                    asyncio.create_task(Users.update_last_active_by_id(user.id))

            # Scope-backed, so outer middleware (audit) can reuse the resolved user
            request.state.user = user
            request.state.auth_type = 'jwt'
            request.state.claims = data
            return user
        else:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=ERROR_MESSAGES.UNAUTHORIZED,
            )
    except Exception:
        if response is not None:
            for name in ('token', 'oauth_id_token', 'oauth_session_id'):
                if request.cookies.get(name):
                    response.delete_cookie(name)
        raise


def check_api_key_endpoint(request, config_values):
    """Refuse a path outside the endpoints admins allow API keys, when they limit them."""
    if config_values.get('auth.api_key.endpoint_restrictions'):
        allowed_endpoints = config_values.get('auth.api_key.allowed_endpoints', '')
        allowed_paths = [path.strip() for path in str(allowed_endpoints).split(',') if path.strip()]
        request_path = request.scope['path']  # Use raw ASGI path — not spoofable via Host header (CVE-2026-48710)
        is_allowed = any(request_path == allowed or request_path.startswith(allowed + '/') for allowed in allowed_paths)
        if not is_allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
            )


async def get_current_user_by_api_key(request, api_key: str):
    # Each function call manages its own short-lived session internally
    user = await Users.get_user_by_api_key(api_key)

    if user is None or user.archived_at:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.INVALID_TOKEN,
        )

    config_values = await Config.get_many(
        'auth.enable_api_keys',
        'user.permissions',
        'auth.api_key.endpoint_restrictions',
        'auth.api_key.allowed_endpoints',
    )

    if not config_values.get('auth.enable_api_keys'):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.API_KEY_NOT_ALLOWED)

    if user.role != 'admin':
        user_permissions = config_values.get('user.permissions')
        if not await has_permission(
            user.id,
            'features.api_keys',
            user_permissions,
        ):
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.API_KEY_NOT_ALLOWED)

    # Enforce endpoint restrictions — checked here (not in middleware)
    # so it applies regardless of how the API key was transported
    # (Authorization header, cookie, x-api-key header, etc.).
    check_api_key_endpoint(request, config_values)

    # Add user info to current span
    if ENABLE_OTEL:
        from opentelemetry import trace

        current_span = trace.get_current_span()
        if current_span:
            current_span.set_attribute('client.user.id', user.id)
            current_span.set_attribute('client.user.email', user.email)
            current_span.set_attribute('client.user.role', user.role)
            current_span.set_attribute('client.auth.type', 'api_key')

    await Users.update_last_active_by_id(user.id)
    return user


async def is_api_key_active(user: UserModel, api_key_hash: str) -> bool:
    """Whether the user still has this API key and may use it."""
    config_values = await Config.get_many('auth.enable_api_keys', 'user.permissions')
    if not config_values.get('auth.enable_api_keys') or not await Users.has_api_key_hash(user.id, api_key_hash):
        return False
    return user.role == 'admin' or await has_permission(
        user.id, 'features.api_keys', config_values.get('user.permissions')
    )


VERIFIED_USER_ROLES = {'user', 'admin'}


def is_verified_user(user: UserModel | None) -> bool:
    """Whether a user may act: not archived, and a user or admin rather than pending."""
    return user is not None and not user.archived_at and user.role in VERIFIED_USER_ROLES


async def get_verified_user(user=Depends(get_current_user)):
    if not is_verified_user(user):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )
    return user


async def get_verified_user_by_token(token: str, *, via_cookie: bool = False, verify_exp: bool = True):
    """Resolve a verified user from a raw token, for WebSocket handshakes that run outside the HTTP dependency chain."""
    decoded = decode_token(token, verify_exp=verify_exp)
    if decoded is None or 'id' not in decoded:
        return None
    # Only a session has a deadline of its own to fall back on.
    if not verify_exp and 'sid' not in decoded:
        return None

    user = await get_token_user(decoded, via_cookie=via_cookie)
    if not is_verified_user(user):
        return None

    return user


async def get_verified_user_by_id(user_id: str | None):
    if not user_id:
        return None

    user = await Users.get_user_by_id(user_id)
    if not is_verified_user(user):
        return None

    return user


async def get_optional_verified_user(
    request: Request,
    response: Response = None,
    background_tasks: BackgroundTasks = None,
    auth_token: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_security)] = None,
) -> UserModel | None:
    """Direct callers have no FastAPI dependency injection or response to modify."""
    if response is None and auth_token is None:
        auth_token = get_http_authorization_cred(request.headers.get('Authorization'))

    try:
        user = await get_current_user(request, response, background_tasks, auth_token)
    except HTTPException as exc:
        if response is None and isinstance(exc, TrustedUserMismatch):
            raise
        return None

    return user if is_verified_user(user) else None


async def get_admin_user(user=Depends(get_current_user)):
    if user.role != 'admin':
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )
    return user


def depends_on(dependant: Dependant, call: Callable) -> bool:
    return dependant.call is call or any(depends_on(entry, call) for entry in dependant.dependencies)


def apply_login_before_body() -> None:
    """FastAPI reads a body before it checks the login, so routes with a body check the login here first."""
    get_route_handler = APIRoute.get_route_handler

    def get_login_route_handler(self) -> Callable:
        handler = get_route_handler(self)
        if not self.body_field or not depends_on(self.dependant, get_current_user):
            return handler
        role_checks = [check for check in (get_verified_user, get_admin_user) if depends_on(self.dependant, check)]

        async def handle(request: Request) -> Response:
            try:
                user = await get_current_user(request, None, None, await bearer_security(request))
                for check_role in role_checks:
                    await check_role(user)
            except HTTPException:
                # Read the rest, or a proxy still sending it answers 502
                while (await request.receive()).get('more_body'):
                    pass
                raise
            return await handler(request)

        return handle

    APIRoute.get_route_handler = get_login_route_handler


async def create_admin_user(email: str, password: str, name: str = 'Admin'):
    """
    Create an admin user from environment variables.
    Used for headless/automated deployments.
    Returns the created user or None if creation failed.
    """

    email = email.strip()
    if not email or not password:
        return None

    if await Users.has_users():
        log.debug('Users already exist, skipping admin creation')
        return None

    log.info('Creating admin account from environment variables: %s', email)
    try:
        hashed = await get_password_hash(password)
        user = await Auths.insert_new_auth(
            email=email.lower(),
            password=hashed,
            name=name,
            role='admin',
        )
        if user:
            log.info('Admin account created successfully: %s', email)
            return user
        else:
            log.error('Failed to create admin account from environment variables')
            return None
    except Exception as e:
        log.error(f'Error creating admin account: {e}')
        return None


async def create_signin_response(
    request,
    user,
    db=None,
    response=None,
    set_cookie=False,
    source='password',
    auth=None,
    *,
    oauth_session_id=None,
    provider=None,
    auth_time=None,
):
    """Gate every human login before issuing an application credential."""
    from open_webui.utils.mfa import get_auth, get_mfa_config, is_mfa_required, start_mfa_login

    if user.archived_at:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
    auth = auth or await get_auth(user.id)
    current = await get_auth(user.id)
    if current.session_stamp != auth.session_stamp or current.password != auth.password:
        raise HTTPException(409, 'Authentication changed. Please sign in again.')
    config = await get_mfa_config()
    if config.ENABLE_MFA and user.role not in {'admin', 'user'}:
        return {'next_step': 'pending'}
    if is_mfa_required(source, config):
        return await start_mfa_login(current, source, oauth_session_id=oauth_session_id, provider=provider)
    return await create_session_response(
        request,
        user,
        db,
        response,
        set_cookie=set_cookie,
        source=source,
        auth=current,
        auth_time=auth_time,
        sso_callback=bool(provider) or source == 'trusted_header',
    )


async def create_session_response(
    request,
    user,
    db=None,
    response=None,
    set_cookie=False,
    source='password',
    *,
    auth,
    mfa_verified=False,
    auth_time=None,
    sso_callback=False,
):
    """Issue a completed human session using the credential snapshot that authorized it."""
    import time

    from open_webui.env import ENABLE_BROWSER_SESSION_BINDING, WEBUI_AUTH_COOKIE_SAME_SITE, WEBUI_AUTH_COOKIE_SECURE
    from open_webui.events import EVENTS, publish_event
    from open_webui.utils.access_control import get_permissions
    from open_webui.utils.mfa import get_auth, get_mfa_config, is_mfa_required
    from open_webui.utils.sessions import is_browser_request, set_browser_cookies, start_session

    current = await get_auth(user.id)
    if current.session_stamp != auth.session_stamp:
        raise HTTPException(409, 'Authentication changed. Please sign in again.')
    if is_mfa_required(source, await get_mfa_config()) and not mfa_verified:
        raise HTTPException(401, 'Authenticator verification is required.')
    # Scope-backed, so outer middleware (audit) can reuse the resolved user
    request.state.user = user
    browser = set_cookie or is_browser_request(request)
    if response is not None:
        response.headers['Cache-Control'] = 'no-store'
    federated = source in ('oauth', 'trusted_header') and not mfa_verified
    if federated and (type(auth_time) is not int or not 0 < auth_time <= int(time.time())):
        auth_time = 0
    result = await start_session(
        user.id,
        {
            'auth_method': source,
            'auth_time': int(time.time()) if auth_time is None else auth_time,
            **({'auth_time_verified': True} if federated and auth_time else {}),
            'session_stamp': auth.session_stamp,
            'mfa_verified': mfa_verified,
        },
        name='Browser' if browser else 'API client',
        browser=browser,
        bind_browser=browser and ENABLE_BROWSER_SESSION_BINDING and request.url.scheme == 'https',
        sso_callback=sso_callback and not auth_time,
        renewable=browser,
    )
    if browser and response is not None:
        set_browser_cookies(request, response, result)
        if source == 'password':
            device_expires_delta = timedelta(days=365)
            response.set_cookie(
                'device_cookie',
                create_token(
                    {'typ': 'device_cookie', 'id': user.id, 'session_stamp': auth.session_stamp},
                    expires_delta=device_expires_delta,
                ),
                path='/api/v1/auths/signin',
                httponly=True,
                secure=WEBUI_AUTH_COOKIE_SECURE or request.url.scheme == 'https',
                samesite=WEBUI_AUTH_COOKIE_SAME_SITE,
                max_age=int(device_expires_delta.total_seconds()),
            )
    await publish_event(
        request,
        EVENTS.AUTH_LOGGED_IN,
        actor=user,
        subject_id=user.id,
        subject_type='user',
        source=source,
        data={'auth_method': source},
    )
    return {
        **({} if browser else {'token': result['token'], 'token_type': 'Bearer'}),
        'expires_at': result['expires_at'],
        'id': user.id,
        'email': user.email,
        'name': user.name,
        'role': user.role,
        'profile_image_url': f'/api/v1/users/{user.id}/profile/image',
        'permissions': await get_permissions(user.id, await Config.get('user.permissions'), db=db),
    }


async def get_human_user(request: Request, user=Depends(get_current_user)):
    if request.state.auth_type != 'jwt' or request.state.claims.get('typ', 'session') != 'session':
        raise HTTPException(403, 'A human session is required.')
    return user
