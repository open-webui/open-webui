from __future__ import annotations

import asyncio
import logging
import re
import time
import urllib
import uuid
from ssl import CERT_NONE, CERT_REQUIRED, PROTOCOL_TLS

import jwt
from aiohttp import ClientSession, encode_basic_auth
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse, Response
from ldap3 import NONE, Connection, Server, Tls
from ldap3.utils.conv import escape_filter_chars
from ldap3.utils.dn import escape_rdn, parse_dn
from open_webui.config import (
    BROWSER_SESSION_MAX_AGE_KEY,
    ENABLE_PASSWORD_AUTH,
    ENABLE_REAUTHENTICATION,
    ENABLE_REAUTHENTICATION_KEY,
    OAUTH_PROVIDERS,
    REAUTHENTICATION_MAX_AGE,
    REAUTHENTICATION_MAX_AGE_KEY,
    oauth_client_kwargs,
    reauthentication_seconds,
)
from open_webui.constants import ERROR_MESSAGES
from open_webui.env import (
    AIOHTTP_CLIENT_SESSION_SSL,
    ENABLE_BEARER_SESSIONS,
    ENABLE_INITIAL_ADMIN_SIGNUP,
    ENABLE_OAUTH_TOKEN_EXCHANGE,
    OAUTH_TOKEN_EXCHANGE_RATE_LIMIT,
    OAUTH_TOKEN_EXCHANGE_RATE_LIMIT_WINDOW,
    OAUTH_TOKEN_EXCHANGE_TRUSTED_CLIENT_IDS,
    WEBUI_AUTH,
    WEBUI_AUTH_SIGNOUT_REDIRECT_URL,
    WEBUI_AUTH_TRUSTED_EMAIL_HEADER,
    WEBUI_AUTH_TRUSTED_GROUPS_HEADER,
    WEBUI_AUTH_TRUSTED_NAME_HEADER,
    WEBUI_AUTH_TRUSTED_ROLE_HEADER,
)
from open_webui.events import EVENTS, publish_event
from open_webui.internal.db import get_async_session
from open_webui.models.auths import (
    AddUserForm,
    AddUserResponse,
    ApiKey,
    Auths,
    LdapForm,
    SessionUserInfoResponse,
    SigninForm,
    SigninResult,
    SignupForm,
    UpdatePasswordForm,
)
from open_webui.models.config import Config
from open_webui.models.groups import Groups
from open_webui.models.oauth_sessions import OAuthSessions
from open_webui.models.users import (
    ApiKeyCreateForm,
    ApiKeyCreatedResponse,
    ApiKeyResponse,
    UpdateProfileForm,
    UserModel,
    UserProfileImageResponse,
    Users,
)
from open_webui.routers import sessions
from open_webui.routers.mfa import MfaRoute
from open_webui.utils.access_control import get_permissions, has_permission
from open_webui.utils.auth import (
    create_api_key,
    create_signin_response,
    decode_token,
    get_admin_user,
    get_current_user,
    get_http_authorization_cred,
    get_human_user,
    get_password_hash,
    get_verified_user,
    require_recent_auth,
    revoke_session,
    validate_password,
    verify_password,
)
from open_webui.utils.groups import apply_default_group_assignment
from open_webui.utils.json_codec import JSONCodec
from open_webui.utils.mfa import MFA_CONFIG_KEYS, MfaConfigForm, get_mfa_config, limit_account, update_mfa_config
from open_webui.utils.misc import validate_email_format
from open_webui.utils.rate_limit import RateLimiter
from open_webui.utils.sessions import (
    REFRESH_COOKIE,
    clear_browser_cookies,
    is_browser_request,
    require_bearer_sessions,
    require_same_origin,
    session_max_age_seconds,
    start_session,
)
from pydantic import AliasChoices, BaseModel, Field, SecretStr, StrictStr, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(route_class=MfaRoute)
router.include_router(sessions.router, prefix='/sessions')

log = logging.getLogger(__name__)

# Let patience meet those who stumble at the gate,
# and let those within rest safely through the night.
signin_rate_limiter = RateLimiter(limit=5 * 3, window=60 * 3)
# Best-effort throttle only: there is no caller identity before the provider answers,
# and deployments may derive request.client from proxy headers.
token_exchange_rate_limiter = (
    RateLimiter(
        limit=OAUTH_TOKEN_EXCHANGE_RATE_LIMIT,
        window=OAUTH_TOKEN_EXCHANGE_RATE_LIMIT_WINDOW,
    )
    if OAUTH_TOKEN_EXCHANGE_RATE_LIMIT is not None
    else None
)


ADMIN_CONFIG_KEYS = {
    **MFA_CONFIG_KEYS,
    'SHOW_ADMIN_DETAILS': 'auth.admin.show',
    'ADMIN_EMAIL': 'auth.admin.email',
    'WEBUI_URL': 'webui.url',
    'ENABLE_LOGIN_FORM': 'ui.enable_login_form',
    'ENABLE_SIGNUP': 'ui.enable_signup',
    'ENABLE_API_KEYS': 'auth.enable_api_keys',
    'ENABLE_API_KEYS_ENDPOINT_RESTRICTIONS': 'auth.api_key.endpoint_restrictions',
    'API_KEYS_ALLOWED_ENDPOINTS': 'auth.api_key.allowed_endpoints',
    'DEFAULT_USER_ROLE': 'ui.default_user_role',
    'DEFAULT_GROUP_ID': 'ui.default_group_id',
    'DEFAULT_INTERFACE_SETTINGS': 'ui.default_interface_settings',
    'I18N': 'ui.i18n',
    'BROWSER_SESSION_MAX_AGE': BROWSER_SESSION_MAX_AGE_KEY,
    'ENABLE_REAUTHENTICATION': ENABLE_REAUTHENTICATION_KEY,
    'REAUTHENTICATION_MAX_AGE': REAUTHENTICATION_MAX_AGE_KEY,
    'ENABLE_COMMUNITY_SHARING': 'ui.enable_community_sharing',
    'ENABLE_MESSAGE_RATING': 'ui.enable_message_rating',
    'ENABLE_FOLDERS': 'folders.enable',
    'FOLDER_MAX_FILE_COUNT': 'folders.max_file_count',
    'AUTOMATION_MAX_COUNT': 'automations.max_count',
    'AUTOMATION_MIN_INTERVAL': 'automations.min_interval',
    'AUTOMATION_MAX_CONCURRENT': 'automations.max_concurrent',
    'AUTOMATION_CODE_TIMEOUT': 'automations.code_timeout',
    'ENABLE_AUTOMATIONS': 'automations.enable',
    'ENABLE_AUTOMATION_WEBHOOKS': 'automations.webhooks.enable',
    'ENABLE_CHANNELS': 'channels.enable',
    'ENABLE_TEAMS': 'teams.enable',
    'ENABLE_TASKS': 'tasks.enable',
    'ENABLE_CANVAS': 'canvas.enable',
    'ENABLE_ARTIFACTS': 'artifacts.enable',
    'ENABLE_COMMENTS': 'comments.enable',
    'ENABLE_NOTIFICATIONS': 'notifications.enable',
    'ENABLE_ENCRYPTED_CHANNELS': 'channels.encryption.enable',
    'ENABLE_APPS': 'apps.enable',
    'ENABLE_TETHER': 'tether.enable',
    'CHANNEL_MODEL_RESPONSE_MODE': 'channels.model_response_mode',
    'ENABLE_CALENDAR': 'calendar.enable',
    'ENABLE_CALENDAR_SUBSCRIPTIONS': 'calendar.subscriptions.enable',
    'ENABLE_CALENDAR_PUBLISHING': 'calendar.publishing.enable',
    'ENABLE_CALENDAR_CALDAV': 'calendar.caldav.enable',
    'ENABLE_MEMORIES': 'memories.enable',
    'ENABLE_MEMORY_SYSTEM_CONTEXT': 'memories.system_context.enable',
    'ENABLE_SKILL_LAZY_LOADING': 'skills.lazy_loading.enable',
    'SKILL_CONTENT_MAX_CHARS': 'skills.content_max_chars',
    'SKILL_PREVIEW_MAX_CHARS': 'skills.preview_max_chars',
    'VIEW_CHAT_MAX_CHARS': 'chats.view_max_chars',
    'TOOL_OUTPUT_MAX_CHARS': 'tools.output_max_chars',
    'ENABLE_TOOL_SANDBOX': 'tools.sandbox.enable',
    'TOOL_SANDBOX_ENGINE': 'tools.sandbox.engine',
    'ENABLE_NOTES': 'notes.enable',
    'ENABLE_USER_WEBHOOKS': 'ui.enable_user_webhooks',
    'ENABLE_USER_STATUS': 'users.enable_status',
    'PENDING_USER_OVERLAY_TITLE': 'ui.pending_user_overlay_title',
    'PENDING_USER_OVERLAY_CONTENT': 'ui.pending_user_overlay_content',
    'RESPONSE_WATERMARK': 'ui.watermark',
}

LDAP_SERVER_CONFIG_KEYS = {
    'label': 'ldap.server.label',
    'host': 'ldap.server.host',
    'port': 'ldap.server.port',
    'attribute_for_mail': 'ldap.server.attribute_for_mail',
    'default_email_domain': 'ldap.server.default_email_domain',
    'attribute_for_username': 'ldap.server.attribute_for_username',
    'app_dn': 'ldap.server.app_dn',
    'app_dn_password': 'ldap.server.app_password',
    'search_base': 'ldap.server.users_dn',
    'search_filters': 'ldap.server.search_filter',
    'use_tls': 'ldap.server.use_tls',
    'certificate_path': 'ldap.server.ca_cert_file',
    'validate_cert': 'ldap.server.validate_cert',
    'ciphers': 'ldap.server.ciphers',
    'enable_group_management': 'ldap.group.enable_management',
    'enable_group_creation': 'ldap.group.enable_creation',
    'attribute_for_groups': 'ldap.server.attribute_for_groups',
}


async def get_config_values(key_map: dict[str, str]) -> dict:
    values = await Config.get_many(*key_map.values())
    return {field: values[storage_key] for field, storage_key in key_map.items() if storage_key in values}


def config_updates(data: dict, key_map: dict[str, str]) -> dict:
    return {key_map[field]: value for field, value in data.items() if field in key_map}


@router.get('/', response_model=SessionUserInfoResponse)
async def get_session_user(
    request: Request,
    response: Response,
    user=Depends(get_human_user),
    db: AsyncSession = Depends(get_async_session),
):
    response.headers['Cache-Control'] = 'no-store'
    expires_at = request.state.claims.get('exp')
    user_permissions = await get_permissions(user.id, await Config.get('user.permissions'), db=db)

    response_data = {
        'expires_at': expires_at,
        'id': user.id,
        'email': user.email,
        'name': user.name,
        'role': user.role,
        'profile_image_url': user.profile_image_url,
        'profile_banner_image_url': user.profile_banner_image_url,
        'bio': user.bio,
        'gender': user.gender,
        'date_of_birth': user.date_of_birth,
        'status_emoji': user.status_emoji,
        'status_message': user.status_message,
        'status_expires_at': user.status_expires_at,
        'permissions': user_permissions,
    }

    return response_data


# Update Profile


@router.post('/update/profile', response_model=UserProfileImageResponse)
async def update_profile(
    request: Request,
    form_data: UpdateProfileForm,
    session_user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    if session_user:
        user = await Users.update_user_by_id(
            session_user.id,
            form_data.model_dump(),
            db=db,
        )
        if user:
            await publish_event(
                request,
                EVENTS.USER_PROFILE_UPDATED,
                actor=session_user,
                subject_id=session_user.id,
                data={'updated_fields': list(form_data.model_dump().keys())},
            )
            return user
        else:
            raise HTTPException(400, detail=ERROR_MESSAGES.DEFAULT())
    else:
        raise HTTPException(400, detail=ERROR_MESSAGES.INVALID_CRED)


# Update Timezone


class UpdateTimezoneForm(BaseModel):
    timezone: str


@router.post('/update/timezone')
async def update_timezone(
    request: Request,
    form_data: UpdateTimezoneForm,
    session_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_async_session),
):
    if session_user:
        if form_data.timezone == session_user.timezone:
            return {'status': True}
        await Users.update_user_by_id(
            session_user.id,
            {'timezone': form_data.timezone},
            db=db,
        )
        await publish_event(
            request,
            EVENTS.USER_UPDATED,
            actor=session_user,
            subject_id=session_user.id,
            data={'updated_fields': ['timezone']},
        )
        return {'status': True}
    else:
        raise HTTPException(400, detail=ERROR_MESSAGES.INVALID_CRED)


# Update Password


@router.post('/update/password', response_model=bool)
async def update_password(
    request: Request,
    form_data: UpdatePasswordForm,
    session_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_async_session),
):
    # Trusted-header auth mode delegates passwords to the reverse proxy
    if WEBUI_AUTH_TRUSTED_EMAIL_HEADER:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=ERROR_MESSAGES.ACTION_PROHIBITED)
    if session_user:
        authenticated = await Auths.authenticate_user(
            session_user.email,
            lambda pw: verify_password(form_data.password, pw),
            db=db,
        )
        user, auth = authenticated if authenticated else (None, None)

        if user:
            try:
                validate_password(form_data.new_password)
            except Exception as e:
                raise HTTPException(400, detail=str(e))
            hashed = await get_password_hash(form_data.new_password)
            try:
                success = await Auths.update_user_password_by_id(user.id, hashed, current_auth=auth, db=db)
            except ValueError:
                raise HTTPException(409, 'Authentication changed. Please sign in again.') from None
            if success:
                from open_webui.socket.main import disconnect_user_sessions

                await disconnect_user_sessions(user.id)
                await publish_event(
                    request,
                    EVENTS.AUTH_PASSWORD_CHANGED,
                    actor=user,
                    subject_id=user.id,
                    subject_type='user',
                )
            return success
        else:
            raise HTTPException(400, detail=ERROR_MESSAGES.INCORRECT_PASSWORD)
    else:
        raise HTTPException(400, detail=ERROR_MESSAGES.INVALID_CRED)


def _unescape_ldap_dn_value(value: str) -> str:
    """Resolve RFC 4514 escapes in a DN value, e.g. ``CN=Sales\\, EMEA`` -> ``Sales, EMEA``.

    Consecutive ``\\XX`` hex escapes encode UTF-8 bytes and are decoded together.
    """
    hexdigits = '0123456789abcdefABCDEF'
    result = []
    pos = 0
    length = len(value)
    while pos < length:
        char = value[pos]
        if char == '\\' and pos + 1 < length:
            if pos + 2 < length and value[pos + 1] in hexdigits and value[pos + 2] in hexdigits:
                byte_values = bytearray()
                while (
                    pos + 2 < length
                    and value[pos] == '\\'
                    and value[pos + 1] in hexdigits
                    and value[pos + 2] in hexdigits
                ):
                    byte_values.append(int(value[pos + 1 : pos + 3], 16))
                    pos += 3
                result.append(byte_values.decode('utf-8', errors='replace'))
            else:
                # Backslash escaping a literal special char, e.g. "\," or "\+".
                result.append(value[pos + 1])
                pos += 2
        else:
            result.append(char)
            pos += 1
    return ''.join(result)


def extract_group_cn_from_dn(group_dn: str) -> str | None:
    """Return the first CN component of an LDAP group DN, or None.

    Uses ``parse_dn`` so escaped separators inside a value (e.g. a group whose
    name contains a comma) are handled correctly instead of naively splitting
    on ``,``.
    """
    for attr_type, attr_value, _ in parse_dn(group_dn):
        if attr_type.upper() == 'CN':
            return _unescape_ldap_dn_value(attr_value)
    return None


def require_login_method(request: Request):
    # Refuse disabled logins before signup or directory provisioning can create an account.
    if not is_browser_request(request):
        require_bearer_sessions()


# LDAP Authentication
@router.post('/ldap', response_model=SigninResult, dependencies=[Depends(require_login_method)])
async def ldap_auth(
    request: Request,
    response: Response,
    form_data: LdapForm,
    db: AsyncSession = Depends(get_async_session),
):
    user = await authenticate_ldap(request, form_data, db)
    return await create_signin_response(request, user, db, response, source='ldap')


async def authenticate_ldap(request, form_data, db, *, expected_user_id=None):
    # Security checks FIRST - before loading any config
    if not await Config.get('ldap.enable'):
        raise HTTPException(400, detail='LDAP authentication is not enabled')

    if not ENABLE_PASSWORD_AUTH:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ERROR_MESSAGES.ACTION_PROHIBITED,
        )

    # Reject empty passwords before attempting the LDAP bind.
    # Per RFC 4513 §5.1.2, a Simple Bind with a non-empty DN but empty
    # password is "unauthenticated simple authentication" — many LDAP
    # servers (OpenLDAP default, some AD configs) return success for these,
    # which would grant access without valid credentials.
    if not form_data.password or not form_data.password.strip():
        raise HTTPException(400, detail=ERROR_MESSAGES.INVALID_CRED)

    # Directories ignore case and extra spaces in names, so the limit must too.
    if await signin_rate_limiter.is_limited(
        request.app.state.redis, 'ldap:' + ' '.join(form_data.user.lower().split())
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=ERROR_MESSAGES.RATE_LIMIT_EXCEEDED,
        )

    # NOW load LDAP config variables
    LDAP_SERVER_LABEL = await Config.get('ldap.server.label')
    LDAP_SERVER_HOST = await Config.get('ldap.server.host')
    LDAP_SERVER_PORT = await Config.get('ldap.server.port')
    LDAP_ATTRIBUTE_FOR_MAIL = await Config.get('ldap.server.attribute_for_mail')
    LDAP_DEFAULT_EMAIL_DOMAIN = await Config.get('ldap.server.default_email_domain')
    LDAP_ATTRIBUTE_FOR_USERNAME = await Config.get('ldap.server.attribute_for_username')
    LDAP_SEARCH_BASE = await Config.get('ldap.server.users_dn')
    LDAP_SEARCH_FILTERS = await Config.get('ldap.server.search_filter')
    LDAP_APP_DN = await Config.get('ldap.server.app_dn')
    LDAP_APP_PASSWORD = await Config.get('ldap.server.app_password')
    LDAP_USE_TLS = await Config.get('ldap.server.use_tls')
    LDAP_CA_CERT_FILE = await Config.get('ldap.server.ca_cert_file')
    LDAP_VALIDATE_CERT = CERT_REQUIRED if await Config.get('ldap.server.validate_cert') else CERT_NONE
    LDAP_CIPHERS = await Config.get('ldap.server.ciphers') if await Config.get('ldap.server.ciphers') else 'ALL'

    try:
        tls = Tls(
            validate=LDAP_VALIDATE_CERT,
            version=PROTOCOL_TLS,
            ca_certs_file=LDAP_CA_CERT_FILE,
            ciphers=LDAP_CIPHERS,
        )
    except Exception as e:
        log.error(f'TLS configuration error: {str(e)}')
        raise HTTPException(400, detail='Failed to configure TLS for LDAP connection.')

    try:
        server = Server(
            host=LDAP_SERVER_HOST,
            port=LDAP_SERVER_PORT,
            get_info=NONE,
            use_ssl=LDAP_USE_TLS,
            tls=tls,
        )
        # With %s in the Application DN, search as the person signing in
        # instead of a service account.
        bind_as_user = '%s' in (LDAP_APP_DN or '')
        if bind_as_user:
            LDAP_APP_DN = LDAP_APP_DN.replace('%s', escape_rdn(form_data.user))
            LDAP_APP_PASSWORD = form_data.password
        connection_app = Connection(
            server,
            LDAP_APP_DN,
            LDAP_APP_PASSWORD,
            auto_bind='NONE',
            authentication='SIMPLE' if LDAP_APP_DN else 'ANONYMOUS',
        )
        if not await asyncio.to_thread(connection_app.bind):
            raise HTTPException(
                400,
                detail=ERROR_MESSAGES.INVALID_CRED if bind_as_user else 'Application account bind failed',
            )

        ENABLE_LDAP_GROUP_MANAGEMENT = await Config.get('ldap.group.enable_management')
        ENABLE_LDAP_GROUP_CREATION = await Config.get('ldap.group.enable_creation')
        LDAP_ATTRIBUTE_FOR_GROUPS = await Config.get('ldap.server.attribute_for_groups')

        search_attributes = [
            f'{LDAP_ATTRIBUTE_FOR_USERNAME}',
            f'{LDAP_ATTRIBUTE_FOR_MAIL}',
            'cn',
        ]
        if ENABLE_LDAP_GROUP_MANAGEMENT:
            search_attributes.append(f'{LDAP_ATTRIBUTE_FOR_GROUPS}')
            log.debug('LDAP Group Management enabled. Adding %s to search attributes', LDAP_ATTRIBUTE_FOR_GROUPS)
        log.debug('LDAP search attributes: %s', search_attributes)

        search_success = await asyncio.to_thread(
            connection_app.search,
            search_base=LDAP_SEARCH_BASE,
            search_filter=f'(&({LDAP_ATTRIBUTE_FOR_USERNAME}={escape_filter_chars(form_data.user.lower())}){LDAP_SEARCH_FILTERS})',
            attributes=search_attributes,
        )
        if not search_success or not connection_app.entries:
            raise HTTPException(400, detail='User not found in the LDAP server')

        entry = connection_app.entries[0]
        entry_username = entry[f'{LDAP_ATTRIBUTE_FOR_USERNAME}'].value
        email = entry[f'{LDAP_ATTRIBUTE_FOR_MAIL}'].value  # retrieve the Attribute value
        if not email and LDAP_DEFAULT_EMAIL_DOMAIN:
            default_email = f'{form_data.user}@{LDAP_DEFAULT_EMAIL_DOMAIN}'
            if validate_email_format(default_email):
                email = default_email

        username_list = []  # list of usernames from LDAP attribute
        if isinstance(entry_username, list):
            username_list = [str(name).lower() for name in entry_username]
        else:
            username_list = [str(entry_username).lower()]

        # TODO: support multiple emails if LDAP returns a list
        if not email:
            raise HTTPException(400, 'User does not have a valid email address.')
        elif isinstance(email, str):
            email = email.lower()
        elif isinstance(email, list):
            email = email[0].lower()
        else:
            email = str(email).lower()

        cn = str(entry['cn'])  # common name
        user_dn = entry.entry_dn  # user distinguished name

        user_groups = []
        if ENABLE_LDAP_GROUP_MANAGEMENT and LDAP_ATTRIBUTE_FOR_GROUPS in entry:
            group_dns = entry[LDAP_ATTRIBUTE_FOR_GROUPS]
            log.debug('LDAP raw group DNs for user %s: %s', username_list, group_dns)

            if group_dns:
                log.debug('LDAP group_dns original: %s', group_dns)
                log.debug('LDAP group_dns type: %s', type(group_dns))
                log.debug('LDAP group_dns length: %s', len(group_dns))

                if hasattr(group_dns, 'value'):
                    group_dns = group_dns.value
                    log.debug('Extracted .value property: %s', group_dns)
                elif hasattr(group_dns, '__iter__') and not isinstance(group_dns, (str, bytes)):
                    group_dns = list(group_dns)
                    log.debug('Converted to list: %s', group_dns)

                if isinstance(group_dns, list):
                    group_dns = [str(item) for item in group_dns]
                else:
                    group_dns = [str(group_dns)]

                log.debug('LDAP group_dns after processing - type: %s, length: %s', type(group_dns), len(group_dns))

                for group_idx, group_dn in enumerate(group_dns):
                    group_dn = str(group_dn)
                    log.debug('Processing group DN #%s: %s', group_idx + 1, group_dn)

                    try:
                        group_cn = extract_group_cn_from_dn(group_dn)

                        if group_cn:
                            user_groups.append(group_cn)
                        else:
                            log.warning(f'Could not extract CN from group DN: {group_dn}')
                    except Exception as e:
                        log.warning(f'Failed to extract group name from DN {group_dn}: {e}')

                log.info('LDAP groups for user %s: %s (total: %s)', username_list, user_groups, len(user_groups))
            else:
                log.info('No groups found for user %s', username_list)
        elif ENABLE_LDAP_GROUP_MANAGEMENT:
            log.warning(
                f'LDAP Group Management enabled but {LDAP_ATTRIBUTE_FOR_GROUPS} attribute not found in user entry'
            )

        if username_list and form_data.user.lower() in username_list:
            if (await get_mfa_config()).ENABLE_MFA:
                existing = await Users.get_user_by_email(email, db=db)
                if existing:
                    await limit_account(existing.id, 'password')
            # Also needed after binding as the user: the search can match someone else's entry.
            connection_user = Connection(
                server,
                user_dn,
                form_data.password,
                auto_bind='NONE',
                authentication='SIMPLE',
            )
            if not await asyncio.to_thread(connection_user.bind):
                raise HTTPException(400, 'Authentication failed.')

            user = await Users.get_user_by_email(email, db=db)
            if expected_user_id is not None:
                if not user or user.id != expected_user_id:
                    raise HTTPException(400, detail=ERROR_MESSAGES.INVALID_CRED)
                return user
            if not user:
                try:
                    # Insert with default role first to avoid TOCTOU race on
                    # first-user registration.  Matches signup_handler pattern.
                    user = await Auths.insert_new_auth(
                        email=email,
                        password=str(uuid.uuid4()),
                        name=cn,
                        role=await Config.get('ui.default_user_role'),
                        db=db,
                    )

                    if not user:
                        raise HTTPException(500, detail=ERROR_MESSAGES.CREATE_USER_ERROR)

                    # Atomically check if this is the only user *after* the
                    # insert.  Only the single user present should become admin.
                    if await Users.get_num_users(db=db, include_archived=True) == 1:
                        await Users.update_user_role_by_id(user.id, 'admin', db=db)
                        user = await Users.get_user_by_id(user.id, db=db)

                    await apply_default_group_assignment(
                        await Config.get('ui.default_group_id'),
                        user.id,
                        db=db,
                    )

                    await publish_event(
                        request,
                        EVENTS.USER_CREATED,
                        actor=user,
                        subject_id=user.id,
                        source='ldap',
                        data={'role': user.role},
                    )

                except HTTPException:
                    raise
                except Exception as err:
                    log.error(f'LDAP user creation error: {str(err)}')
                    raise HTTPException(500, detail='Internal error occurred during LDAP user creation.')

            user = await Auths.authenticate_user_by_email(email, db=db)

            if user:
                if user.archived_at:
                    raise HTTPException(status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
                if ENABLE_LDAP_GROUP_MANAGEMENT and user_groups:
                    try:
                        if ENABLE_LDAP_GROUP_CREATION:
                            await Groups.create_groups_by_group_names(user.id, user_groups, db=db)
                        await Groups.sync_groups_by_group_names(user.id, user_groups, db=db)
                        log.info('Successfully synced groups for user %s: %s', user.id, user_groups)
                    except Exception as e:
                        log.error(f'Failed to sync groups for user {user.id}: {e}')

                return user
            else:
                raise HTTPException(400, detail=ERROR_MESSAGES.INVALID_CRED)
        else:
            raise HTTPException(400, 'User record mismatch.')
    except HTTPException:
        raise
    except Exception as e:
        log.error(f'LDAP authentication error: {str(e)}')
        raise HTTPException(400, detail='LDAP authentication failed.')


class ReauthenticateForm(BaseModel):
    username: str = ''
    password: SecretStr = SecretStr('')
    authenticator_token: SecretStr = SecretStr('')


@router.post('/reauth/options')
async def confirmation_options(request: Request, user=Depends(get_human_user)):
    await require_same_origin(request)
    options = await verification_methods(request, user)
    if options['providers']:
        request.session['reauth_start'] = {
            'providers': options['providers'],
            'sid': request.state.claims['sid'],
            'user': user.id,
            'time': int(time.time()),
        }
    return options


async def verification_methods(request, user):
    from open_webui.utils.mfa import get_auth, is_mfa_required

    method = request.state.claims.get('auth_method')
    config = await get_mfa_config()
    auth = await get_auth(user.id)
    factor = bool(config.ENABLE_MFA and auth.mfa and auth.mfa.secret and not auth.mfa.reset_required)
    # A trusted header or silent SSO redirect is not an interactive proof.
    providers = (
        [name for name in ('oidc', 'google', 'microsoft') if name in OAUTH_PROVIDERS and name in (user.oauth or {})]
        if method == 'oauth' and not is_mfa_required(method, config)
        else []
    )
    return {
        'password': method in ('password', 'ldap') and ENABLE_PASSWORD_AUTH,
        'ldap': method == 'ldap',
        'factor': is_mfa_required(method, config) or (factor and method in ('oauth', 'trusted_header')),
        'providers': providers,
    }


@router.get('/reauth')
async def reauthentication_status(request: Request, user=Depends(get_human_user)):
    await require_recent_auth(request)
    return {'verified': True}


@router.post('/reauth')
async def reauthenticate(
    request: Request,
    form: ReauthenticateForm,
    user=Depends(get_human_user),
    db: AsyncSession = Depends(get_async_session),
):
    from open_webui.utils import mfa

    await require_same_origin(request)
    options = await verification_methods(request, user)
    claims = request.state.claims

    if not options['password'] and not options['factor']:
        raise HTTPException(403, 'No verification method available. Sign in again.')
    if options['password']:
        password = form.password.get_secret_value()
        if options['ldap']:
            await authenticate_ldap(
                request, LdapForm(user=form.username, password=password), db, expected_user_id=user.id
            )
        else:
            if await signin_rate_limiter.is_limited(request.app.state.redis, user.email.lower()):
                raise HTTPException(429, detail=ERROR_MESSAGES.RATE_LIMIT_EXCEEDED)
            auth = await mfa.get_auth(user.id)
            if options['factor']:
                auth = await mfa.limit_account(
                    user.id, 'password', expected_stamp=claims.get('session_stamp'), check_stamp=True
                )
            if not password or not await verify_password(password, auth.password):
                raise HTTPException(400, detail=ERROR_MESSAGES.INCORRECT_PASSWORD)
    if options['factor']:
        auth = await mfa.limit_account(user.id, 'factor', expected_stamp=claims.get('session_stamp'), check_stamp=True)
        state = auth.mfa.model_copy(deep=True)
        if not state.secret or state.reset_required:
            raise HTTPException(403, 'Sign in again to verify your authenticator.')
        mfa.consume_factor(state, form.authenticator_token.get_secret_value(), False)
        await mfa.save_mfa(auth, state)
    request.session['recent_auth'] = {'sid': claims['sid'], 'time': int(time.time())}
    return {'verified': True}


# Sign In


@router.post('/signin', response_model=SigninResult, dependencies=[Depends(require_login_method)])
async def signin(
    request: Request,
    response: Response,
    form_data: SigninForm,
    db: AsyncSession = Depends(get_async_session),
):
    if not ENABLE_PASSWORD_AUTH:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ERROR_MESSAGES.ACTION_PROHIBITED,
        )

    auth_source = 'password'
    auth = None

    if WEBUI_AUTH_TRUSTED_EMAIL_HEADER:
        auth_source = 'trusted_header'
        if WEBUI_AUTH_TRUSTED_EMAIL_HEADER not in request.headers:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=ERROR_MESSAGES.INVALID_TRUSTED_HEADER)

        email = request.headers[WEBUI_AUTH_TRUSTED_EMAIL_HEADER].lower()
        name = email

        if WEBUI_AUTH_TRUSTED_NAME_HEADER:
            name = request.headers.get(WEBUI_AUTH_TRUSTED_NAME_HEADER, email)
            try:
                name = urllib.parse.unquote(name, encoding='utf-8')
            except Exception as e:
                pass

        if not await Users.get_user_by_email(email.lower(), db=db):
            try:
                await signup_handler(
                    request,
                    email,
                    str(uuid.uuid4()),
                    name,
                    db=db,
                    source='trusted_header',
                )
            except IntegrityError:
                if not await Users.get_user_by_email(email.lower(), db=db):
                    raise

        user = await Auths.authenticate_user_by_email(email, db=db)
        if user:
            if user.archived_at:
                raise HTTPException(status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
            if WEBUI_AUTH_TRUSTED_GROUPS_HEADER:
                group_names = request.headers.get(WEBUI_AUTH_TRUSTED_GROUPS_HEADER, '').split(',')
                group_names = [name.strip() for name in group_names if name.strip()]

                if group_names:
                    await Groups.sync_groups_by_group_names(user.id, group_names, db=db)

            if WEBUI_AUTH_TRUSTED_ROLE_HEADER:
                trusted_role = request.headers.get(WEBUI_AUTH_TRUSTED_ROLE_HEADER, '').lower().strip()
                if trusted_role in {'admin', 'user', 'pending'}:
                    if user.role != trusted_role:
                        updated_user = await Users.update_user_role_by_id(user.id, trusted_role, db=db)
                        if updated_user:
                            user = updated_user
                            await publish_event(
                                request,
                                EVENTS.USER_ROLE_UPDATED,
                                actor=updated_user,
                                subject_id=updated_user.id,
                                source='trusted_header',
                                data={'role': updated_user.role},
                            )
                elif trusted_role:
                    log.warning(f'Ignoring invalid trusted role header value: {trusted_role}')

    elif WEBUI_AUTH == False:
        auth_source = 'system'
        admin_email = 'admin@localhost'
        admin_password = 'admin'

        if await Users.get_user_by_email(admin_email.lower(), db=db):
            authenticated = await Auths.authenticate_user(
                admin_email.lower(),
                lambda pw: verify_password(admin_password, pw),
                db=db,
            )
            user, auth = authenticated if authenticated else (None, None)
        else:
            if await Users.has_users(db=db):
                raise HTTPException(400, detail=ERROR_MESSAGES.EXISTING_USERS)

            await signup_handler(
                request,
                admin_email,
                admin_password,
                'User',
                db=db,
                source='system',
            )

            authenticated = await Auths.authenticate_user(
                admin_email.lower(),
                lambda pw: verify_password(admin_password, pw),
                db=db,
            )
            user, auth = authenticated if authenticated else (None, None)
    else:
        # Repeated wrong passwords from elsewhere must not lock out browsers that already signed in
        device_claims = decode_token(request.cookies.get('device_cookie', '')) or {}
        device_auth = (
            await Auths.get_auth_by_id(device_claims['id'], db=db)
            if device_claims.get('typ') == 'device_cookie'
            else None
        )
        is_known_device = (
            device_auth is not None
            and device_auth.email == form_data.email.lower()
            and device_auth.session_stamp == device_claims.get('session_stamp')
        )
        rate_limit_key = 'device_cookie:' + device_claims['jti'] if is_known_device else form_data.email.lower()
        if await signin_rate_limiter.is_limited(request.app.state.redis, rate_limit_key):
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=ERROR_MESSAGES.RATE_LIMIT_EXCEEDED,
            )

        if (await get_mfa_config()).ENABLE_MFA:
            existing = await Users.get_user_by_email(form_data.email.lower(), db=db)
            if existing:
                await limit_account(existing.id, rate_limit_key if is_known_device else 'password')

        authenticated = await Auths.authenticate_user(
            form_data.email.lower(),
            lambda pw: verify_password(form_data.password, pw),
            db=db,
        )
        user, auth = authenticated if authenticated else (None, None)

    if user:
        return await create_signin_response(request, user, db, response, source=auth_source, auth=auth)
    else:
        raise HTTPException(400, detail=ERROR_MESSAGES.INVALID_CRED)


# Sign Up


async def signup_handler(
    request: Request,
    email: str,
    password: str,
    name: str,
    profile_image_url: str = '/user.png',
    *,
    db: AsyncSession,
    source: str = 'api',
) -> UserModel:
    """
    Core user-creation logic shared by the signup endpoint and
    trusted-header / no-auth auto-registration flows.

    Returns the newly created UserModel.
    Raises HTTPException on failure.
    """
    # Insert with default role first to avoid TOCTOU race on first signup.
    # If has_users() is checked before insert, concurrent requests during
    # first-user registration can all see an empty table and each get admin.
    hashed = await get_password_hash(password)

    user = await Auths.insert_new_auth(
        email=email.lower(),
        password=hashed,
        name=name,
        profile_image_url=profile_image_url,
        role=await Config.get('ui.default_user_role'),
        db=db,
    )
    if not user:
        raise HTTPException(500, detail=ERROR_MESSAGES.CREATE_USER_ERROR)

    # Atomically check if this is the only user *after* the insert.
    # Only the single user present at this point should become admin.
    if await Users.get_num_users(db=db, include_archived=True) == 1:
        await Users.update_user_role_by_id(user.id, 'admin', db=db)
        user = await Users.get_user_by_id(user.id, db=db)
        await Config.upsert({'ui.enable_signup': False})

    await apply_default_group_assignment(
        await Config.get('ui.default_group_id'),
        user.id,
        db=db,
    )

    await publish_event(
        request,
        EVENTS.USER_CREATED,
        actor=user,
        subject_id=user.id,
        source=source,
        data={'role': user.role},
    )

    return user


@router.post('/signup', response_model=SigninResult, dependencies=[Depends(require_login_method)])
async def signup(
    request: Request,
    response: Response,
    form_data: SignupForm,
    db: AsyncSession = Depends(get_async_session),
):
    has_users = await Users.has_users(db=db)

    if WEBUI_AUTH:
        if has_users:
            if not await Config.get('ui.enable_signup') or not await Config.get('ui.enable_login_form'):
                raise HTTPException(status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
        # Don't gate the first admin on ENABLE_SIGNUP: it auto-disables and can persist stale across a DB reset.
        elif not await Config.get('ui.enable_login_form') and not ENABLE_INITIAL_ADMIN_SIGNUP:
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
    else:
        if has_users:
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)

    if not validate_email_format(form_data.email.lower()):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=ERROR_MESSAGES.INVALID_EMAIL_FORMAT)

    if await Users.get_user_by_email(form_data.email.lower(), db=db):
        raise HTTPException(400, detail=ERROR_MESSAGES.EMAIL_TAKEN)

    try:
        try:
            validate_password(form_data.password)
        except Exception as e:
            raise HTTPException(400, detail=str(e))

        user = await signup_handler(
            request,
            form_data.email,
            form_data.password,
            form_data.name,
            form_data.profile_image_url,
            db=db,
        )
        await publish_event(
            request,
            EVENTS.AUTH_SIGNED_UP,
            actor=user,
            subject_id=user.id,
            subject_type='user',
            data={'email': user.email},
        )
        return await create_signin_response(request, user, db, response, source='password')
    except HTTPException:
        raise
    except Exception as err:
        log.error(f'Signup error: {str(err)}')
        raise HTTPException(500, detail='An internal error occurred during signup.')


@router.post('/signout')
async def signout(request: Request, response: Response, db: AsyncSession = Depends(get_async_session)):
    # get auth token from headers or cookies
    token = None
    auth_header = request.headers.get('Authorization')
    if auth_header:
        auth_cred = get_http_authorization_cred(auth_header)
        if auth_cred is not None:
            token = auth_cred.credentials
    if token is None:
        token = request.cookies.get('token')

    data = decode_token(token) if token else None
    refresh_cookie = request.cookies.get(REFRESH_COOKIE)
    if refresh_cookie:
        await require_same_origin(request)
        # Logout must still revoke the session after its short-lived access token expires.
        refresh_claims = decode_token(refresh_cookie)
        if refresh_claims and refresh_claims.get('typ') == 'refresh' and refresh_claims.get('sid'):
            if not data or not data.get('sid') or data['sid'] == refresh_claims['sid']:
                data = refresh_claims

    oauth_session_id = request.cookies.get('oauth_session_id')
    session = await OAuthSessions.get_session_by_id(oauth_session_id, db=db) if oauth_session_id else None

    if data and data.get('typ', 'session') in {'session', 'refresh'} and data.get('id') and data.get('sid'):
        actor = await Users.get_user_by_id(data['id'], db=db)
        await revoke_session(data['sid'], data['id'])
        if session and session.user_id == data['id']:
            sessions = await OAuthSessions.get_sessions_by_user_id(session.user_id, db=db)
            # Keep the only session for this provider: automations and API key calls use it
            if any(other.provider == session.provider and other.id != session.id for other in sessions):
                await OAuthSessions.delete_session_by_id(session.id, db=db)
        await publish_event(
            request,
            EVENTS.AUTH_LOGGED_OUT,
            actor=actor,
            subject_id=actor.id if actor else None,
            subject_type='user' if actor else None,
            **({'source': 'oauth', 'data': {'auth_method': 'oauth', 'provider': session.provider}} if session else {}),
        )

    clear_browser_cookies(response)
    try:
        request.session.clear()
    except Exception:
        pass
    response.delete_cookie('owui-session')
    response.delete_cookie('oui-session')
    response.delete_cookie('oauth_id_token')

    if oauth_session_id:
        response.delete_cookie('oauth_session_id')

        # If a custom end_session_endpoint is configured (e.g. AWS Cognito), redirect
        # there directly instead of attempting OIDC discovery.
        openid_end_session_endpoint = await Config.get('oauth.end_session_endpoint')
        if openid_end_session_endpoint:
            return JSONResponse(
                status_code=200,
                content={
                    'status': True,
                    'redirect_url': openid_end_session_endpoint,
                },
                headers=response.headers,
            )

        openid_provider_url = await Config.get('oauth.provider_url')
        oauth_server_metadata_url = (
            request.app.state.oauth_manager.get_server_metadata_url(session.provider) if session else None
        ) or openid_provider_url

        if session and oauth_server_metadata_url:
            oauth_id_token = session.token.get('id_token')
            try:
                async with ClientSession(trust_env=True) as session:
                    async with session.get(oauth_server_metadata_url, ssl=AIOHTTP_CLIENT_SESSION_SSL) as r:
                        if r.status == 200:
                            openid_data = await r.json()
                            logout_url = openid_data.get('end_session_endpoint')

                            if logout_url:
                                return JSONResponse(
                                    status_code=200,
                                    content={
                                        'status': True,
                                        'redirect_url': f'{logout_url}?id_token_hint={oauth_id_token}'
                                        + (
                                            f'&post_logout_redirect_uri={WEBUI_AUTH_SIGNOUT_REDIRECT_URL}'
                                            if WEBUI_AUTH_SIGNOUT_REDIRECT_URL
                                            else ''
                                        ),
                                    },
                                    headers=response.headers,
                                )
                        else:
                            raise Exception('Failed to fetch OpenID configuration')

            except Exception as e:
                log.error(f'OpenID signout error: {str(e)}')
                raise HTTPException(
                    status_code=500,
                    detail='Failed to sign out from the OpenID provider.',
                    headers=response.headers,
                )

    if WEBUI_AUTH_SIGNOUT_REDIRECT_URL:
        return JSONResponse(
            status_code=200,
            content={
                'status': True,
                'redirect_url': WEBUI_AUTH_SIGNOUT_REDIRECT_URL,
            },
            headers=response.headers,
        )

    return JSONResponse(status_code=200, content={'status': True}, headers=response.headers)


# OAuth Session Management


@router.delete('/oauth/sessions/{provider:path}', response_model=bool)
async def delete_oauth_session_by_provider(
    request: Request,
    provider: str,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    """
    Disconnect the current user's OAuth session for a specific provider.
    The provider string matches the 'provider' field in the oauth_session table
    (e.g. 'mcp:server-id' for MCP connections).
    """
    result = await OAuthSessions.delete_sessions_by_user_id_and_provider(user.id, provider, db=db)
    if not result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail='No OAuth session found for this provider',
        )
    await publish_event(
        request,
        EVENTS.AUTH_OAUTH_SESSION_DELETED,
        actor=user,
        subject_id=user.id,
        subject_type='user',
        data={'provider': provider},
    )
    return True


# Add User


@router.post('/add', response_model=AddUserResponse, response_model_exclude_none=True)
async def add_user(
    request: Request,
    form_data: AddUserForm,
    user=Depends(get_admin_user),
    db: AsyncSession = Depends(get_async_session),
):
    admin_user = user
    if not validate_email_format(form_data.email.lower()):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=ERROR_MESSAGES.INVALID_EMAIL_FORMAT)

    if await Users.get_user_by_email(form_data.email.lower(), db=db):
        raise HTTPException(400, detail=ERROR_MESSAGES.EMAIL_TAKEN)

    try:
        try:
            validate_password(form_data.password)
        except Exception as e:
            raise HTTPException(400, detail=str(e))

        hashed = await get_password_hash(form_data.password)
        user = await Auths.insert_new_auth(
            form_data.email.lower(),
            hashed,
            form_data.name,
            form_data.profile_image_url,
            form_data.role,
            db=db,
        )

        if user:
            await apply_default_group_assignment(
                await Config.get('ui.default_group_id'),
                user.id,
                db=db,
            )
            await publish_event(
                request,
                EVENTS.USER_CREATED,
                actor=admin_user,
                subject_id=user.id,
                source='admin',
                data={'role': user.role},
            )

            if not ENABLE_BEARER_SESSIONS or is_browser_request(request) or (await get_mfa_config()).ENABLE_MFA:
                return user.model_dump()
            auth = await Auths.get_auth_by_id(user.id, db=db)
            # The administrator receives only a short-lived access credential.
            result = await start_session(
                user.id, {'session_stamp': auth.session_stamp}, name='Admin-created session', browser=True
            )
            return {
                'token': result['token'],
                'token_type': 'Bearer',
                'id': user.id,
                'email': user.email,
                'name': user.name,
                'role': user.role,
                'profile_image_url': f'/api/v1/users/{user.id}/profile/image',
            }
        else:
            raise HTTPException(500, detail=ERROR_MESSAGES.CREATE_USER_ERROR)
    except HTTPException:
        raise
    except Exception as err:
        log.error(f'Add user error: {str(err)}')
        raise HTTPException(500, detail='An internal error occurred while adding the user.')


# Get Admin Details


@router.get('/admin/details')
async def get_admin_details(
    request: Request, user=Depends(get_current_user), db: AsyncSession = Depends(get_async_session)
):
    if await Config.get('auth.admin.show'):
        admin_email = await Config.get('auth.admin.email')
        admin_name = None

        if admin_email:
            admin = await Users.get_user_by_email(admin_email, db=db)
            if admin:
                admin_name = admin.name
        else:
            admin = await Users.get_first_user(db=db)
            if admin:
                admin_email = admin.email
                admin_name = admin.name

        return {
            'name': admin_name,
            'email': admin_email,
        }
    else:
        raise HTTPException(400, detail=ERROR_MESSAGES.ACTION_PROHIBITED)


# Toggle Sign Up


@router.get('/admin/config')
async def get_admin_config(request: Request, user=Depends(get_admin_user)):
    return await get_config_values(ADMIN_CONFIG_KEYS)


class AdminConfig(MfaConfigForm):
    SHOW_ADMIN_DETAILS: bool
    ADMIN_EMAIL: str | None = None
    WEBUI_URL: str
    ENABLE_LOGIN_FORM: bool = True
    ENABLE_SIGNUP: bool
    ENABLE_API_KEYS: bool
    ENABLE_API_KEYS_ENDPOINT_RESTRICTIONS: bool
    API_KEYS_ALLOWED_ENDPOINTS: str
    DEFAULT_USER_ROLE: str
    DEFAULT_GROUP_ID: str
    DEFAULT_INTERFACE_SETTINGS: dict | None = None
    I18N: dict[str, dict[str, StrictStr]] | None = None
    ENABLE_REAUTHENTICATION: bool = ENABLE_REAUTHENTICATION
    REAUTHENTICATION_MAX_AGE: str = REAUTHENTICATION_MAX_AGE
    BROWSER_SESSION_MAX_AGE: str = Field(validation_alias=AliasChoices('BROWSER_SESSION_MAX_AGE', 'JWT_EXPIRES_IN'))
    ENABLE_COMMUNITY_SHARING: bool
    ENABLE_MESSAGE_RATING: bool
    ENABLE_FOLDERS: bool
    FOLDER_MAX_FILE_COUNT: int | str | None = None
    AUTOMATION_MAX_COUNT: int | str | None = None
    AUTOMATION_MIN_INTERVAL: int | str | None = None
    AUTOMATION_MAX_CONCURRENT: int | None = Field(default=None, gt=0)
    AUTOMATION_CODE_TIMEOUT: int | None = Field(default=None, gt=0)
    ENABLE_AUTOMATIONS: bool
    ENABLE_AUTOMATION_WEBHOOKS: bool = True
    ENABLE_CHANNELS: bool
    ENABLE_TEAMS: bool = False
    ENABLE_TASKS: bool = False
    ENABLE_CANVAS: bool = True
    ENABLE_ARTIFACTS: bool = True
    ENABLE_COMMENTS: bool = False
    ENABLE_NOTIFICATIONS: bool = True
    ENABLE_ENCRYPTED_CHANNELS: bool = False
    ENABLE_APPS: bool = False
    ENABLE_TETHER: bool = True
    CHANNEL_MODEL_RESPONSE_MODE: str = 'thread'
    ENABLE_CALENDAR: bool
    ENABLE_CALENDAR_SUBSCRIPTIONS: bool = True
    ENABLE_CALENDAR_PUBLISHING: bool = True
    ENABLE_CALENDAR_CALDAV: bool = True
    ENABLE_MEMORIES: bool
    ENABLE_MEMORY_SYSTEM_CONTEXT: bool
    ENABLE_SKILL_LAZY_LOADING: bool = False
    SKILL_CONTENT_MAX_CHARS: int | None = Field(default=None, gt=0, strict=True)
    SKILL_PREVIEW_MAX_CHARS: int | None = Field(default=None, gt=0, strict=True)
    VIEW_CHAT_MAX_CHARS: int | None = Field(default=None, gt=0, strict=True)
    TOOL_OUTPUT_MAX_CHARS: int | None = Field(default=None, gt=0, strict=True)
    ENABLE_TOOL_SANDBOX: bool = False
    TOOL_SANDBOX_ENGINE: str = 'monty'
    ENABLE_NOTES: bool
    ENABLE_USER_WEBHOOKS: bool
    ENABLE_USER_STATUS: bool
    PENDING_USER_OVERLAY_TITLE: str | None = None
    PENDING_USER_OVERLAY_CONTENT: str | None = None
    RESPONSE_WATERMARK: str | None = None

    @field_validator('AUTOMATION_MAX_CONCURRENT', mode='before')
    @classmethod
    def empty_is_unset(cls, value):
        # Older saves stored no limit as '', which the settings page sends back unchanged.
        return None if value == '' else value

    @field_validator('I18N')
    @classmethod
    def validate_i18n(cls, value):
        if value is None:
            raise ValueError('I18N must be a dictionary')
        unsafe_keys = {'__proto__', 'prototype', 'constructor'}

        def placeholders(text):
            return {match.strip() for match in re.findall(r'\{\{\s*-?\s*([^},]+)(?:,[^}]+)?\s*\}\}', text)}

        cleaned = {}
        for locale, entries in value.items():
            if not locale.strip() or locale in unsafe_keys:
                raise ValueError(f'Invalid language: {locale}')
            translations = {}
            for key, text in entries.items():
                if not key.strip() or key in unsafe_keys:
                    raise ValueError(f'Invalid translation key: {key}')
                if text.strip():
                    if placeholders(key) and placeholders(key) != placeholders(text):
                        raise ValueError(f'Interpolation placeholders do not match: {locale}: {key}')
                    translations[key] = text
            if translations:
                cleaned[locale] = translations
        return cleaned


async def validate_browser_session_max_age(value: str) -> None:
    if not re.fullmatch(r'-1|0|\d+(?:\.\d+)?(?:ms|s|m|h|d|w)', value):
        raise HTTPException(422, 'Enter a browser session duration such as 30m or 4w. Use -1 or 0 for SESSION_MAX_AGE.')
    try:
        await session_max_age_seconds(value)
    except (ValueError, OverflowError):
        raise HTTPException(422, 'Browser session max age must be a valid duration of at least 1 second.') from None


@router.post('/admin/config')
async def update_admin_config(request: Request, form_data: AdminConfig, user=Depends(get_admin_user)):
    await validate_browser_session_max_age(form_data.BROWSER_SESSION_MAX_AGE)
    updates = config_updates(form_data.model_dump(), ADMIN_CONFIG_KEYS)
    policy = await Config.get_many(ENABLE_REAUTHENTICATION_KEY, REAUTHENTICATION_MAX_AGE_KEY)
    for field in ('ENABLE_REAUTHENTICATION', 'REAUTHENTICATION_MAX_AGE'):
        key = ADMIN_CONFIG_KEYS[field]
        if field not in form_data.model_fields_set or updates[key] == policy[key]:
            updates.pop(key, None)
    if REAUTHENTICATION_MAX_AGE_KEY in updates:
        try:
            reauthentication_seconds(form_data.REAUTHENTICATION_MAX_AGE)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
    if ENABLE_REAUTHENTICATION_KEY in updates or REAUTHENTICATION_MAX_AGE_KEY in updates:
        # Enforce the current policy before an administrator can relax it.
        await require_recent_auth(request)
    for field, key in MFA_CONFIG_KEYS.items():
        if field not in form_data.model_fields_set:
            updates.pop(key, None)
    if 'ENABLE_LOGIN_FORM' not in form_data.model_fields_set:
        updates.pop('ui.enable_login_form', None)
    if 'ENABLE_ENCRYPTED_CHANNELS' not in form_data.model_fields_set:
        updates.pop('channels.encryption.enable', None)
    if 'ENABLE_COMMENTS' not in form_data.model_fields_set:
        updates.pop('comments.enable', None)
    if 'ENABLE_NOTIFICATIONS' not in form_data.model_fields_set:
        updates.pop('notifications.enable', None)
    if 'ENABLE_APPS' not in form_data.model_fields_set:
        updates.pop('apps.enable', None)
    if 'ENABLE_TETHER' not in form_data.model_fields_set:
        updates.pop('tether.enable', None)
    if 'I18N' not in form_data.model_fields_set:
        updates.pop('ui.i18n', None)
    if 'ENABLE_SKILL_LAZY_LOADING' not in form_data.model_fields_set:
        updates.pop('skills.lazy_loading.enable', None)
    if 'SKILL_CONTENT_MAX_CHARS' not in form_data.model_fields_set:
        updates.pop('skills.content_max_chars', None)
    if 'SKILL_PREVIEW_MAX_CHARS' not in form_data.model_fields_set:
        updates.pop('skills.preview_max_chars', None)
    if 'VIEW_CHAT_MAX_CHARS' not in form_data.model_fields_set:
        updates.pop('chats.view_max_chars', None)
    if 'TOOL_OUTPUT_MAX_CHARS' not in form_data.model_fields_set:
        updates.pop('tools.output_max_chars', None)
    if 'ENABLE_TOOL_SANDBOX' not in form_data.model_fields_set:
        updates.pop('tools.sandbox.enable', None)
    if 'TOOL_SANDBOX_ENGINE' not in form_data.model_fields_set or form_data.TOOL_SANDBOX_ENGINE not in ['monty']:
        updates.pop('tools.sandbox.engine', None)
    updates['ui.default_interface_settings'] = form_data.DEFAULT_INTERFACE_SETTINGS or {}
    updates['folders.max_file_count'] = int(form_data.FOLDER_MAX_FILE_COUNT) if form_data.FOLDER_MAX_FILE_COUNT else ''
    updates['automations.max_count'] = int(form_data.AUTOMATION_MAX_COUNT) if form_data.AUTOMATION_MAX_COUNT else ''
    updates['automations.min_interval'] = (
        int(form_data.AUTOMATION_MIN_INTERVAL) if form_data.AUTOMATION_MIN_INTERVAL else ''
    )
    # Code runs always need a limit, so an empty field keeps the current one.
    if form_data.AUTOMATION_CODE_TIMEOUT is None:
        updates.pop('automations.code_timeout', None)
    if 'AUTOMATION_MAX_CONCURRENT' not in form_data.model_fields_set:
        updates.pop('automations.max_concurrent', None)

    if form_data.DEFAULT_USER_ROLE not in ['pending', 'user', 'admin']:
        updates.pop('ui.default_user_role', None)

    if form_data.CHANNEL_MODEL_RESPONSE_MODE not in ['thread', 'channel']:
        updates.pop('channels.model_response_mode', None)

    changed = await update_mfa_config(request, updates)
    return {**(await get_config_values(ADMIN_CONFIG_KEYS)), 'sessions_revoked': changed}


class LdapServerConfig(BaseModel):
    label: str
    host: str
    port: int | None = None
    attribute_for_mail: str = 'mail'
    default_email_domain: str = ''
    attribute_for_username: str = 'uid'
    app_dn: str
    app_dn_password: str
    search_base: str
    search_filters: str = ''
    use_tls: bool = True
    certificate_path: str | None = None
    validate_cert: bool = True
    ciphers: str | None = 'ALL'
    enable_group_management: bool = False
    enable_group_creation: bool = False
    attribute_for_groups: str = 'memberOf'


@router.get('/admin/config/ldap/server', response_model=LdapServerConfig)
async def get_ldap_server(request: Request, user=Depends(get_admin_user)):
    return await get_config_values(LDAP_SERVER_CONFIG_KEYS)


@router.post('/admin/config/ldap/server')
async def update_ldap_server(request: Request, form_data: LdapServerConfig, user=Depends(get_admin_user)):
    required_fields = [
        'label',
        'host',
        'attribute_for_mail',
        'attribute_for_username',
        'search_base',
    ]
    for key in required_fields:
        value = getattr(form_data, key)
        if not value:
            raise HTTPException(400, detail=ERROR_MESSAGES.REQUIRED_FIELD_EMPTY(key))

    # The group attribute is what group management reads from the directory
    # entry; an empty value would make group sync silently do nothing.
    if form_data.enable_group_management and not (form_data.attribute_for_groups or '').strip():
        raise HTTPException(400, detail=ERROR_MESSAGES.REQUIRED_FIELD_EMPTY('attribute_for_groups'))

    updates = config_updates(form_data.model_dump(), LDAP_SERVER_CONFIG_KEYS)
    updates['ldap.server.app_dn'] = form_data.app_dn or ''
    updates['ldap.server.app_password'] = form_data.app_dn_password or ''
    await Config.upsert(updates)
    return await get_config_values(LDAP_SERVER_CONFIG_KEYS)


@router.get('/admin/config/ldap')
async def get_ldap_config(request: Request, user=Depends(get_admin_user)):
    return {'ENABLE_LDAP': await Config.get('ldap.enable')}


class LdapConfigForm(BaseModel):
    enable_ldap: bool | None = None


@router.post('/admin/config/ldap')
async def update_ldap_config(request: Request, form_data: LdapConfigForm, user=Depends(get_admin_user)):
    await Config.upsert({'ldap.enable': form_data.enable_ldap})
    return {'ENABLE_LDAP': await Config.get('ldap.enable')}


# API Key


class OAuthConfigForm(BaseModel):
    """All OAuth/OIDC settings exposed to the admin panel."""

    # General OAuth
    ENABLE_OAUTH: bool | None = None
    ENABLE_OAUTH_SIGNUP: bool | None = None
    OAUTH_MERGE_ACCOUNTS_BY_EMAIL: bool | None = None
    OAUTH_AUTO_REDIRECT: bool | None = None
    OAUTH_ALLOWED_DOMAINS: str | None = None
    OAUTH_BLOCKED_GROUPS: str | None = None

    # Role management
    ENABLE_OAUTH_ROLE_MANAGEMENT: bool | None = None
    OAUTH_ROLES_CLAIM: str | None = None
    OAUTH_ADMIN_ROLES: str | None = None
    OAUTH_ALLOWED_ROLES: str | None = None

    # Group management
    ENABLE_OAUTH_GROUP_MANAGEMENT: bool | None = None
    ENABLE_OAUTH_GROUP_CREATION: bool | None = None
    OAUTH_GROUP_CLAIM: str | None = None
    OAUTH_GROUP_DEFAULT_SHARE: bool | str | None = None

    # OIDC provider settings
    OAUTH_PROVIDER_NAME: str | None = None
    OPENID_PROVIDER_URL: str | None = None
    OAUTH_CLIENT_ID: str | None = None
    OAUTH_CLIENT_SECRET: str | None = None
    OPENID_REDIRECT_URI: str | None = None
    OAUTH_SCOPES: str | None = None
    OAUTH_CODE_CHALLENGE_METHOD: str | None = None
    OAUTH_TOKEN_ENDPOINT_AUTH_METHOD: str | None = None
    OPENID_END_SESSION_ENDPOINT: str | None = None
    OAUTH_TIMEOUT: int | str | None = None
    OAUTH_CLIENT_TIMEOUT: int | str | None = None

    # Claims
    OAUTH_EMAIL_CLAIM: str | None = None
    OAUTH_USERNAME_CLAIM: str | None = None
    OAUTH_PICTURE_CLAIM: str | None = None
    OAUTH_SUB_CLAIM: str | None = None
    OAUTH_AUDIENCE: str | None = None

    # Profile update toggles
    OAUTH_UPDATE_EMAIL_ON_LOGIN: bool | None = None
    OAUTH_UPDATE_NAME_ON_LOGIN: bool | None = None
    OAUTH_UPDATE_PICTURE_ON_LOGIN: bool | None = None

    # Token
    OAUTH_REFRESH_TOKEN_INCLUDE_SCOPE: bool | None = None


OAUTH_COMMA_LIST_FIELDS = {
    'OAUTH_ALLOWED_DOMAINS',
    'OAUTH_ADMIN_ROLES',
    'OAUTH_ALLOWED_ROLES',
}


OAUTH_CONFIG_KEYS = {
    'ENABLE_OAUTH': 'oauth.enable',
    'ENABLE_OAUTH_SIGNUP': 'oauth.enable_signup',
    'OAUTH_MERGE_ACCOUNTS_BY_EMAIL': 'oauth.merge_accounts_by_email',
    'OAUTH_AUTO_REDIRECT': 'oauth.auto_redirect',
    'OAUTH_ALLOWED_DOMAINS': 'oauth.allowed_domains',
    'OAUTH_BLOCKED_GROUPS': 'oauth.blocked_groups',
    'ENABLE_OAUTH_ROLE_MANAGEMENT': 'oauth.enable_role_mapping',
    'OAUTH_ROLES_CLAIM': 'oauth.roles_claim',
    'OAUTH_ADMIN_ROLES': 'oauth.admin_roles',
    'OAUTH_ALLOWED_ROLES': 'oauth.allowed_roles',
    'ENABLE_OAUTH_GROUP_MANAGEMENT': 'oauth.enable_group_mapping',
    'ENABLE_OAUTH_GROUP_CREATION': 'oauth.enable_group_creation',
    'OAUTH_GROUP_CLAIM': 'oauth.group_claim',
    'OAUTH_GROUP_DEFAULT_SHARE': 'oauth.group_default_share',
    'OAUTH_PROVIDER_NAME': 'oauth.provider_name',
    'OPENID_PROVIDER_URL': 'oauth.provider_url',
    'OAUTH_CLIENT_ID': 'oauth.client_id',
    'OAUTH_CLIENT_SECRET': 'oauth.client_secret',
    'OPENID_REDIRECT_URI': 'oauth.redirect_uri',
    'OAUTH_SCOPES': 'oauth.scopes',
    'OAUTH_CODE_CHALLENGE_METHOD': 'oauth.code_challenge_method',
    'OAUTH_TOKEN_ENDPOINT_AUTH_METHOD': 'oauth.token_endpoint_auth_method',
    'OPENID_END_SESSION_ENDPOINT': 'oauth.end_session_endpoint',
    'OAUTH_TIMEOUT': 'oauth.timeout',
    'OAUTH_CLIENT_TIMEOUT': 'oauth.client.timeout',
    'OAUTH_EMAIL_CLAIM': 'oauth.email_claim',
    'OAUTH_USERNAME_CLAIM': 'oauth.username_claim',
    'OAUTH_PICTURE_CLAIM': 'oauth.picture_claim',
    'OAUTH_SUB_CLAIM': 'oauth.sub_claim',
    'OAUTH_AUDIENCE': 'oauth.audience',
    'OAUTH_UPDATE_EMAIL_ON_LOGIN': 'oauth.update_email_on_login',
    'OAUTH_UPDATE_NAME_ON_LOGIN': 'oauth.update_name_on_login',
    'OAUTH_UPDATE_PICTURE_ON_LOGIN': 'oauth.update_picture_on_login',
    'OAUTH_REFRESH_TOKEN_INCLUDE_SCOPE': 'oauth.refresh_token.include_scope',
}


def _format_oauth_form_value(field: str, value):
    if field == 'OAUTH_BLOCKED_GROUPS' and isinstance(value, list):
        # Preserve commas in group names and regex patterns when the form is saved.
        return JSONCodec.dumps(value)
    if field in OAUTH_COMMA_LIST_FIELDS and isinstance(value, list):
        return ','.join(str(item) for item in value)
    return value


def _parse_oauth_update_value(field: str, value):
    if field in OAUTH_COMMA_LIST_FIELDS and isinstance(value, str):
        return [item.strip() for item in value.split(',') if item.strip()]
    if field in {'OAUTH_TIMEOUT', 'OAUTH_CLIENT_TIMEOUT'} and value == '':
        return ''
    return value


async def get_oauth_config_values() -> dict:
    values = await Config.get_many(*OAUTH_CONFIG_KEYS.values())
    form_values = {
        field: _format_oauth_form_value(field, values[storage_key])
        for field, storage_key in OAUTH_CONFIG_KEYS.items()
        if storage_key in values
    }
    form_values['ENABLE_OAUTH_PERSISTENT_CONFIG'] = Config.OAUTH_PERSISTENT_ENABLED
    return form_values


def oauth_config_updates(data: dict) -> dict:
    return {
        OAUTH_CONFIG_KEYS[field]: _parse_oauth_update_value(field, value)
        for field, value in data.items()
        if field in OAUTH_CONFIG_KEYS
    }


class OAuthConfigResponse(OAuthConfigForm):
    ENABLE_OAUTH_PERSISTENT_CONFIG: bool


@router.get('/admin/config/oauth', response_model=OAuthConfigResponse)
async def get_oauth_config(request: Request, user=Depends(get_admin_user)):
    return await get_oauth_config_values()


@router.post('/admin/config/oauth', response_model=OAuthConfigResponse)
async def update_oauth_config(request: Request, form_data: OAuthConfigForm, user=Depends(get_admin_user)):
    try:
        oauth_client_kwargs(form_data.OAUTH_SCOPES, form_data.OAUTH_TIMEOUT, form_data.OAUTH_CODE_CHALLENGE_METHOD)
    except ValueError as e:
        raise HTTPException(400, detail=str(e))
    await Config.upsert(oauth_config_updates(form_data.model_dump(exclude_none=True)))
    return await get_oauth_config_values()


async def _check_api_key_permission(request: Request, user, db: AsyncSession):
    if not await Config.get('auth.enable_api_keys') or (
        user.role != 'admin'
        and not await has_permission(user.id, 'features.api_keys', await Config.get('user.permissions'), db=db)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ERROR_MESSAGES.API_KEY_CREATION_NOT_ALLOWED,
        )


# create api key
@router.post('/api_key', response_model=ApiKey)
async def generate_api_key(
    request: Request, user=Depends(get_current_user), db: AsyncSession = Depends(get_async_session)
):
    await _check_api_key_permission(request, user, db)

    await require_recent_auth(request)
    api_key = create_api_key()
    success = await Users.update_user_api_key_by_id(user.id, api_key, db=db)

    if success:
        await publish_event(
            request,
            EVENTS.AUTH_API_KEY_CREATED,
            actor=user,
            subject_id=user.id,
            subject_type='user',
        )
        return {
            'api_key': api_key,
        }
    else:
        raise HTTPException(500, detail=ERROR_MESSAGES.CREATE_API_KEY_ERROR)


# delete api key
@router.delete('/api_key', response_model=bool)
async def delete_api_key(
    request: Request, user=Depends(get_current_user), db: AsyncSession = Depends(get_async_session)
):
    await _check_api_key_permission(request, user, db)
    success = await Users.delete_user_api_key_by_key_id(f'key_{user.id}', user.id, db=db)
    if success:
        await publish_event(
            request,
            EVENTS.AUTH_API_KEY_DELETED,
            actor=user,
            subject_id=user.id,
            subject_type='user',
        )
    return success


# get api key
@router.get('/api_key', response_model=ApiKey)
async def get_api_key(request: Request, user=Depends(get_current_user), db: AsyncSession = Depends(get_async_session)):
    await _check_api_key_permission(request, user, db)
    api_key = await Users.get_user_api_key_hint_by_id(user.id, db=db)
    if api_key:
        return {
            'api_key': api_key,
        }
    else:
        raise HTTPException(404, detail=ERROR_MESSAGES.API_KEY_NOT_FOUND)


# list user api keys
@router.get('/api_keys', response_model=list[ApiKeyResponse])
async def list_api_keys(
    request: Request,
    user=Depends(get_human_user),
    db: AsyncSession = Depends(get_async_session),
):
    await _check_api_key_permission(request, user, db)
    return await Users.get_user_api_keys_by_user_id(user.id, db=db)


# create named user api key
@router.post('/api_keys', response_model=ApiKeyCreatedResponse, status_code=status.HTTP_201_CREATED)
async def create_user_api_key_endpoint(
    request: Request,
    response: Response,
    form_data: ApiKeyCreateForm,
    user=Depends(get_human_user),
    db: AsyncSession = Depends(get_async_session),
):
    await _check_api_key_permission(request, user, db)
    await require_recent_auth(request)

    if form_data.expires_at is not None and form_data.expires_at <= int(time.time()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail='Expiration timestamp must be in the future.',
        )

    api_key = create_api_key()
    try:
        created = await Users.create_user_api_key(
            user_id=user.id,
            key=api_key,
            name=form_data.name,
            expires_at=form_data.expires_at,
            db=db,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    await publish_event(
        request,
        EVENTS.AUTH_API_KEY_CREATED,
        actor=user,
        subject_id=user.id,
        subject_type='user',
        data={'key_id': created.id},
    )
    response.headers['Cache-Control'] = 'no-store'
    return created


# revoke specific user api key
@router.delete('/api_keys/{key_id}', response_model=bool)
async def delete_user_api_key_endpoint(
    key_id: str,
    request: Request,
    key_prefix: str | None = None,
    user=Depends(get_human_user),
    db: AsyncSession = Depends(get_async_session),
):
    await _check_api_key_permission(request, user, db)
    try:
        deleted = await Users.delete_user_api_key_by_key_id(
            key_id,
            user.id,
            db=db,
            expected_key_prefix=key_prefix,
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(e),
        ) from None
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.API_KEY_NOT_FOUND,
        )

    await publish_event(
        request,
        EVENTS.AUTH_API_KEY_DELETED,
        actor=user,
        subject_id=user.id,
        subject_type='user',
        data={'key_id': key_id},
    )
    return True


# Token Exchange


class TokenExchangeForm(BaseModel):
    token: str  # OAuth access token from external provider


async def get_token_client_id(client, token: str) -> str | None:
    """Return the OAuth client_id a token was minted for, when the provider supports introspection."""
    try:
        metadata = await client.load_server_metadata()
        introspection_endpoint = metadata.get('introspection_endpoint')
        if not introspection_endpoint:
            log.warning('Token exchange trusted-client check requires an introspection_endpoint')
            return None

        async with ClientSession(trust_env=True) as session:
            async with session.post(
                introspection_endpoint,
                data={'token': token, 'token_type_hint': 'access_token'},
                headers={
                    'Authorization': encode_basic_auth(client.client_id, client.client_secret or '', encoding='latin1')
                },
                ssl=AIOHTTP_CLIENT_SESSION_SSL,
            ) as r:
                if r.status != 200:
                    log.warning(f'Token introspection returned {r.status}')
                    return None
                introspection = await r.json()

        if not introspection.get('active'):
            log.warning('Token introspection reports the token is inactive')
            return None

        return introspection.get('client_id')
    except Exception as e:
        log.warning(f'Token introspection failed: {e}')
        return None


@router.post(
    '/oauth/{provider}/token/exchange', response_model=SigninResult, dependencies=[Depends(require_login_method)]
)
async def token_exchange(
    request: Request,
    response: Response,
    provider: str,
    form_data: TokenExchangeForm,
    db: AsyncSession = Depends(get_async_session),
):
    """
    Exchange an external OAuth provider token for an OpenWebUI JWT.
    This endpoint is disabled by default. Set ENABLE_OAUTH_TOKEN_EXCHANGE=True to enable.
    """
    if not ENABLE_OAUTH_TOKEN_EXCHANGE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail='Token exchange is disabled',
        )

    if token_exchange_rate_limiter and await token_exchange_rate_limiter.is_limited(
        request.app.state.redis, request.client.host if request.client else 'unknown'
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=ERROR_MESSAGES.RATE_LIMIT_EXCEEDED,
        )

    provider = provider.lower()

    # Check if provider is configured
    if provider not in OAUTH_PROVIDERS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.OAUTH_NOT_CONFIGURED(provider),
        )
    # Get the OAuth client for this provider
    oauth_manager = request.app.state.oauth_manager
    client = oauth_manager.get_client(provider)
    if not client:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.OAUTH_NOT_CONFIGURED(provider),
        )

    if OAUTH_TOKEN_EXCHANGE_TRUSTED_CLIENT_IDS:
        token_client_id = await get_token_client_id(client, form_data.token)
        if not token_client_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail='Unable to determine which client the token was issued to',
            )
        if token_client_id not in OAUTH_TOKEN_EXCHANGE_TRUSTED_CLIENT_IDS:
            log.warning('Token exchange denied: token was issued to an untrusted client for %s', provider)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
            )

    # Validate the token by calling the userinfo endpoint
    try:
        token_data = {'access_token': form_data.token, 'token_type': 'Bearer'}
        user_data = await client.userinfo(token=token_data)

        if not user_data:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail='Invalid token or unable to fetch user info',
            )
    except Exception as e:
        log.warning(f'Token exchange failed for provider {provider}: {e}')
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail='Invalid token or unable to validate with provider',
        )

    # Extract user information from the token claims
    email_claim = await Config.get('oauth.email_claim', 'email')

    # Get sub claim
    sub_claim = await Config.get('oauth.sub_claim')
    sub = user_data.get(sub_claim or OAUTH_PROVIDERS[provider].get('sub_claim', 'sub'))
    if not sub:
        log.warning(f'Token exchange failed: sub claim missing from user data')
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Token missing required 'sub' claim",
        )
    sub = str(sub)

    email = user_data.get(email_claim, '')
    if not email:
        log.warning(f'Token exchange failed: email claim missing from user data')
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail='Token missing required email claim',
        )
    email = email.lower()

    # Enforce domain allowlist — same check as the normal OAuth callback
    oauth_allowed_domains = await Config.get('oauth.allowed_domains', [])
    if isinstance(oauth_allowed_domains, str):
        oauth_allowed_domains = [domain.strip() for domain in oauth_allowed_domains.split(',') if domain.strip()]
    if '*' not in oauth_allowed_domains and email.split('@')[-1] not in oauth_allowed_domains:
        log.warning(f'Token exchange denied: email domain not in allowed domains list')
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )

    # Try to find the user by OAuth sub
    user = await Users.get_user_by_oauth_sub(provider, sub, db=db)

    if not user and await Config.get('oauth.merge_accounts_by_email'):
        # Try to find by email if merge is enabled
        user = await Users.get_user_by_email(email, db=db)
        if user and not user.archived_at:
            # Link the OAuth sub to this user
            user = await Users.update_user_oauth_by_id(user.id, provider, sub, db=db) or user

    if user and user.archived_at:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )

    if user:
        provider_oauth = (user.oauth or {}).get(provider) if isinstance(user.oauth, dict) else None
        # Lazy repair for legacy rows that stored numeric provider ids as JSON numbers.
        if isinstance(provider_oauth, dict) and provider_oauth.get('sub') != sub:
            user = await Users.update_user_oauth_by_id(user.id, provider, sub, db=db) or user

    if not user:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail='User not found. Please sign in via the web interface first.',
        )

    # The provider's userinfo endpoint has already accepted this token.
    # Keep an empty dict for opaque tokens so exchange role checks still apply.
    token_claims = {}
    try:
        token_claims = jwt.decode(form_data.token, options={'verify_signature': False})
    except jwt.PyJWTError as e:
        log.debug('Token exchange: cannot decode token claims: %s', e)

    user = await oauth_manager.update_user_role_from_oauth(
        request=request,
        user=user,
        user_data=user_data,
        provider=provider,
        token_claims=token_claims,
        db=db,
    )
    if await Config.get('oauth.enable_group_mapping'):
        await oauth_manager.update_user_groups(
            request=request,
            user=user,
            user_data=user_data,
            default_permissions=await Config.get('user.permissions'),
            token_claims=token_claims,
            db=db,
        )

    # Exchanging a provider access token does not prove interactive authentication.
    return await create_signin_response(request, user, db, response=response, source='oauth', auth_time=0)
