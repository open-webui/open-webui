from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import logging
import os
import time
import uuid
from datetime import UTC, datetime, timedelta
from threading import Lock
from time import monotonic
from typing import Union

import bcrypt
import jwt
import requests
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import BackgroundTasks, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from open_webui.constants import ERROR_MESSAGES
from open_webui.env import (
    ENABLE_OTEL,
    ENABLE_PASSWORD_VALIDATION,
    LICENSE_BLOB,
    PASSWORD_HASH_ALGORITHM,
    PASSWORD_VALIDATION_HINT,
    PASSWORD_VALIDATION_REGEX_PATTERN,
    REDIS_KEY_PREFIX,
    STATIC_DIR,
    TRUSTED_SIGNATURE_KEY,
    WEBUI_AUTH_TRUSTED_EMAIL_HEADER,
    WEBUI_SECRET_KEY,
    pk,
)
from open_webui.models.auth_sessions import AuthSessions
from open_webui.models.auths import Auths
from open_webui.models.config import Config
from open_webui.models.users import UserModel, Users
from open_webui.utils.access_control import has_permission
from open_webui.utils.json_codec import JSONCodec
from open_webui.utils.misc import parse_duration
from pydantic import ValidationError
from redis.asyncio import Redis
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


async def create_browser_token(data: dict, expires_delta: timedelta | None) -> tuple[str, int | None]:
    """Create a non-renewable browser session and bind its JWT to that row."""
    expires_at = int(time.time() + expires_delta.total_seconds()) if expires_delta else None
    session = await AuthSessions.create(
        user_id=data['id'],
        data={'type': 'browser'},
        # expires_at is required even when the administrator disables JWT expiry.
        expires_at=expires_at if expires_at is not None else 2**63 - 1,
    )
    claims = {**data, 'typ': 'session', 'sid': session.id}
    if expires_at is not None:
        claims['exp'] = expires_at
    return create_token(claims), expires_at


def decode_token(token: str) -> dict | None:
    try:
        decoded = jwt.decode(token, SESSION_SECRET, algorithms=[ALGORITHM])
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


async def get_token_user(
    decoded: dict,
    redis: Redis | None = None,
) -> UserModel | None:
    """Validate token claims and return the user; DB failures fail closed, Redis failures preserve availability."""
    from open_webui.utils.mfa import get_mfa_config, is_mfa_required

    user_id = decoded.get('id') or ''
    session_id = decoded.get('sid')
    try:
        auth, user, session = await Auths.get_auth_user_session(user_id, session_id)
    except (SQLAlchemyError, ValidationError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail='Authentication is temporarily unavailable.',
        ) from None
    if auth is None or user is None or user.archived_at:
        return None

    if decoded.get('session_stamp') != auth.session_stamp:
        return None
    token_type = decoded.get('typ', 'session')
    if token_type not in {'session', 'automation', 'subagent'}:
        return None
    if session_id:
        if (
            not session
            or session.user_id != user_id
            or (session.refresh_token_id is None and session.data.get('type') != 'browser')
            or session.expires_at <= int(time.time())
        ):
            return None
    if token_type == 'session':
        config = await get_mfa_config()
        if is_mfa_required(decoded.get('auth_method', ''), config):
            if (
                decoded.get('mfa_verified') is not True
                or not auth.mfa
                or not auth.mfa.secret
                or auth.mfa.reset_required
            ):
                return None
    if not redis:
        return user

    try:
        # Per-token revocation
        jti = decoded.get('jti')
        if jti:
            revoked = await redis.get(f'{REDIS_KEY_PREFIX}:auth:token:{jti}:revoked')
            if revoked:
                return None

        # Per-user revocation (password change, OIDC back-channel logout)
        if user_id:
            revoked_at = await redis.get(f'{REDIS_KEY_PREFIX}:auth:user:{user_id}:revoked_at')
            if revoked_at:
                try:
                    revoked_at_ts = int(revoked_at)
                    token_iat = decoded.get('iat')
                    # No iat means legacy token — reject since we can't verify issue time
                    if token_iat is None or token_iat <= revoked_at_ts:
                        return None
                except (ValueError, TypeError):
                    pass
    except (RedisClusterException, RedisError) as e:
        revocation_log.warning('Revocation check failed; accepting token: %s', e)

    return user


async def is_valid_token(decoded, redis=None) -> bool:
    """Check persistent account revocation, then optional Redis per-token revocation."""
    return await get_token_user(decoded, redis) is not None


async def invalidate_token(request, token):
    decoded = decode_token(token)

    if not decoded or not decoded.get('id'):
        return

    user_id = decoded['id']
    if decoded.get('typ', 'session') == 'session' and decoded.get('sid'):
        if not await AuthSessions.revoke(decoded['sid'], user_id):
            return
    else:
        # Tokens issued before browser sessions had a sid still use Redis.
        redis = request.app.state.redis
        jti = decoded.get('jti')
        ttl = decoded.get('exp', 0) - int(time.time())
        if not redis or not jti or ttl <= 0 or not await is_valid_token(decoded, redis):
            return
        await redis.set(f'{REDIS_KEY_PREFIX}:auth:token:{jti}:revoked', '1', ex=ttl)

    from open_webui.socket.main import disconnect_user_sessions

    try:
        await disconnect_user_sessions(user_id)
    except (RedisClusterException, RedisError) as e:
        revocation_log.warning('Session revoked but could not notify live connections: %s', e)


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
    if not auth_header:
        return None
    try:
        scheme, credentials = auth_header.split(' ')
        return HTTPAuthorizationCredentials(scheme=scheme, credentials=credentials)
    except Exception:
        return None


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

    token = None

    if auth_token is not None:
        token = auth_token.credentials

    if token is None and 'token' in request.cookies:
        token = request.cookies.get('token')

    # Fallback to request.state.token (set by middleware, e.g. for x-api-key)
    if token is None and hasattr(request.state, 'token') and request.state.token:
        token = request.state.token.credentials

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
            user = await get_token_user(data, getattr(request.app.state, 'redis', None))
            if user is None:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail='Invalid token',
                )
            else:
                if WEBUI_AUTH_TRUSTED_EMAIL_HEADER:
                    trusted_email = request.headers.get(WEBUI_AUTH_TRUSTED_EMAIL_HEADER, '').lower()
                    if trusted_email and user.email != trusted_email:
                        raise HTTPException(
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

                # Refresh the user's last active timestamp
                # Fire-and-forget via asyncio.create_task to avoid blocking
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
    except Exception as e:
        # Delete the token cookie
        if request.cookies.get('token'):
            response.delete_cookie('token')

        if request.cookies.get('oauth_id_token'):
            response.delete_cookie('oauth_id_token')

        # Delete OAuth session if present
        if request.cookies.get('oauth_session_id'):
            response.delete_cookie('oauth_session_id')

        raise e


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


VERIFIED_USER_ROLES = {'user', 'admin'}


def is_verified_user(user: UserModel | None) -> bool:
    """Whether a user may act: not archived, and a user or admin rather than pending."""
    return user is not None and not user.archived_at and user.role in VERIFIED_USER_ROLES


def get_verified_user(user=Depends(get_current_user)):
    if not is_verified_user(user):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )
    return user


async def get_verified_user_by_token(token: str, redis=None):
    """Resolve a verified user from a raw token, for WebSocket handshakes that run outside the HTTP dependency chain."""
    decoded = decode_token(token)
    if decoded is None or 'id' not in decoded:
        return None

    user = await get_token_user(decoded, redis)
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


async def get_optional_verified_user_from_request(request: Request):
    token = None
    auth_token = get_http_authorization_cred(request.headers.get('Authorization'))
    if auth_token:
        token = auth_token.credentials
    if token is None:
        token = request.cookies.get('token')
    if token is None and getattr(request.state, 'token', None):
        token = request.state.token.credentials
    if not token:
        return None

    try:
        if token.startswith('sk-'):
            user = await get_current_user_by_api_key(request, token)
            return user if is_verified_user(user) else None

        return await get_verified_user_by_token(token, getattr(request.app.state, 'redis', None))
    except HTTPException:
        return None


def get_admin_user(user=Depends(get_current_user)):
    if user.role != 'admin':
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )
    return user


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
        request, user, db, response, set_cookie=set_cookie, source=source, auth=current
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
):
    """Issue a completed human session using the credential snapshot that authorized it."""
    import time

    from open_webui.env import WEBUI_AUTH_COOKIE_SAME_SITE, WEBUI_AUTH_COOKIE_SECURE
    from open_webui.events import EVENTS, publish_event
    from open_webui.utils.access_control import get_permissions
    from open_webui.utils.mfa import get_auth, get_mfa_config, is_mfa_required

    current = await get_auth(user.id)
    if current.session_stamp != auth.session_stamp:
        raise HTTPException(409, 'Authentication changed. Please sign in again.')
    if is_mfa_required(source, await get_mfa_config()) and not mfa_verified:
        raise HTTPException(401, 'Authenticator verification is required.')
    # Scope-backed, so outer middleware (audit) can reuse the resolved user
    request.state.user = user
    expires_delta = parse_duration(await Config.get('auth.jwt_expiry'))
    token, expires_at = await create_browser_token(
        {
            'id': user.id,
            'auth_method': source,
            'auth_time': auth_time or int(time.time()),
            'session_stamp': auth.session_stamp,
            'mfa_verified': mfa_verified,
        },
        expires_delta=expires_delta,
    )
    if set_cookie and response is not None:
        response.set_cookie(
            'token',
            token,
            httponly=True,
            secure=WEBUI_AUTH_COOKIE_SECURE,
            samesite=WEBUI_AUTH_COOKIE_SAME_SITE,
            max_age=int(expires_delta.total_seconds()) if expires_delta else None,
        )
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
                secure=WEBUI_AUTH_COOKIE_SECURE,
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
        'token': token,
        'token_type': 'Bearer',
        'expires_at': expires_at,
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
