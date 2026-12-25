import asyncio
import base64
import copy
import fnmatch
import hashlib
import logging
import re
import sys
import urllib
import uuid
import weakref
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import partialmethod
from types import SimpleNamespace
from typing import Literal, Optional

import aiohttp
import jwt
from authlib.integrations.starlette_client import OAuth, StarletteOAuth2App
from authlib.oauth2.rfc6749.errors import OAuth2Error
from authlib.oidc.core import UserInfo
from cryptography.fernet import Fernet, InvalidToken
from fastapi import (
    HTTPException,
    status,
)
from joserfc.errors import BadSignatureError
from joserfc.jwk import OctKey
from joserfc.jws import JWSRegistry
from mcp.client.auth.utils import (
    is_valid_client_metadata_url,
    should_use_client_metadata_url,
    validate_authorization_response_iss,
)
from mcp.shared.auth import (
    OAuthClientMetadata as MCPOAuthClientMetadata,
)
from mcp.shared.auth import (
    OAuthMetadata,
)
from open_webui.config import (
    BROWSER_SESSION_MAX_AGE,
    BROWSER_SESSION_MAX_AGE_KEY,
    DEFAULT_USER_ROLE,
    ENABLE_OAUTH,
    ENABLE_OAUTH_GROUP_CREATION,
    ENABLE_OAUTH_GROUP_MANAGEMENT,
    ENABLE_OAUTH_ROLE_MANAGEMENT,
    ENABLE_OAUTH_SIGNUP,
    OAUTH_ACCESS_TOKEN_REQUEST_INCLUDE_CLIENT_ID,
    OAUTH_ADMIN_ROLES,
    OAUTH_ALLOWED_DOMAINS,
    OAUTH_ALLOWED_ROLES,
    OAUTH_AUDIENCE,
    OAUTH_AUTHORIZE_PARAMS,
    OAUTH_BLOCKED_GROUPS,
    OAUTH_CLIENT_TIMEOUT,
    OAUTH_EMAIL_CLAIM,
    OAUTH_GROUP_DEFAULT_SHARE,
    OAUTH_GROUPS_CLAIM,
    OAUTH_GROUPS_SEPARATOR,
    OAUTH_MERGE_ACCOUNTS_BY_EMAIL,
    OAUTH_PICTURE_CLAIM,
    OAUTH_PROVIDERS,
    OAUTH_REFRESH_TOKEN_INCLUDE_SCOPE,
    OAUTH_ROLES_CLAIM,
    OAUTH_ROLES_SEPARATOR,
    OAUTH_SUB_CLAIM,
    OAUTH_UPDATE_EMAIL_ON_LOGIN,
    OAUTH_UPDATE_NAME_ON_LOGIN,
    OAUTH_UPDATE_PICTURE_ON_LOGIN,
    OAUTH_USERNAME_CLAIM,
    WEBHOOK_URL,
    load_oauth_providers,
)
from open_webui.constants import ERROR_MESSAGES
from open_webui.env import (
    AIOHTTP_CLIENT_ALLOW_REDIRECTS,
    AIOHTTP_CLIENT_SESSION_SSL,
    ENABLE_OAUTH_EMAIL_FALLBACK,
    ENABLE_OAUTH_ID_TOKEN_COOKIE,
    ENABLE_TOOL_SERVERS,
    OAUTH_CLIENT_INFO_ENCRYPTION_KEY,
    OAUTH_MAX_SESSIONS_PER_USER,
    REDIS_KEY_PREFIX,
    WEBUI_AUTH_COOKIE_SAME_SITE,
    WEBUI_AUTH_COOKIE_SECURE,
)
from open_webui.events import EVENTS, publish_event
from open_webui.models.auths import Auths
from open_webui.models.config import Config
from open_webui.models.groups import GroupForm, GroupModel, Groups, GroupUpdateForm
from open_webui.models.oauth_sessions import OAuthSessions
from open_webui.models.users import Users
from open_webui.retrieval.web.utils import assert_identity_encoding, get_ssrf_safe_session, validate_url
from open_webui.utils.auth import (
    get_optional_verified_user_from_request,
    get_password_hash,
    get_verified_user_by_id,
    is_recent_auth,
    revoke_user_tokens,
)
from open_webui.utils.groups import apply_default_group_assignment
from open_webui.utils.mfa import CHALLENGE_SECONDS
from open_webui.utils.misc import parse_duration
from open_webui.utils.validate import validate_image_url
from starlette.responses import PlainTextResponse, RedirectResponse

# Some IdPs put private params in ID token JOSE headers (CAS: client_id, CyberArk: app_id).
# Authlib exposes no way to pass a registry, so relax it globally; crit, alg and signature checks still apply.
JWSRegistry.__init__ = partialmethod(JWSRegistry.__init__, strict_check_header=False)


class OAuthLoginClient(StarletteOAuth2App):
    """Authlib client that also verifies ID tokens signed with the client secret."""

    async def parse_id_token(self, token: dict, nonce: Optional[str], **kwargs):
        header = jwt.get_unverified_header(token['id_token'])
        if not header['alg'].startswith('HS'):
            return await super().parse_id_token(token, nonce, **kwargs)
        secret_key = OctKey.import_key(self.client_secret, {'kid': header['kid']} if 'kid' in header else None)
        secret_client = copy.copy(self)
        secret_client.server_metadata = {**self.server_metadata, 'jwks': {'keys': [secret_key.as_dict()]}}
        return await StarletteOAuth2App.parse_id_token(secret_client, token, nonce, **kwargs)


class OAuthClientMetadata(MCPOAuthClientMetadata):
    token_endpoint_auth_method: Literal['none', 'client_secret_basic', 'client_secret_post'] = 'client_secret_post'
    pass


OAuthResourceParameterMode = Literal['auto', 'include', 'omit']


class OAuthClientInformationFull(OAuthClientMetadata):
    issuer: Optional[str] = None  # URL of the OAuth server that issued this client
    resource: Optional[str] = None  # RFC 8707 resource indicator for JWT audience
    oauth_resource_parameter: OAuthResourceParameterMode = 'auto'

    client_id: str
    client_secret: str | None = None
    client_id_issued_at: int | None = None
    client_secret_expires_at: int | None = None

    server_metadata: Optional[OAuthMetadata] = None  # Fetched from the OAuth server


from open_webui.env import GLOBAL_LOG_LEVEL
from open_webui.utils.json_codec import JSONCodec

logging.basicConfig(stream=sys.stdout, level=GLOBAL_LOG_LEVEL)
log = logging.getLogger(__name__)


async def get_system_oauth_token(request, user):
    """Get the system OAuth token for a user.

    Primary path: use the oauth_session_id cookie (browser requests).
    Fallback: look up the user's most recent OAuth session from the DB
    (covers automations, API calls, and other cookie-less contexts).
    """
    oauth_token = None
    try:
        oauth_session_id = request.cookies.get('oauth_session_id', None)
        if oauth_session_id:
            oauth_token = await request.app.state.oauth_manager.get_oauth_token(
                user.id,
                oauth_session_id,
            )

        # Fallback: no cookie (automation, API key, etc.) — use most recent session
        if oauth_token is None:
            sessions = await OAuthSessions.get_sessions_by_user_id(user.id)
            # Filter out MCP-provider sessions — their token refresh is handled
            # separately by oauth_client_manager.  Passing them to the SSO
            # oauth_manager causes a failed refresh and session deletion (#24618).
            sessions = [s for s in sessions if not (s.provider or '').startswith('mcp:')]
            if sessions:
                best = max(sessions, key=lambda s: s.updated_at)
                oauth_token = await request.app.state.oauth_manager.get_oauth_token(
                    user.id,
                    best.id,
                )
    except Exception as e:
        log.error(f'Error getting OAuth token: {e}')
    return oauth_token


OAUTH_RESOURCE_PARAMETER_MODES = {'auto', 'include', 'omit'}

OAUTH_RUNTIME_CONFIG = {
    'DEFAULT_USER_ROLE': ('ui.default_user_role', DEFAULT_USER_ROLE),
    'ENABLE_OAUTH': ('oauth.enable', ENABLE_OAUTH),
    'ENABLE_OAUTH_SIGNUP': ('oauth.enable_signup', ENABLE_OAUTH_SIGNUP),
    'OAUTH_REFRESH_TOKEN_INCLUDE_SCOPE': (
        'oauth.refresh_token.include_scope',
        OAUTH_REFRESH_TOKEN_INCLUDE_SCOPE,
    ),
    'OAUTH_MERGE_ACCOUNTS_BY_EMAIL': (
        'oauth.merge_accounts_by_email',
        OAUTH_MERGE_ACCOUNTS_BY_EMAIL,
    ),
    'ENABLE_OAUTH_ROLE_MANAGEMENT': (
        'oauth.enable_role_mapping',
        ENABLE_OAUTH_ROLE_MANAGEMENT,
    ),
    'ENABLE_OAUTH_GROUP_MANAGEMENT': (
        'oauth.enable_group_mapping',
        ENABLE_OAUTH_GROUP_MANAGEMENT,
    ),
    'ENABLE_OAUTH_GROUP_CREATION': (
        'oauth.enable_group_creation',
        ENABLE_OAUTH_GROUP_CREATION,
    ),
    'OAUTH_GROUP_DEFAULT_SHARE': (
        'oauth.group_default_share',
        OAUTH_GROUP_DEFAULT_SHARE,
    ),
    'OAUTH_BLOCKED_GROUPS': ('oauth.blocked_groups', OAUTH_BLOCKED_GROUPS),
    'OAUTH_ROLES_CLAIM': ('oauth.roles_claim', OAUTH_ROLES_CLAIM),
    'OAUTH_SUB_CLAIM': ('oauth.sub_claim', OAUTH_SUB_CLAIM),
    'OAUTH_GROUPS_CLAIM': ('oauth.group_claim', OAUTH_GROUPS_CLAIM),
    'OAUTH_EMAIL_CLAIM': ('oauth.email_claim', OAUTH_EMAIL_CLAIM),
    'OAUTH_PICTURE_CLAIM': ('oauth.picture_claim', OAUTH_PICTURE_CLAIM),
    'OAUTH_USERNAME_CLAIM': ('oauth.username_claim', OAUTH_USERNAME_CLAIM),
    'OAUTH_ALLOWED_ROLES': ('oauth.allowed_roles', OAUTH_ALLOWED_ROLES),
    'OAUTH_ADMIN_ROLES': ('oauth.admin_roles', OAUTH_ADMIN_ROLES),
    'OAUTH_ALLOWED_DOMAINS': ('oauth.allowed_domains', OAUTH_ALLOWED_DOMAINS),
    'WEBHOOK_URL': ('webhook_url', WEBHOOK_URL),
    'BROWSER_SESSION_MAX_AGE': (BROWSER_SESSION_MAX_AGE_KEY, BROWSER_SESSION_MAX_AGE),
    'OAUTH_UPDATE_PICTURE_ON_LOGIN': (
        'oauth.update_picture_on_login',
        OAUTH_UPDATE_PICTURE_ON_LOGIN,
    ),
    'OAUTH_UPDATE_NAME_ON_LOGIN': (
        'oauth.update_name_on_login',
        OAUTH_UPDATE_NAME_ON_LOGIN,
    ),
    'OAUTH_UPDATE_EMAIL_ON_LOGIN': (
        'oauth.update_email_on_login',
        OAUTH_UPDATE_EMAIL_ON_LOGIN,
    ),
    'OAUTH_AUDIENCE': ('oauth.audience', OAUTH_AUDIENCE),
}


def _default_value(value):
    return getattr(value, 'value', value)


def _get_claim(claims: dict, claim: str) -> list | str | int | None:
    """Read nested or flat claims, preserving explicit empty values and zero."""
    value = claims
    for key in claim.split('.'):
        value = value.get(key) if isinstance(value, dict) else None
    if not isinstance(value, (list, str, int)):
        value = claims.get(claim)
    return value if isinstance(value, (list, str, int)) else None


async def get_oauth_runtime_config() -> SimpleNamespace:
    keys = [key for key, _default in OAUTH_RUNTIME_CONFIG.values()]
    stored = await Config.get_many(*keys)
    values = {name: stored.get(key, _default_value(default)) for name, (key, default) in OAUTH_RUNTIME_CONFIG.items()}
    return SimpleNamespace(**values)


# Conservative default when the provider omits both expires_in and expires_at.
# Matches the value recommended by Authlib's compliance_fix documentation.
DEFAULT_TOKEN_EXPIRY_SECONDS = 3600
NON_EXPIRING_TOKEN_EXPIRES_AT = 253402300799  # 9999-12-31 23:59:59 UTC

# Some OAuth servers send single headers larger than aiohttp's default limit (#34078)
OAUTH_MAX_FIELD_SIZE = 64 * 1024


def _normalize_token_expiry(token: dict) -> dict:
    """Ensure a token dict always has a numeric access-token ``expires_at``.

    Resolution order:
    1. If *expires_at* is already present and non-None, trust it.
    2. Else if *expires_in* is present and non-None, compute *expires_at*.
    3. Else if a *refresh_token* is present, fall back to
       ``DEFAULT_TOKEN_EXPIRY_SECONDS`` and log a warning so operators can
       identify providers that omit expiration.
    4. Otherwise treat the token as non-expiring; there is no refresh path to
       recover from a fabricated short expiry.

    Also stamps *issued_at* for auditing.
    """
    token['issued_at'] = datetime.now().timestamp()

    if token.get('expires_at') is not None:
        expires_at = int(token['expires_at'])
    elif token.get('expires_in') is not None:
        expires_at = int(datetime.now().timestamp() + token['expires_in'])
    elif token.get('refresh_token'):
        log.warning(
            "OAuth token response missing both 'expires_in' and 'expires_at'; "
            f'defaulting to {DEFAULT_TOKEN_EXPIRY_SECONDS}s from now'
        )
        expires_at = int(datetime.now().timestamp() + DEFAULT_TOKEN_EXPIRY_SECONDS)
    else:
        log.info(
            "OAuth token response missing 'expires_in', 'expires_at' and 'refresh_token'; treating token as non-expiring"
        )
        expires_at = NON_EXPIRING_TOKEN_EXPIRES_AT

    token['expires_at'] = expires_at
    return token


FERNET = None

if len(OAUTH_CLIENT_INFO_ENCRYPTION_KEY) != 44:
    key_bytes = hashlib.sha256(OAUTH_CLIENT_INFO_ENCRYPTION_KEY.encode()).digest()
    OAUTH_CLIENT_INFO_ENCRYPTION_KEY = base64.urlsafe_b64encode(key_bytes)
else:
    OAUTH_CLIENT_INFO_ENCRYPTION_KEY = OAUTH_CLIENT_INFO_ENCRYPTION_KEY.encode()

try:
    FERNET = Fernet(OAUTH_CLIENT_INFO_ENCRYPTION_KEY)
except Exception as e:
    log.error(f'Error initializing Fernet with provided key: {e}')
    raise


def encrypt_data(data) -> str:
    """Encrypt data for storage"""
    try:
        data_json = JSONCodec.dumps(data)
        encrypted = FERNET.encrypt(data_json.encode()).decode()
        return encrypted
    except Exception as e:
        log.error(f'Error encrypting data: {e}')
        raise


def decrypt_data(data: str):
    """Decrypt data from storage"""
    decrypted = FERNET.decrypt(data.encode()).decode()
    return JSONCodec.loads(decrypted)


def _build_oauth_callback_error_message(e: Exception) -> str:
    """
    Produce a user-facing callback error string with actionable context.
    Keeps the message short and strips newlines for safe redirect usage.
    """
    if isinstance(e, OAuth2Error):
        parts = [p for p in [e.error, e.description] if p]
        detail = ' - '.join(parts)
    elif isinstance(e, HTTPException):
        detail = e.detail if isinstance(e.detail, str) else str(e.detail)
    elif isinstance(e, aiohttp.ClientResponseError):
        detail = f'Upstream provider returned {e.status}: {e.message}'
    elif isinstance(e, aiohttp.ClientError):
        detail = str(e)
    elif isinstance(e, KeyError):
        missing = str(e).strip("'")
        if missing.lower() == 'state':
            detail = 'Missing state parameter in callback (session may have expired)'
        else:
            detail = f"Missing expected key '{missing}' in OAuth response"
    else:
        detail = str(e)

    detail = detail.replace('\n', ' ').strip()
    if not detail:
        detail = e.__class__.__name__

    message = f'OAuth callback failed: {detail}'
    return message[:197] + '...' if len(message) > 200 else message


def is_in_blocked_groups(group_name: str, groups: list) -> bool:
    """
    Check if a group name matches any blocked pattern.
    Supports exact matches, shell-style wildcards (*, ?), and regex patterns.

    Args:
        group_name: The group name to check
        groups: List of patterns to match against

    Returns:
        True if the group is blocked, False otherwise
    """
    if not groups:
        return False

    for group_pattern in groups:
        if not group_pattern:  # Skip empty patterns
            continue

        # Exact match
        if group_name == group_pattern:
            return True

        # Try as regex pattern first if it contains regex-specific characters
        if any(char in group_pattern for char in ['^', '$', '[', ']', '(', ')', '{', '}', '+', '\\', '|']):
            try:
                # Use the original pattern as-is for regex matching
                if re.search(group_pattern, group_name):
                    return True
            except re.error:
                # If regex is invalid, fall through to wildcard check
                pass

        # Shell-style wildcard match (supports * and ?)
        if '*' in group_pattern or '?' in group_pattern:
            if fnmatch.fnmatch(group_name, group_pattern):
                return True

    return False


def _parse_blocked_groups(value) -> list[str]:
    """Accept JSON arrays, persisted lists, and comma-separated admin input."""
    if isinstance(value, str):
        try:
            parsed = JSONCodec.loads(value)
        except JSONCodec.JSONDecodeError:
            parsed = None
        value = parsed if isinstance(parsed, list) else [group.strip() for group in value.split(',')]
    if not isinstance(value, list):
        return []
    return [group for group in value if isinstance(group, str) and group]


def get_parsed_and_base_url(server_url) -> tuple[urllib.parse.ParseResult, str]:
    parsed = urllib.parse.urlparse(server_url)
    base_url = f'{parsed.scheme}://{parsed.netloc}'
    return parsed, base_url


@dataclass
class ProtectedResourceMetadata:
    """RFC 9728 Protected Resource Metadata fields relevant to OAuth flows."""

    resource: str | None = None
    authorization_servers: list[str] = field(default_factory=list)
    scopes_supported: list[str] = field(default_factory=list)

    def get_discovery_urls(self, server_url: str) -> list[str]:
        """Build all candidate OAuth discovery URLs from this metadata and the server URL."""
        urls = []
        for auth_server in self.authorization_servers:
            urls.extend(_build_well_known_urls(auth_server.rstrip('/')))
        urls.extend(_build_well_known_urls(server_url))
        return urls


async def get_protected_resource_metadata(server_url: str) -> ProtectedResourceMetadata:
    """
    Fetch RFC 9728 Protected Resource Metadata from an MCP server.

    https://modelcontextprotocol.io/specification/2025-03-26/basic/authorization

    Returns:
        ProtectedResourceMetadata with the resource indicator (RFC 8707)
        and authorization server URLs discovered from the metadata document.
    """
    authorization_servers = []
    resource = None
    scopes = []
    try:
        async with aiohttp.ClientSession(trust_env=True, max_field_size=OAUTH_MAX_FIELD_SIZE) as session:
            async with session.post(
                server_url,
                json={'jsonrpc': '2.0', 'method': 'initialize', 'params': {}, 'id': 1},
                headers={'Content-Type': 'application/json'},
                ssl=AIOHTTP_CLIENT_SESSION_SSL,
            ) as response:
                # Discover Protected Resource Metadata regardless of HTTP status.
                # A 401 carries a WWW-Authenticate header pointing at the PRM, but
                # some MCP servers (e.g. Google's gmail/drive/calendar remote MCPs)
                # answer 200 to an anonymous `initialize`, so we must still fall
                # back to the RFC 9728 well-known URIs when there is no 401/header.
                resource_metadata_urls = []
                match = re.search(
                    r'resource_metadata=(?:"([^"]+)"|([^\s,]+))',
                    response.headers.get('WWW-Authenticate', ''),
                )
                if match:
                    resource_metadata_urls = [match.group(1) or match.group(2)]
                    log.debug('Found resource_metadata URL: %s', resource_metadata_urls[0])
                else:
                    # Fall back to well-known resource metadata URIs (RFC 9728 §4.2)
                    parsed, base_url = get_parsed_and_base_url(server_url)
                    if parsed.path and parsed.path != '/':
                        path = parsed.path.rstrip('/')
                        resource_metadata_urls.append(
                            urllib.parse.urljoin(base_url, f'/.well-known/oauth-protected-resource{path}')
                        )
                    resource_metadata_urls.append(
                        urllib.parse.urljoin(base_url, '/.well-known/oauth-protected-resource')
                    )
                    log.debug('No resource_metadata in header, trying well-known URIs: %s', resource_metadata_urls)

                # Fetch Protected Resource metadata from candidate URLs
                for resource_metadata_url in resource_metadata_urls:
                    try:
                        async with session.get(
                            resource_metadata_url, ssl=AIOHTTP_CLIENT_SESSION_SSL
                        ) as resource_response:
                            if resource_response.status == 200:
                                resource_metadata = await resource_response.json()

                                resource = resource_metadata.get('resource') or None
                                if resource:
                                    log.debug('Discovered resource indicator: %s', resource)

                                servers = resource_metadata.get('authorization_servers', [])
                                scopes = resource_metadata.get('scopes_supported', [])
                                if scopes:
                                    log.debug('Discovered resource scopes: %s', scopes)

                                if servers:
                                    authorization_servers = servers
                                    log.debug('Discovered authorization servers: %s', servers)
                                    break
                    except Exception as e:
                        log.debug('Failed to fetch resource metadata from %s: %s', resource_metadata_url, e)
                        continue
    except Exception as e:
        log.debug('MCP Protected Resource discovery failed: %s', e)

    return ProtectedResourceMetadata(
        resource=resource, authorization_servers=authorization_servers, scopes_supported=scopes
    )


def _build_well_known_urls(server_url: str) -> list[str]:
    """Build RFC 8414 / OIDC Discovery well-known URLs for a server URL."""
    parsed, base_url = get_parsed_and_base_url(server_url)
    urls = []

    if parsed.path and parsed.path != '/':
        path = parsed.path.rstrip('/')
        urls.extend(
            [
                urllib.parse.urljoin(base_url, f'/.well-known/oauth-authorization-server{path}'),
                urllib.parse.urljoin(base_url, f'/.well-known/openid-configuration{path}'),
                urllib.parse.urljoin(base_url, f'{path}/.well-known/openid-configuration'),
            ]
        )

    urls.extend(
        [
            urllib.parse.urljoin(base_url, '/.well-known/oauth-authorization-server'),
            urllib.parse.urljoin(base_url, '/.well-known/openid-configuration'),
        ]
    )

    return urls


async def get_discovery_urls(server_url) -> list[str]:
    """Convenience: get all OAuth discovery URLs for a server URL."""
    metadata = await get_protected_resource_metadata(server_url)
    return metadata.get_discovery_urls(server_url)


async def _get_oauth_server_metadata(
    server_url: str, resource_metadata: ProtectedResourceMetadata
) -> tuple[OAuthMetadata, str | None]:
    async with aiohttp.ClientSession(trust_env=True, max_field_size=OAUTH_MAX_FIELD_SIZE) as session:
        for url in resource_metadata.get_discovery_urls(server_url):
            async with session.get(url, ssl=AIOHTTP_CLIENT_SESSION_SSL) as response:
                if response.status != 200:
                    continue
                try:
                    return OAuthMetadata.model_validate(await response.json()), url
                except Exception as e:
                    log.error(f'Error parsing OAuth metadata from {url}: {e}')

    if resource_metadata.authorization_servers:
        raise ValueError(f'Could not discover the OAuth authorization server metadata for {server_url}')

    # MCP 2025-03-26 defines origin-level defaults for servers without discovery.
    _, base_url = get_parsed_and_base_url(server_url)
    return OAuthMetadata(
        issuer=base_url,
        authorization_endpoint=f'{base_url}/authorize',
        token_endpoint=f'{base_url}/token',
        registration_endpoint=f'{base_url}/register',
    ), None


# TODO: Some OAuth providers require Initial Access Tokens (IATs) for dynamic client registration.
# This is not currently supported.
async def get_oauth_client_info_with_dynamic_client_registration(
    request,
    client_id: str,
    oauth_server_url: str,
    oauth_server_key: Optional[str] = None,
    oauth_scope: str | None = None,
) -> OAuthClientInformationFull:
    try:
        webui_url = await Config.get('webui.url')
        redirect_base_url = (str(webui_url or request.base_url)).rstrip('/')

        oauth_client_metadata = OAuthClientMetadata(
            # LICENSE covers this Open WebUI OAuth client identifier.
            # Do not alter, remove, obscure, or replace it except as LICENSE permits:
            # https://docs.openwebui.com/license.
            client_name='Open WebUI',
            redirect_uris=[f'{redirect_base_url}/oauth/clients/{client_id}/callback'],
            grant_types=['authorization_code', 'refresh_token'],
            response_types=['code'],
        )

        # Attempt to fetch OAuth server metadata to get registration endpoint & scopes
        resource_metadata = await get_protected_resource_metadata(oauth_server_url)
        resource = resource_metadata.resource

        # Prefer the resource-specific scopes from the Protected Resource Metadata
        # (RFC 9728) over the AS's full scopes_supported catalog, for least
        # privilege. Mirrors the static-credentials flow (#24690).
        scope_override = ' '.join(oauth_scope.replace(',', ' ').split()) if oauth_scope else None
        if scope_override:
            oauth_client_metadata.scope = scope_override
        elif resource_metadata.scopes_supported:
            oauth_client_metadata.scope = ' '.join(resource_metadata.scopes_supported)

        oauth_server_metadata, oauth_server_metadata_url = await _get_oauth_server_metadata(
            oauth_server_url, resource_metadata
        )
        if oauth_client_metadata.scope is None and oauth_server_metadata.scopes_supported is not None:
            oauth_client_metadata.scope = ' '.join(oauth_server_metadata.scopes_supported)

        if (
            oauth_server_metadata.token_endpoint_auth_methods_supported
            and oauth_client_metadata.token_endpoint_auth_method
            not in oauth_server_metadata.token_endpoint_auth_methods_supported
        ):
            oauth_client_metadata.token_endpoint_auth_method = (
                oauth_server_metadata.token_endpoint_auth_methods_supported[0]
            )

        registration_url = None
        if oauth_server_metadata.registration_endpoint:
            registration_url = str(oauth_server_metadata.registration_endpoint)
        else:
            _, base_url = get_parsed_and_base_url(oauth_server_url)
            registration_url = urllib.parse.urljoin(base_url, '/register')

        registration_data = oauth_client_metadata.model_dump(
            exclude_none=True,
            mode='json',
            by_alias=True,
        )

        # Perform dynamic client registration and return client info
        async with aiohttp.ClientSession(trust_env=True, max_field_size=OAUTH_MAX_FIELD_SIZE) as session:
            async with session.post(
                registration_url, json=registration_data, ssl=AIOHTTP_CLIENT_SESSION_SSL
            ) as oauth_client_registration_response:
                try:
                    registration_response_json = await oauth_client_registration_response.json()

                    # The mcp package requires optional unset values to be None. If an empty string is passed, it gets validated and fails.
                    # This replaces all empty strings with None.
                    registration_response_json = {
                        k: (None if v == '' else v) for k, v in registration_response_json.items()
                    }
                    oauth_client_info = OAuthClientInformationFull.model_validate(
                        {
                            **registration_response_json,
                            # RFC 7591: the server may omit scope; keep the requested one.
                            'scope': registration_response_json.get('scope') or oauth_client_metadata.scope,
                            'issuer': oauth_server_metadata_url,
                            'server_metadata': oauth_server_metadata,
                            'resource': resource,
                        }
                    )
                    log.info(
                        'Dynamic client registration successful at %s, client_id: %s',
                        registration_url,
                        oauth_client_info.client_id,
                    )
                    return oauth_client_info
                except Exception as e:
                    error_text = None
                    try:
                        error_text = await oauth_client_registration_response.text()
                        log.error(
                            f'Dynamic client registration failed at {registration_url}: {oauth_client_registration_response.status} - {error_text}'
                        )
                    except Exception as e:
                        pass

                    log.error(f'Error parsing client registration response: {e}')
                    raise Exception(
                        f'Dynamic client registration failed: {error_text}'
                        if error_text
                        else 'Error parsing client registration response'
                    )
        raise Exception('Dynamic client registration failed')
    except Exception as e:
        log.error(f'Exception during dynamic client registration: {e}')
        raise e


async def get_oauth_client_info_with_static_credentials(
    request,
    client_id: str,
    oauth_server_url: str,
    oauth_client_id: str,
    oauth_client_secret: str,
    oauth_scope: str | None = None,
) -> OAuthClientInformationFull:
    """
    Build an OAuthClientInformationFull from user-provided static credentials.
    Performs server metadata discovery to resolve authorization/token endpoints,
    but skips dynamic client registration entirely.
    """
    try:
        webui_url = await Config.get('webui.url')
        redirect_base_url = (str(webui_url or request.base_url)).rstrip('/')
        redirect_uri = f'{redirect_base_url}/oauth/clients/{client_id}/callback'

        # Discover server metadata (authorization endpoint, token endpoint, scopes, etc.)
        resource_metadata = await get_protected_resource_metadata(oauth_server_url)
        resource = resource_metadata.resource
        oauth_server_metadata, oauth_server_metadata_url = await _get_oauth_server_metadata(
            oauth_server_url, resource_metadata
        )

        # Use scopes from the Protected Resource Metadata (RFC 9728) if available.
        # Unlike the Authorization Server's scopes_supported (which is a full catalog
        # of every scope the server can grant), the PRM scopes_supported represents
        # what this specific resource requires — making it safe to request them all.
        scope = (' '.join(oauth_scope.replace(',', ' ').split()) if oauth_scope else None) or (
            ' '.join(resource_metadata.scopes_supported) if resource_metadata.scopes_supported else None
        )

        # Determine token_endpoint_auth_method
        token_endpoint_auth_method = 'client_secret_post'
        if (
            oauth_server_metadata.token_endpoint_auth_methods_supported
            and token_endpoint_auth_method not in oauth_server_metadata.token_endpoint_auth_methods_supported
        ):
            # List order is no preference; prefer a method that sends the secret
            if 'client_secret_basic' in oauth_server_metadata.token_endpoint_auth_methods_supported:
                token_endpoint_auth_method = 'client_secret_basic'
            else:
                token_endpoint_auth_method = oauth_server_metadata.token_endpoint_auth_methods_supported[0]

        oauth_client_info = OAuthClientInformationFull(
            client_id=oauth_client_id,
            client_secret=oauth_client_secret,
            redirect_uris=[redirect_uri],
            grant_types=['authorization_code', 'refresh_token'],
            response_types=['code'],
            scope=scope,
            token_endpoint_auth_method=token_endpoint_auth_method,
            issuer=oauth_server_metadata_url,
            server_metadata=oauth_server_metadata,
            resource=resource,
        )

        log.info(
            'Static OAuth client info built for %s using metadata from %s', oauth_client_id, oauth_server_metadata_url
        )
        return oauth_client_info
    except Exception as e:
        log.error(f'Exception building static OAuth client info: {e}')
        raise e


async def get_oauth_client_info_with_client_id_metadata_document(
    request,
    client_id: str,
    oauth_server_url: str,
    oauth_scope: str | None = None,
) -> OAuthClientInformationFull:
    """
    Build an OAuthClientInformationFull whose client_id is the URL of a Client ID Metadata
    Document served by Open WebUI (MCP authorization spec). The authorization server fetches
    that URL itself, so nothing is registered and there is no client secret.
    """
    try:
        webui_url = await Config.get('webui.url')
        base_url = (str(webui_url or request.base_url)).rstrip('/')
        client_metadata_url = f'{base_url}/oauth/clients/{client_id}/metadata'
        if not is_valid_client_metadata_url(client_metadata_url):
            raise ValueError(
                f'Client ID Metadata Documents need Open WebUI at a public HTTPS address (WEBUI_URL), not {base_url}'
            )

        resource_metadata = await get_protected_resource_metadata(oauth_server_url)
        oauth_server_metadata, oauth_server_metadata_url = await _get_oauth_server_metadata(
            oauth_server_url, resource_metadata
        )
        if not should_use_client_metadata_url(oauth_server_metadata, client_metadata_url):
            raise ValueError("This server doesn't accept Client ID Metadata Documents")

        # Same least-privilege scope choice as the static-credentials flow.
        scope = (' '.join(oauth_scope.replace(',', ' ').split()) if oauth_scope else None) or (
            ' '.join(resource_metadata.scopes_supported) if resource_metadata.scopes_supported else None
        )

        oauth_client_info = OAuthClientInformationFull(
            # LICENSE covers this Open WebUI OAuth client identifier.
            # Do not alter, remove, obscure, or replace it except as LICENSE permits:
            # https://docs.openwebui.com/license.
            client_name='Open WebUI',
            client_id=client_metadata_url,
            redirect_uris=[f'{base_url}/oauth/clients/{client_id}/callback'],
            grant_types=['authorization_code', 'refresh_token'],
            response_types=['code'],
            scope=scope,
            token_endpoint_auth_method='none',
            issuer=oauth_server_metadata_url,
            server_metadata=oauth_server_metadata,
            resource=resource_metadata.resource,
        )

        log.info('Client ID Metadata Document client info built at %s', client_metadata_url)
        return oauth_client_info
    except Exception as e:
        log.error(f'Exception building Client ID Metadata Document client info: {e}')
        raise e


def get_client_id_metadata_document(oauth_client_info: OAuthClientInformationFull) -> dict | None:
    """The Client ID Metadata Document for a client whose client_id is its own URL, else None."""
    if not is_valid_client_metadata_url(oauth_client_info.client_id):
        return None

    return oauth_client_info.model_dump(
        mode='json',
        exclude_none=True,
        include={
            'client_id',
            'client_name',
            'redirect_uris',
            'grant_types',
            'response_types',
            'scope',
            'token_endpoint_auth_method',
        },
    )


def resolve_oauth_client_info(connection: dict) -> dict:
    """
    Decrypt OAuth client info from a tool server connection config.

    For oauth_2.1_static, overlays admin-provided credentials from
    info.oauth_client_id and info.oauth_client_secret onto the blob.
    """
    info = connection.get('info') or {}
    data = decrypt_data(info.get('oauth_client_info', ''))

    if connection.get('auth_type') == 'oauth_2.1_static':
        if info.get('oauth_client_id') and info.get('oauth_client_secret'):
            data['client_id'] = info['oauth_client_id']
            data['client_secret'] = info['oauth_client_secret']

    return data


def normalize_oauth_resource_parameter(value: str | None) -> OAuthResourceParameterMode:
    if value in OAUTH_RESOURCE_PARAMETER_MODES:
        return value
    return 'auto'


def get_connection_oauth_resource_parameter(connection: dict) -> OAuthResourceParameterMode:
    info = connection.get('info') or {}
    config = connection.get('config') or {}
    return normalize_oauth_resource_parameter(
        info.get('oauth_resource_parameter') or config.get('oauth_resource_parameter')
    )


def apply_connection_oauth_options(connection: dict, oauth_client_info: dict) -> dict:
    info = connection.get('info') or {}
    config = connection.get('config') or {}
    oauth_scope = info.get('oauth_scope') or config.get('oauth_scope')
    oauth_scope = ' '.join(oauth_scope.replace(',', ' ').split()) if oauth_scope else None

    options = {
        **oauth_client_info,
        'oauth_resource_parameter': get_connection_oauth_resource_parameter(connection),
    }
    if oauth_scope:
        options['scope'] = oauth_scope
    return options


def get_connection_oauth_signature(connection: dict) -> tuple:
    """Comparable key for the connection fields that define a registered MCP OAuth client."""
    info = connection.get('info') or {}
    config = connection.get('config') or {}
    return (
        connection.get('url'),
        connection.get('auth_type', 'none'),
        info.get('oauth_client_info', ''),
        info.get('oauth_client_id'),
        info.get('oauth_client_secret'),
        info.get('oauth_scope') or config.get('oauth_scope'),
        get_connection_oauth_resource_parameter(connection),
    )


def scope_has_resource_indicator(scope: str | None) -> bool:
    if not scope:
        return False
    return any(scope_value.startswith(('https://', 'http://', 'api://')) for scope_value in scope.split())


def should_send_oauth_resource(client_info: OAuthClientInformationFull | None) -> bool:
    if not client_info or not client_info.resource:
        return False

    mode = normalize_oauth_resource_parameter(client_info.oauth_resource_parameter)
    if mode == 'omit':
        return False
    if mode == 'include':
        return True

    return not scope_has_resource_indicator(client_info.scope)


def uses_google_authorization_server(client_info: OAuthClientInformationFull) -> bool:
    server_metadata = client_info.server_metadata
    return server_metadata is not None and server_metadata.authorization_endpoint.host == 'accounts.google.com'


def build_oauth_request_params(client_info: OAuthClientInformationFull | None) -> dict:
    if not client_info:
        return {}

    params = {}
    if client_info.scope:
        params['scope'] = client_info.scope
    if should_send_oauth_resource(client_info):
        params['resource'] = client_info.resource
    # Google only issues a refresh token for offline access, and only re-issues it on a fresh consent.
    if uses_google_authorization_server(client_info):
        params['access_type'] = 'offline'
        params['prompt'] = 'consent'
    return params


async def recover_oauth_client_metadata(connection: dict, oauth_client_info: dict) -> dict:
    if oauth_client_info.get('scope') and oauth_client_info.get('resource'):
        return oauth_client_info

    server_url = connection.get('url')
    if not server_url:
        return oauth_client_info

    try:
        resource_metadata = await get_protected_resource_metadata(server_url)
    except Exception as e:
        log.debug('Unable to recover OAuth metadata for %s: %s', server_url, e)
        return oauth_client_info

    recovered = {**oauth_client_info}
    if not recovered.get('scope') and resource_metadata.scopes_supported:
        recovered['scope'] = ' '.join(resource_metadata.scopes_supported)
        log.info('Recovered OAuth scopes for %s from protected resource metadata', server_url)

    if not recovered.get('resource') and resource_metadata.resource:
        recovered['resource'] = resource_metadata.resource

    return recovered


OAUTH_REFRESH_LOCK_TIMEOUT = 60
OAUTH_REFRESH_LOCKS: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()


class OAuthSessionRefresher:
    async def _refresh_token(self, session) -> dict:
        """
        Refresh an OAuth token if needed, with concurrency protection.

        Args:
            session: The OAuth session object

        Returns:
            dict: Refreshed token data, or None if refresh failed
        """
        redis = self.app.state.redis
        if redis:
            # Shared across workers and replicas
            refresh_lock = redis.lock(
                f'{REDIS_KEY_PREFIX}:oauth:refresh_lock:{session.id}',
                timeout=OAUTH_REFRESH_LOCK_TIMEOUT,
                blocking_timeout=OAUTH_REFRESH_LOCK_TIMEOUT,
            )
        else:
            refresh_lock = OAUTH_REFRESH_LOCKS.setdefault(session.id, asyncio.Lock())

        # Cancel a stalled refresh before another worker can acquire the expired lease
        async with refresh_lock, asyncio.timeout(OAUTH_REFRESH_LOCK_TIMEOUT / 2):
            # Another request may have refreshed while we waited; its refresh token is now spent
            current_session = await OAuthSessions.get_session_by_id(session.id)
            if current_session and current_session.token != session.token:
                return current_session.token

            try:
                # Perform the actual refresh
                refreshed_token = await self._perform_token_refresh(session)

                if refreshed_token:
                    # Update the session with new token data
                    session = await OAuthSessions.update_session_by_id(session.id, refreshed_token)
                    log.info('Successfully refreshed token for session %s', session.id)
                    return session.token
                else:
                    log.error(f'Failed to refresh token for session {session.id}')
                    return None

            except (aiohttp.ClientError, asyncio.TimeoutError):
                # Transient provider failure: the grant is still valid, keep the session
                raise
            except Exception as e:
                log.error(f'Error refreshing token for session {session.id}: {e}')
                return None


class OAuthClientManager(OAuthSessionRefresher):
    def __init__(self, app):
        self.oauth = OAuth()
        self.app = app
        self.clients = {}

    def add_client(self, client_id, oauth_client_info: OAuthClientInformationFull):
        kwargs = {
            'name': client_id,
            'client_id': oauth_client_info.client_id,
            'client_secret': oauth_client_info.client_secret,
            'client_kwargs': {
                'follow_redirects': True,
                **({'timeout': int(OAUTH_CLIENT_TIMEOUT)} if OAUTH_CLIENT_TIMEOUT else {}),
                **({'scope': oauth_client_info.scope} if oauth_client_info.scope else {}),
                **(
                    {'token_endpoint_auth_method': oauth_client_info.token_endpoint_auth_method}
                    if oauth_client_info.token_endpoint_auth_method
                    else {}
                ),
            },
            'server_metadata_url': (oauth_client_info.issuer if oauth_client_info.issuer else None),
        }

        # Defense-in-depth: when the server metadata is already known, pass the
        # authorization/token endpoints explicitly so authlib does not rely solely
        # on refetching server_metadata_url (which may be missing/unreachable) to
        # resolve them. Prevents RuntimeError: Missing "authorize_url". (#26647)
        server_metadata = oauth_client_info.server_metadata
        if server_metadata is not None:
            if getattr(server_metadata, 'authorization_endpoint', None):
                kwargs['authorize_url'] = str(server_metadata.authorization_endpoint)
            if getattr(server_metadata, 'token_endpoint', None):
                kwargs['access_token_url'] = str(server_metadata.token_endpoint)

        # Default to S256 for OAuth 2.1 (PKCE is mandatory per RFC 9700)
        kwargs['code_challenge_method'] = 'S256'

        # Only remove PKCE if metadata explicitly excludes S256
        if (
            oauth_client_info.server_metadata
            and oauth_client_info.server_metadata.code_challenge_methods_supported
            and isinstance(
                oauth_client_info.server_metadata.code_challenge_methods_supported,
                list,
            )
            and 'S256' not in oauth_client_info.server_metadata.code_challenge_methods_supported
        ):
            del kwargs['code_challenge_method']

        self.clients[client_id] = {
            'client': self.oauth.register(**kwargs),
            'client_info': oauth_client_info,
        }
        return self.clients[client_id]

    async def ensure_client_from_config(self, client_id):
        """Load, refresh, or remove an MCP OAuth client to match TOOL_SERVER_CONNECTIONS."""
        if not ENABLE_TOOL_SERVERS:
            raise HTTPException(status_code=403, detail='Tool servers are disabled')

        clients = self.clients
        entry = clients.get(client_id)
        if not client_id.startswith('mcp:'):
            return entry['client'] if entry else None

        try:
            connections = await Config.get('tool_server.connections', [])
        except Exception:
            return entry['client'] if entry else None

        for connection in connections or []:
            if connection.get('type', 'openapi') != 'mcp':
                continue
            if connection.get('auth_type', 'none') not in ('oauth_2.1', 'oauth_2.1_static', 'oauth_2.1_cimd'):
                continue

            info = connection.get('info') or {}
            server_id = info.get('id')
            if not server_id:
                continue

            expected_client_id = f'mcp:{server_id}'
            if client_id != expected_client_id:
                continue

            if not info.get('oauth_client_info', ''):
                continue

            config_signature = get_connection_oauth_signature(connection)
            if entry and entry.get('config_signature') == config_signature:
                return entry['client']

            try:
                oauth_client_info = resolve_oauth_client_info(connection)
                oauth_client_info = await recover_oauth_client_metadata(connection, oauth_client_info)
                oauth_client_info = apply_connection_oauth_options(connection, oauth_client_info)
                client_info_model = OAuthClientInformationFull(**oauth_client_info)
                if self.clients is not clients:
                    return self.clients.get(client_id, {}).get('client')
                current_entry = self.clients.get(client_id)
                if current_entry is not entry:
                    return current_entry['client'] if current_entry else None
                if current_entry is not None:
                    self.remove_client(client_id)
                new_entry = self.add_client(client_id, client_info_model)
                new_entry['config_signature'] = config_signature
                return new_entry['client']
            except InvalidToken:
                if self.clients is clients and entry and self.clients.get(client_id) is entry:
                    self.remove_client(client_id)
                log.error(
                    'Failed to lazily add OAuth client %s from config: InvalidToken. '
                    'Stored OAuth client data is invalid; reconnect this tool server. '
                    'Is WEBUI_SECRET_KEY set and unchanged?',
                    expected_client_id,
                )
                return None
            except Exception as e:
                if self.clients is clients and entry and self.clients.get(client_id) is entry:
                    self.remove_client(client_id)
                log.error(
                    'Failed to lazily add OAuth client %s from config: %s',
                    expected_client_id,
                    f'{type(e).__name__}: {e}' if str(e) else type(e).__name__,
                )
                return None

        if self.clients is clients and entry and self.clients.get(client_id) is entry:
            self.remove_client(client_id)
        return None

    def remove_client(self, client_id):
        if client_id in self.clients:
            del self.clients[client_id]
            log.info('Removed OAuth client %s', client_id)

        if hasattr(self.oauth, '_clients'):
            if client_id in self.oauth._clients:
                self.oauth._clients.pop(client_id, None)

        if hasattr(self.oauth, '_registry'):
            if client_id in self.oauth._registry:
                self.oauth._registry.pop(client_id, None)

        return True

    async def sync_from_config(self) -> int:
        """Reconcile in-memory MCP OAuth clients with the persisted tool_server.connections config."""
        connections = await Config.get('tool_server.connections', []) if ENABLE_TOOL_SERVERS else []
        replacement = OAuthClientManager(self.app)
        for connection in connections or []:
            if connection.get('type', 'openapi') != 'mcp':
                continue
            auth_type = connection.get('auth_type', 'none')
            if auth_type not in ('oauth_2.1', 'oauth_2.1_static', 'oauth_2.1_cimd'):
                continue

            server_id = (connection.get('info') or {}).get('id')
            oauth_client_info = (connection.get('info') or {}).get('oauth_client_info', '')
            if not server_id or not oauth_client_info:
                continue

            resolved = resolve_oauth_client_info(connection)
            resolved = await recover_oauth_client_metadata(connection, resolved)
            resolved = apply_connection_oauth_options(connection, resolved)
            entry = replacement.add_client(f'mcp:{server_id}', OAuthClientInformationFull(**resolved))
            entry['config_signature'] = get_connection_oauth_signature(connection)

        # Replace the registry only after every required config read and registration succeeded.
        self.oauth, self.clients = replacement.oauth, replacement.clients
        return len(self.clients)

    async def _preflight_authorization_url(self, client, client_info: OAuthClientInformationFull) -> bool:
        # TODO: Replace this logic with a more robust OAuth client registration validation
        # Only perform preflight checks for Starlette OAuth clients
        if not hasattr(client, 'create_authorization_url'):
            return True

        redirect_uri = None
        if client_info.redirect_uris:
            redirect_uri = str(client_info.redirect_uris[0])

        try:
            kwargs = build_oauth_request_params(client_info)
            auth_data = await client.create_authorization_url(redirect_uri=redirect_uri, **kwargs)
            authorization_url = auth_data.get('url')

            if not authorization_url:
                return True
        except Exception as e:
            log.debug('Skipping OAuth preflight for client %s: %s', client_info.client_id, e)
            return True

        try:
            async with aiohttp.ClientSession(trust_env=True) as session:
                async with session.get(
                    authorization_url,
                    allow_redirects=AIOHTTP_CLIENT_ALLOW_REDIRECTS,
                    ssl=AIOHTTP_CLIENT_SESSION_SSL,
                ) as resp:
                    if resp.status < 400:
                        return True

                    # Bot challenge pages echo the request URL, so their keywords say nothing about the client
                    if resp.headers.get('cf-mitigated'):
                        log.debug('Skipping OAuth preflight for client %s: bot challenge', client_info.client_id)
                        return True

                    response_text = await resp.text()

                    error = None
                    error_description = ''

                    content_type = resp.headers.get('content-type', '')
                    if 'application/json' in content_type:
                        try:
                            payload = JSONCodec.loads(response_text)
                            error = payload.get('error')
                            error_description = payload.get('error_description', '')
                        except Exception:
                            pass
                    else:
                        error_description = response_text

                    error_message = f'{error or ""} {error_description or ""}'.lower()

                    if any(
                        keyword in error_message
                        for keyword in (
                            'invalid_client',
                            'invalid client',
                            'client id',
                            'redirect_uri',
                            'redirect uri',
                        )
                    ):
                        log.warning(
                            f'OAuth client preflight detected invalid registration for {client_info.client_id}: {error} {error_description}'
                        )

                        return False
        except Exception as e:
            log.debug('Skipping OAuth preflight network check for client %s: %s', client_info.client_id, e)

        return True

    def get_cached_client_info(self, client_id: str) -> OAuthClientInformationFull | None:
        entry = self.clients.get(client_id)
        return entry['client_info'] if entry else None

    async def get_client(self, client_id):
        return await self.ensure_client_from_config(client_id)

    async def get_client_info(self, client_id):
        await self.ensure_client_from_config(client_id)

        return self.get_cached_client_info(client_id)

    async def get_server_metadata_url(self, client_id):
        client = await self.get_client(client_id)
        if not client:
            return None

        return client._server_metadata_url if hasattr(client, '_server_metadata_url') else None

    async def get_oauth_token(self, user_id: str, client_id: str, force_refresh: bool = False):
        """
        Get a valid OAuth token for the user, automatically refreshing if needed.

        Args:
            user_id: The user ID
            client_id: The OAuth client ID (provider)
            force_refresh: Force token refresh even if current token appears valid

        Returns:
            dict: OAuth token data with access_token, or None if no valid token available
        """
        try:
            if not await get_verified_user_by_id(user_id):
                return None

            # Get the OAuth session
            session = await OAuthSessions.get_session_by_provider_and_user_id(client_id, user_id)
            if not session:
                log.debug('No OAuth session found for user %s, client_id %s', user_id, client_id)
                return None

            if (
                force_refresh
                or session.expires_at is None
                or datetime.now() + timedelta(minutes=5) >= datetime.fromtimestamp(session.expires_at)
            ):
                log.debug('Token refresh needed for user %s, client_id %s', user_id, session.provider)
                refreshed_token = await self._refresh_token(session)
                if refreshed_token:
                    return refreshed_token
                else:
                    log.warning(
                        f'Token refresh failed for user {user_id}, client_id {session.provider}, deleting session {session.id}'
                    )
                    await OAuthSessions.delete_session_by_id(session.id)
                    return None
            return session.token

        except Exception as e:
            log.error(f'Error getting OAuth token for user {user_id}: {e}')
            return None

    async def _perform_token_refresh(self, session) -> dict:
        """
        Perform the actual OAuth token refresh.

        Args:
            session: The OAuth session object

        Returns:
            dict: New token data, or None if refresh failed
        """
        auth_config = await get_oauth_runtime_config()
        client_id = session.provider
        token_data = session.token

        if not token_data.get('refresh_token'):
            log.warning(f'No refresh token available for session {session.id}')
            return None

        try:
            client = await self.get_client(client_id)
            client_info = self.get_cached_client_info(client_id)
            if not client:
                log.error(f'No OAuth client found for provider {client_id}')
                return None

            metadata = await client.load_server_metadata()
            token_endpoint = metadata.get('token_endpoint') or client.access_token_url
            if not token_endpoint:
                log.error(f'No token endpoint found for client_id {client_id}')
                return None

            # Prepare refresh request
            refresh_data = {
                'grant_type': 'refresh_token',
                'refresh_token': token_data['refresh_token'],
                'client_id': client.client_id,
            }
            if should_send_oauth_resource(client_info):
                refresh_data['resource'] = client_info.resource

            refresh_headers = {
                'Content-Type': 'application/x-www-form-urlencoded',
                'Accept': 'application/json',
            }
            if hasattr(client, 'client_secret') and client.client_secret:
                if client.client_kwargs.get('token_endpoint_auth_method') == 'client_secret_basic':
                    refresh_headers['Authorization'] = aiohttp.encode_basic_auth(
                        client.client_id, client.client_secret, encoding='latin1'
                    )
                    # Some providers reject a body client_id next to Basic as a second credential (#19415)
                    del refresh_data['client_id']
                else:
                    refresh_data['client_secret'] = client.client_secret

            # Add scope if available in client kwargs (some providers require it on refresh)
            if (
                hasattr(client, 'client_kwargs')
                and client.client_kwargs.get('scope')
                and auth_config.OAUTH_REFRESH_TOKEN_INCLUDE_SCOPE
            ):
                refresh_data['scope'] = client.client_kwargs['scope']

            # Make refresh request
            async with aiohttp.ClientSession(trust_env=True, max_field_size=OAUTH_MAX_FIELD_SIZE) as session_http:
                async with session_http.post(
                    token_endpoint,
                    data=refresh_data,
                    headers=refresh_headers,
                    ssl=AIOHTTP_CLIENT_SESSION_SSL,
                ) as r:
                    if r.status == 200:
                        new_token_data = await r.json()
                        if not new_token_data.get('access_token'):
                            error_desc = (
                                new_token_data.get('error_description')
                                or new_token_data.get('error')
                                or 'Unknown error'
                            )
                            log.error('Token refresh failed for client_id %s: %s', client_id, error_desc)
                            return None

                        # Merge with existing token data (preserve refresh_token if not provided)
                        if 'refresh_token' not in new_token_data:
                            new_token_data['refresh_token'] = token_data['refresh_token']

                        _normalize_token_expiry(new_token_data)

                        log.debug('Token refresh successful for client_id %s', client_id)
                        return new_token_data
                    else:
                        error_text = await r.text()
                        log.error(f'Token refresh failed for client_id {client_id}: {r.status} - {error_text}')
                        if r.status == 429 or r.status >= 500:
                            r.raise_for_status()
                        return None

        except (aiohttp.ClientError, asyncio.TimeoutError):
            raise
        except Exception as e:
            log.error(f'Exception during token refresh for client_id {client_id}: {e}')
            return None

    async def handle_authorize(self, request, client_id: str, user_id: str) -> RedirectResponse:
        client = await self.get_client(client_id)
        client_info = self.get_cached_client_info(client_id)
        if client is None or client_info is None:
            raise HTTPException(404)

        redirect_uri = client_info.redirect_uris[0] if client_info.redirect_uris else None
        redirect_uri_str = str(redirect_uri) if redirect_uri else None
        # Pass explicit scope/resource parameters for providers that require them.
        kwargs = build_oauth_request_params(client_info)
        try:
            auth_data = await client.create_authorization_url(redirect_uri_str, **kwargs)
            if not auth_data.get('state'):
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail='OAuth authorization state was not generated',
                )
            # Keep the URL out of the session cookie; long scope lists push it past the browser size limit
            authorization_url = auth_data.pop('url')
            # Without a stored nonce authlib skips verifying the id_token, which MCP never uses (#34504)
            auth_data.pop('nonce', None)
            auth_data['user_id'] = user_id
            await client.save_authorize_data(request, redirect_uri=redirect_uri_str, **auth_data)
            return RedirectResponse(authorization_url, status_code=302)
        except RuntimeError as e:
            # authlib raises RuntimeError('Missing "authorize_url" value') when the
            # authorization endpoint could not be resolved from server metadata.
            # Surface a clear 400 instead of an uncaught 500 for clients that were
            # registered before discovery was validated. (#26647)
            log.error(f'OAuth authorize failed for client {client_id}: {e}')
            raise HTTPException(
                status_code=400,
                detail=(
                    'OAuth authorization endpoint could not be resolved for this '
                    'client. Re-register the MCP server; its OAuth discovery '
                    'documents may be missing or unreachable.'
                ),
            )

    async def handle_callback(self, request, client_id: str, response):
        client = await self.get_client(client_id)
        client_info = self.get_cached_client_info(client_id)
        if client is None or client_info is None:
            raise HTTPException(404)

        error_message = None
        state = request.query_params.get('state')
        user_id = None
        try:
            state_data = await client.framework.get_state_data(request.session, state) if state else None
            user_id = state_data.get('user_id') if state_data else None
            if not user_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail='OAuth callback state is invalid or expired',
                )

            if not await get_verified_user_by_id(user_id):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail='OAuth callback user is not authorized',
                )

            request_user = await get_optional_verified_user_from_request(request)
            if request_user and request_user.id != user_id:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail='OAuth callback user does not match authenticated session',
                )

            # A client with no discovery URL got its metadata from the server origin, so there is no issuer to check
            if client_info.issuer:
                server_metadata = OAuthMetadata.model_validate(await client.load_server_metadata())
                validate_authorization_response_iss(request.query_params.get('iss'), server_metadata)

            # Note: Do NOT pass client_id/client_secret explicitly here.
            # The Authlib client already has these configured during add_client().
            # Passing them again causes Authlib to concatenate them (e.g., "ID1,ID1"),
            # which results in 401 errors from the token endpoint. (Fix for #19823)
            token_kwargs = {}
            if should_send_oauth_resource(client_info):
                token_kwargs['resource'] = client_info.resource
            token = await client.authorize_access_token(request, **token_kwargs)

            # Validate that we received a proper token response
            # If token exchange failed (e.g., 401), we may get an error response instead
            if token and not token.get('access_token'):
                error_desc = token.get('error_description', token.get('error', 'Unknown error'))
                error_message = f'Token exchange failed: {error_desc}'
                log.error('Invalid token response for client_id %s: %s', client_id, error_desc)
                token = None

            if token:
                try:
                    _normalize_token_expiry(token)

                    # Clean up any existing sessions for this user/client_id first
                    sessions = await OAuthSessions.get_sessions_by_user_id(user_id)
                    for session in sessions:
                        if session.provider == client_id:
                            log.warning(
                                'Reconnect for user %s, client_id %s, deleting session %s',
                                user_id,
                                client_id,
                                session.id,
                            )
                            await OAuthSessions.delete_session_by_id(session.id)

                    session = await OAuthSessions.create_session(
                        user_id=user_id,
                        provider=client_id,
                        token=token,
                    )
                    log.info('Stored OAuth session server-side for user %s, client_id %s', user_id, client_id)
                except Exception as e:
                    error_message = 'Failed to store OAuth session server-side'
                    log.error(f'Failed to store OAuth session server-side: {e}')
            else:
                if not error_message:
                    error_message = 'Failed to obtain OAuth token'
                log.warning(error_message)
        except Exception as e:
            error_message = _build_oauth_callback_error_message(e)
            log.warning(
                'OAuth callback error for user_id=%s client_id=%s: %s',
                user_id,
                client_id,
                error_message,
                exc_info=True,
            )
        finally:
            if state and client is not None:
                await client.framework.clear_state_data(request.session, state)

        webui_url = await Config.get('webui.url')
        redirect_url = (str(webui_url or request.base_url)).rstrip('/')

        if error_message:
            log.debug(error_message)
            redirect_url = f'{redirect_url}/?error={urllib.parse.quote_plus(error_message)}'
            return RedirectResponse(url=redirect_url, headers=response.headers)

        response = RedirectResponse(url=redirect_url, headers=response.headers)
        return response


class OAuthManager(OAuthSessionRefresher):
    def __init__(self, app):
        self.oauth = OAuth()
        self.oauth.oauth2_client_cls = OAuthLoginClient
        self.app = app

        self._clients = {}

    async def initialize(self):
        await load_oauth_providers()

        for name, provider_config in list(OAUTH_PROVIDERS.items()):
            if provider_config.get('protocol') == 'saml':
                continue
            if 'register' not in provider_config:
                log.error(f'OAuth provider {name} missing register function')
                continue

            try:
                client = provider_config['register'](self.oauth)
            except (ValueError, TypeError) as e:
                log.error('Error registering OAuth provider %s: %s', name, e)
                OAUTH_PROVIDERS.pop(name)
                continue
            self._clients[name] = client

    async def reload(self):
        """Reload OIDC/OAuth2 provider definitions and registered clients from persisted config."""
        replacement = OAuthManager(self.app)
        await replacement.initialize()
        self.oauth, self._clients = replacement.oauth, replacement._clients

    def get_client(self, provider_name):
        if provider_name not in self._clients:
            self._clients[provider_name] = self.oauth.create_client(provider_name)
        return self._clients[provider_name]

    def get_server_metadata_url(self, provider_name):
        if provider_name in self._clients:
            client = self._clients[provider_name]
            return client._server_metadata_url if hasattr(client, '_server_metadata_url') else None
        return None

    async def get_oauth_token(self, user_id: str, session_id: str, force_refresh: bool = False):
        """
        Get a valid OAuth token for the user, automatically refreshing if needed.

        Args:
            user_id: The user ID
            provider: Optional provider name. If None, gets the most recent session.
            force_refresh: Force token refresh even if current token appears valid

        Returns:
            dict: OAuth token data with access_token, or None if no valid token available
        """
        try:
            if not await get_verified_user_by_id(user_id):
                return None

            # Get the OAuth session
            session = await OAuthSessions.get_session_by_id_and_user_id(session_id, user_id)
            if not session:
                log.warning(f'No OAuth session found for user {user_id}, session {session_id}')
                return None

            # Guard: MCP-provider sessions must be refreshed by
            # oauth_client_manager, not the SSO OAuthManager.  If one
            # reaches here (e.g. via a stale cookie), bail out early
            # instead of attempting a refresh that will fail and delete
            # the session (#24618).
            if (session.provider or '').startswith('mcp:'):
                log.debug(
                    'Skipping MCP session %s (provider=%s) in SSO OAuthManager — handled by oauth_client_manager',
                    session.id,
                    session.provider,
                )
                return None

            # SSO integrations may consume the ID token as well as the access token.
            expires_at = session.expires_at
            id_token = session.token.get('id_token')
            if id_token and expires_at is not None:
                try:
                    exp = jwt.decode(id_token, options={'verify_signature': False}).get('exp')
                    if exp is not None:
                        expires_at = min(expires_at, int(exp))
                except Exception as e:
                    log.debug('Could not read exp from id_token: %s', e)

            if (
                force_refresh
                or expires_at is None
                or datetime.now() + timedelta(minutes=5) >= datetime.fromtimestamp(expires_at)
            ):
                log.debug('Token refresh needed for user %s, provider %s', user_id, session.provider)
                refreshed_token = await self._refresh_token(session)
                if refreshed_token:
                    return refreshed_token
                else:
                    log.warning(
                        f'Token refresh failed for user {user_id}, provider {session.provider}, deleting session {session.id}'
                    )
                    await OAuthSessions.delete_session_by_id(session.id)

                    return None
            return session.token

        except Exception as e:
            log.error(f'Error getting OAuth token for user {user_id}: {e}')
            return None

    async def _perform_token_refresh(self, session) -> dict:
        """
        Perform the actual OAuth token refresh.

        Args:
            session: The OAuth session object

        Returns:
            dict: New token data, or None if refresh failed
        """
        provider = session.provider
        token_data = session.token
        auth_config = await get_oauth_runtime_config()

        if not token_data.get('refresh_token'):
            log.warning(f'No refresh token available for session {session.id}')
            return None

        try:
            client = self.get_client(provider)
            if not client:
                log.error(f'No OAuth client found for provider {provider}')
                return None

            server_metadata_url = self.get_server_metadata_url(provider)
            token_endpoint = None
            async with aiohttp.ClientSession(trust_env=True) as session_http:
                async with session_http.get(server_metadata_url) as r:
                    if r.status == 200:
                        openid_data = await r.json()
                        token_endpoint = openid_data.get('token_endpoint')
                    else:
                        log.error(f'Failed to fetch OpenID configuration for provider {provider}')
                        if r.status == 429 or r.status >= 500:
                            r.raise_for_status()
            if not token_endpoint:
                log.error(f'No token endpoint found for provider {provider}')
                return None

            # Prepare refresh request
            refresh_data = {
                'grant_type': 'refresh_token',
                'refresh_token': token_data['refresh_token'],
                'client_id': client.client_id,
            }
            refresh_headers = {
                'Content-Type': 'application/x-www-form-urlencoded',
                'Accept': 'application/json',
            }
            # Add client_secret if available (some providers require it)
            if hasattr(client, 'client_secret') and client.client_secret:
                if client.client_kwargs.get('token_endpoint_auth_method') == 'client_secret_basic':
                    refresh_headers['Authorization'] = aiohttp.encode_basic_auth(
                        client.client_id, client.client_secret, encoding='latin1'
                    )
                    if not OAUTH_ACCESS_TOKEN_REQUEST_INCLUDE_CLIENT_ID:
                        del refresh_data['client_id']
                else:
                    refresh_data['client_secret'] = client.client_secret

            # Add scope if available in client kwargs (some providers require it on refresh)
            if (
                hasattr(client, 'client_kwargs')
                and client.client_kwargs.get('scope')
                and auth_config.OAUTH_REFRESH_TOKEN_INCLUDE_SCOPE
            ):
                refresh_data['scope'] = client.client_kwargs['scope']

            # Make refresh request
            async with aiohttp.ClientSession(trust_env=True) as session_http:
                async with session_http.post(
                    token_endpoint,
                    data=refresh_data,
                    headers=refresh_headers,
                    ssl=AIOHTTP_CLIENT_SESSION_SSL,
                ) as r:
                    if r.status == 200:
                        new_token_data = await r.json()
                        if not new_token_data.get('access_token'):
                            error_desc = (
                                new_token_data.get('error_description')
                                or new_token_data.get('error')
                                or 'Unknown error'
                            )
                            log.error('Token refresh failed for provider %s: %s', provider, error_desc)
                            return None

                        # Merge with existing token data (preserve refresh_token if not provided)
                        if 'refresh_token' not in new_token_data:
                            new_token_data['refresh_token'] = token_data['refresh_token']

                        _normalize_token_expiry(new_token_data)

                        log.debug('Token refresh successful for provider %s', provider)
                        return new_token_data
                    else:
                        error_text = await r.text()
                        log.error(f'Token refresh failed for provider {provider}: {r.status} - {error_text}')
                        if r.status == 429 or r.status >= 500:
                            r.raise_for_status()
                        return None

        except (aiohttp.ClientError, asyncio.TimeoutError):
            raise
        except Exception as e:
            log.error(f'Exception during token refresh for provider {provider}: {e}')
            return None

    async def get_user_role(self, user, user_data, *, token_claims: dict | None = None):
        auth_config = await get_oauth_runtime_config()
        user_count = await Users.get_num_users(include_archived=True)
        if user and user_count == 1:
            # If the user is the only user, assign the role "admin" - actually repairs role for single user on login
            log.debug('Assigning the only user the admin role')
            return 'admin'
        if not user and user_count == 0:
            # First-user bootstrap: skip role management gating so the
            # instance can be initialized.  We intentionally return the
            # default role here (not 'admin') — admin promotion happens
            # race-safely *after* insert via get_num_users() == 1.
            log.debug('First user bootstrap: using default role (admin promotion deferred to post-insert)')
            return auth_config.DEFAULT_USER_ROLE

        if auth_config.ENABLE_OAUTH_ROLE_MANAGEMENT:
            log.debug('Running OAUTH Role management')
            oauth_claim = auth_config.OAUTH_ROLES_CLAIM
            oauth_allowed_roles = auth_config.OAUTH_ALLOWED_ROLES
            oauth_admin_roles = auth_config.OAUTH_ADMIN_ROLES
            oauth_roles = []
            # Keep existing users at their current role unless the provider sent roles.
            role = user.role if user else auth_config.DEFAULT_USER_ROLE

            if oauth_claim:
                claim_data = _get_claim(user_data, oauth_claim)
                if claim_data is None and token_claims is not None:
                    claim_data = _get_claim(token_claims, oauth_claim)

                if isinstance(claim_data, list):
                    oauth_roles = claim_data
                elif isinstance(claim_data, str):
                    # Split by the configured separator if present
                    if OAUTH_ROLES_SEPARATOR and OAUTH_ROLES_SEPARATOR in claim_data:
                        oauth_roles = claim_data.split(OAUTH_ROLES_SEPARATOR)
                    else:
                        oauth_roles = [claim_data]
                elif isinstance(claim_data, int):
                    oauth_roles = [str(claim_data)]

            if token_claims is not None and not oauth_roles and oauth_allowed_roles and '*' not in oauth_allowed_roles:
                log.warning('Token exchange denied: no readable roles claim in userinfo or the token')
                raise HTTPException(status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)

            log.debug('Oauth Roles claim: %s', oauth_claim)
            log.debug('User roles from oauth: %s', oauth_roles)
            log.debug('Accepted user roles: %s', oauth_allowed_roles)
            log.debug('Accepted admin roles: %s', oauth_admin_roles)

            # If roles are present in the token, they must match; otherwise deny access
            if oauth_roles:
                matched = False
                for allowed_role in oauth_allowed_roles:
                    if allowed_role == '*' or allowed_role in oauth_roles:
                        log.debug('Assigned user the user role')
                        role = 'user'
                        matched = True
                        break
                for admin_role in oauth_admin_roles:
                    if admin_role in oauth_roles:
                        log.debug('Assigned user the admin role')
                        role = 'admin'
                        matched = True
                        break
                if not matched:
                    log.warning(
                        f'OAuth role management enabled but user roles do not match any allowed/admin roles. '
                        f'User roles: {oauth_roles}, allowed: {oauth_allowed_roles}, admin: {oauth_admin_roles}'
                    )
                    raise HTTPException(
                        status.HTTP_403_FORBIDDEN,
                        detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
                    )
        else:
            if not user:
                # If role management is disabled, use the default role for new users
                role = auth_config.DEFAULT_USER_ROLE
            else:
                # If role management is disabled, use the existing role for existing users
                role = user.role

        return role

    async def update_user_role_from_oauth(
        self,
        request,
        user,
        user_data,
        provider,
        *,
        token_claims: dict | None = None,
        db=None,
    ):
        determined_role = await self.get_user_role(user, user_data, token_claims=token_claims)
        if user.role == determined_role:
            return user

        updated_user = await Users.update_user_role_by_id(user.id, determined_role, db=db)
        user = updated_user or user
        user.role = determined_role
        await publish_event(
            request,
            EVENTS.USER_ROLE_UPDATED,
            actor=user,
            subject_id=user.id,
            source='oauth',
            data={'role': determined_role, 'provider': provider},
        )

        return user

    async def update_user_groups(
        self, request, user, user_data, default_permissions, db=None, *, token_claims: dict | None = None
    ):
        auth_config = await get_oauth_runtime_config()
        log.debug('Running OAUTH Group management')
        oauth_claim = auth_config.OAUTH_GROUPS_CLAIM

        blocked_groups = _parse_blocked_groups(auth_config.OAUTH_BLOCKED_GROUPS)

        user_oauth_groups = []
        if oauth_claim:
            claim_data = _get_claim(user_data, oauth_claim)
            if claim_data is None and token_claims is not None:
                claim_data = _get_claim(token_claims, oauth_claim)

            if isinstance(claim_data, list):
                user_oauth_groups = claim_data
            elif isinstance(claim_data, str):
                # Split by the configured separator if present
                if OAUTH_GROUPS_SEPARATOR in claim_data:
                    user_oauth_groups = claim_data.split(OAUTH_GROUPS_SEPARATOR)
                else:
                    user_oauth_groups = [claim_data]
            else:
                user_oauth_groups = []

        user_current_groups: list[GroupModel] = await Groups.get_groups_by_member_id(user.id, db=db)
        if oauth_claim and claim_data is None and token_claims is not None and user_current_groups:
            log.warning('Token exchange denied: no readable groups claim in userinfo or the token')
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
        all_available_groups: list[GroupModel] = await Groups.get_all_groups(db=db)

        # Create groups if they don't exist and creation is enabled
        if auth_config.ENABLE_OAUTH_GROUP_CREATION:
            log.debug('Checking for missing groups to create...')
            all_group_names = {g.name for g in all_available_groups}
            groups_created = False
            # Determine creator ID: Prefer admin, fallback to current user if no admin exists
            admin_user = await Users.get_super_admin_user()
            creator_id = admin_user.id if admin_user else user.id
            log.debug('Using creator ID %s for potential group creation.', creator_id)

            for group_name in user_oauth_groups:
                if group_name not in all_group_names and not is_in_blocked_groups(group_name, blocked_groups):
                    log.info("Group '%s' not found via OAuth claim. Creating group...", group_name)
                    try:
                        new_group_form = GroupForm(
                            name=group_name,
                            description=f"Group '{group_name}' created automatically via OAuth.",
                            permissions=default_permissions,  # Use default permissions from function args
                            data={'config': {'share': auth_config.OAUTH_GROUP_DEFAULT_SHARE}},
                        )
                        # Use determined creator ID (admin or fallback to current user)
                        created_group = await Groups.insert_new_group(creator_id, new_group_form, db=db)
                        if created_group:
                            log.info(
                                "Successfully created group '%s' with ID %s using creator ID %s",
                                group_name,
                                created_group.id,
                                creator_id,
                            )
                            groups_created = True
                            # Add to local set to prevent duplicate creation attempts in this run
                            all_group_names.add(group_name)
                            await publish_event(
                                request,
                                EVENTS.GROUP_CREATED,
                                subject_id=created_group.id,
                                source='oauth',
                                data={'name': created_group.name},
                            )
                        else:
                            log.error(f"Failed to create group '{group_name}' via OAuth.")
                    except Exception as e:
                        log.error(f"Error creating group '{group_name}' via OAuth: {e}")

            # Refresh the list of all available groups if any were created
            if groups_created:
                all_available_groups = await Groups.get_all_groups(db=db)
                log.debug('Refreshed list of all available groups after creation.')

        log.debug('Oauth Groups claim: %s', oauth_claim)
        log.debug('User oauth groups: %s', user_oauth_groups)
        log.debug("User's current groups: %s", [g.name for g in user_current_groups])
        log.debug('All groups available in OpenWebUI: %s', [g.name for g in all_available_groups])

        # Remove groups that user is no longer a part of
        for group_model in user_current_groups:
            if (
                user_oauth_groups
                and group_model.name not in user_oauth_groups
                and not is_in_blocked_groups(group_model.name, blocked_groups)
            ):
                # Remove group from user
                log.debug('Removing user from group %s as it is no longer in their oauth groups', group_model.name)
                if await Groups.remove_users_from_group(group_model.id, [user.id], db=db):
                    await publish_event(
                        request,
                        EVENTS.GROUP_MEMBER_REMOVED,
                        actor=user,
                        subject_id=group_model.id,
                        source='oauth',
                        data={'user_ids': [user.id]},
                    )

                # In case a group is created, but perms are never assigned to the group by hitting "save"
                group_permissions = group_model.permissions
                if not group_permissions:
                    group_permissions = default_permissions

                await Groups.update_group_by_id(
                    id=group_model.id,
                    form_data=GroupUpdateForm(
                        name=group_model.name,
                        description=group_model.description,
                        permissions=group_permissions,
                    ),
                    overwrite=False,
                    db=db,
                )

        # Add user to new groups
        for group_model in all_available_groups:
            if (
                user_oauth_groups
                and group_model.name in user_oauth_groups
                and not any(gm.name == group_model.name for gm in user_current_groups)
                and not is_in_blocked_groups(group_model.name, blocked_groups)
            ):
                # Add user to group
                log.debug('Adding user to group %s as it was found in their oauth groups', group_model.name)

                if await Groups.add_users_to_group(group_model.id, [user.id], db=db):
                    await publish_event(
                        request,
                        EVENTS.GROUP_MEMBER_ADDED,
                        actor=user,
                        subject_id=group_model.id,
                        source='oauth',
                        data={'user_ids': [user.id]},
                    )

                # In case a group is created, but perms are never assigned to the group by hitting "save"
                group_permissions = group_model.permissions
                if not group_permissions:
                    group_permissions = default_permissions

                await Groups.update_group_by_id(
                    id=group_model.id,
                    form_data=GroupUpdateForm(
                        name=group_model.name,
                        description=group_model.description,
                        permissions=group_permissions,
                    ),
                    overwrite=False,
                    db=db,
                )

    def _get_picture_access_token(self, provider: str, picture_url: str, token: dict) -> str | None:
        """Return the access token if the provider itself serves the picture."""
        access_token = token.get('access_token')
        if not access_token or picture_url == OAUTH_PROVIDERS[provider].get('picture_url'):
            return access_token

        userinfo_endpoint = self.get_client(provider).server_metadata.get('userinfo_endpoint')
        _, base_url = get_parsed_and_base_url(userinfo_endpoint)
        return access_token if str(picture_url).startswith(f'{base_url}/') else None

    async def _process_picture_url(self, picture_url: str, access_token: str = None) -> str | None:
        """Process a picture URL and return a base64 encoded data URL.

        Args:
            picture_url: The URL of the picture to process
            access_token: Optional OAuth access token for authenticated requests

        Returns:
            A data URL containing the base64 encoded picture, "/user.png" if there is no picture,
            or None if fetching it fails
        """
        if not picture_url:
            return '/user.png'

        try:
            await asyncio.to_thread(validate_url, picture_url)

            headers = {'Accept-Encoding': 'identity'}
            if access_token:
                headers['Authorization'] = f'Bearer {access_token}'
            # get_ssrf_safe_session pins the connect-time IP (defeats DNS rebinding); allow_redirects=False keeps validate_url's vet authoritative.
            async with get_ssrf_safe_session() as session:
                async with session.get(
                    picture_url,
                    headers=headers,
                    ssl=AIOHTTP_CLIENT_SESSION_SSL,
                    allow_redirects=AIOHTTP_CLIENT_ALLOW_REDIRECTS,
                ) as resp:
                    if resp.ok:
                        assert_identity_encoding(resp.headers.getall('Content-Encoding', ()))
                        upstream_mime = (resp.headers.get('Content-Type', '') or '').split(';', 1)[0].strip().lower()
                        picture = await resp.read()
                        base64_encoded_picture = base64.b64encode(picture).decode('utf-8')
                        try:
                            return validate_image_url(f'data:{upstream_mime};base64,{base64_encoded_picture}')
                        except ValueError:
                            log.warning(
                                f'Rejected OAuth profile picture from {picture_url}: '
                                f'MIME {upstream_mime!r} is not allowed'
                            )
                            return None
                    else:
                        log.warning(f'Failed to fetch profile picture from {picture_url}')
                        return None
        except Exception as e:
            log.error(f"Error processing profile picture '{picture_url}': {e}")
            return None

    async def handle_login(self, request, provider, *, reauthenticate=False):
        auth_config = await get_oauth_runtime_config()
        if not auth_config.ENABLE_OAUTH:
            raise HTTPException(404)
        if provider not in OAUTH_PROVIDERS:
            raise HTTPException(404)
        # If the provider has a custom redirect URL, use that, otherwise automatically generate one
        client = self.get_client(provider)
        if client is None:
            raise HTTPException(404)
        redirect_uri = (client.server_metadata or {}).get('redirect_uri') or request.url_for(
            'oauth_login_callback', provider=provider
        )

        kwargs = {}
        if auth_config.OAUTH_AUDIENCE:
            kwargs['audience'] = auth_config.OAUTH_AUDIENCE
        if OAUTH_AUTHORIZE_PARAMS:
            kwargs.update(OAUTH_AUTHORIZE_PARAMS)

        if reauthenticate:
            import time

            start = request.session.pop('reauth_start', {})
            if provider not in start.get('providers', []) or not is_recent_auth(start.get('time'), CHALLENGE_SECONDS):
                raise HTTPException(403, 'Confirmation expired. Please try again.')
            state = 'reauth-' + uuid.uuid4().hex
            request.session['reauth_pending'] = {
                **start,
                'state': state,
                'provider': provider,
                'time': int(time.time()),
            }
            kwargs.update(state=state, max_age='0', prompt='login')

        return await client.authorize_redirect(request, redirect_uri, **kwargs)

    async def _get_oidc_token(self, request, provider) -> dict:
        client = self.get_client(provider)

        auth_params = {}

        if client:
            if hasattr(client, 'client_id') and OAUTH_ACCESS_TOKEN_REQUEST_INCLUDE_CLIENT_ID:
                auth_params['client_id'] = client.client_id

        try:
            token = await client.authorize_access_token(request, **auth_params)
        except BadSignatureError:
            # The IdP likely rotated its signing keys and the cached JWKS
            # is stale.  Evict the cached key set so the next attempt
            # fetches fresh keys from the jwks_uri.
            log.warning(
                'OIDC bad_signature for provider %s — evicting cached JWKS and retrying',
                provider,
            )
            if hasattr(client, 'server_metadata') and isinstance(client.server_metadata, dict):
                client.server_metadata.pop('jwks', None)
            try:
                token = await client.authorize_access_token(request, **auth_params)
            except Exception as retry_exc:
                detailed_error = _build_oauth_callback_error_message(retry_exc)
                log.warning(
                    'OAuth callback error during authorize_access_token retry for provider %s: %s',
                    provider,
                    detailed_error,
                    exc_info=True,
                )
                raise HTTPException(400, detail=ERROR_MESSAGES.OAUTH_LOGIN_FAILED)
        except Exception as e:
            detailed_error = _build_oauth_callback_error_message(e)
            log.warning(
                'OAuth callback error during authorize_access_token for provider %s: %s',
                provider,
                detailed_error,
                exc_info=True,
            )
            raise HTTPException(400, detail=ERROR_MESSAGES.OAUTH_LOGIN_FAILED)

        return token

    async def _get_oidc_user_data(self, request, provider, auth_config) -> tuple[dict, dict]:
        client = self.get_client(provider)
        token = await self._get_oidc_token(request, provider)
        # Try to get userinfo from the token first, some providers include it there
        user_data: UserInfo = token.get('userinfo')
        # Preserve extra claims from the ID token (e.g. roles, groups for
        # Microsoft Entra ID) before the userinfo endpoint possibly overwrites them.
        id_token_claims = dict(user_data) if user_data else {}
        if (
            (not user_data)
            or (auth_config.OAUTH_EMAIL_CLAIM not in user_data)
            or (auth_config.OAUTH_USERNAME_CLAIM not in user_data)
        ):
            user_data: UserInfo = await client.userinfo(token=token)
            # Merge back ID token claims that the userinfo endpoint doesn't
            # return.  Only backfill missing keys so userinfo always wins.
            if user_data and id_token_claims:
                for key, value in id_token_claims.items():
                    if key not in user_data:
                        user_data[key] = value
        if provider == 'feishu' and isinstance(user_data, dict) and 'data' in user_data:
            user_data = user_data['data']
        if not user_data:
            log.warning('OAuth callback failed for provider %s, user data is missing', provider)
            raise HTTPException(400, detail=ERROR_MESSAGES.OAUTH_LOGIN_FAILED)

        return token, user_data

    async def handle_callback(
        self, request, provider, response, db=None, *, user_data: dict | None = None, token: dict | None = None
    ):
        """Sign in from an OIDC callback, or from ``user_data`` a caller has already verified (SAML)."""
        auth_config = await get_oauth_runtime_config()
        if not auth_config.ENABLE_OAUTH:
            raise HTTPException(404)
        if provider not in OAUTH_PROVIDERS:
            raise HTTPException(404)

        state = request.query_params.get('state', '')
        if state.startswith('reauth-'):
            pending = request.session.pop('reauth_pending', {})
            if (
                pending.get('state') != state
                or pending.get('provider') != provider
                or not is_recent_auth(pending.get('time'), CHALLENGE_SECONDS)
            ):
                raise HTTPException(403, 'Confirmation expired. Please try again.')
            token = await self._get_oidc_token(request, provider)
            # Authlib verifies the ID token and nonce. Never substitute claims
            # from the userinfo endpoint, an email match or a silent redirect.
            identity = token.get('userinfo') or {}
            authenticated = identity.get('auth_time')
            sub = identity.get(auth_config.OAUTH_SUB_CLAIM or 'sub')
            if (
                not token.get('id_token')
                or not isinstance(identity, UserInfo)
                or not sub
                or not is_recent_auth(authenticated, CHALLENGE_SECONDS)
                or authenticated < pending['time']
            ):
                raise HTTPException(403, 'The provider did not confirm a fresh sign-in.')
            verified_user = await Users.get_user_by_oauth_sub(provider, str(sub), db=db)
            if not verified_user or verified_user.id != pending['user']:
                raise HTTPException(403, 'Sign in with the same account.')
            request.session['recent_auth'] = {'sid': pending['sid'], 'time': authenticated}
            return PlainTextResponse(
                'Identity confirmed. You can close this window.', headers={'Cache-Control': 'no-store'}
            )

        error_message = None
        try:
            if user_data is None:
                token, user_data = await self._get_oidc_user_data(request, provider, auth_config)

            # Extract the "sub" claim, using custom claim if configured
            if auth_config.OAUTH_SUB_CLAIM:
                sub = user_data.get(auth_config.OAUTH_SUB_CLAIM)
            else:
                # Fallback to the default sub claim if not configured
                sub = user_data.get(OAUTH_PROVIDERS[provider].get('sub_claim', 'sub'))
            if not sub:
                log.warning(f'OAuth callback failed, sub is missing: {user_data}')
                raise HTTPException(400, detail=ERROR_MESSAGES.OAUTH_LOGIN_FAILED)
            sub = str(sub)

            oauth_data = {}
            oauth_data[provider] = {
                'sub': sub,
            }

            # Email extraction
            email_claim = auth_config.OAUTH_EMAIL_CLAIM
            email = user_data.get(email_claim, '')
            # We currently mandate that email addresses are provided
            if not email:
                # If the provider is GitHub,and public email is not provided, we can use the access token to fetch the user's email
                if provider == 'github':
                    try:
                        access_token = token.get('access_token')
                        headers = {'Authorization': f'Bearer {access_token}'}
                        async with aiohttp.ClientSession(trust_env=True) as session:
                            async with session.get(
                                'https://api.github.com/user/emails',
                                headers=headers,
                                ssl=AIOHTTP_CLIENT_SESSION_SSL,
                            ) as resp:
                                if resp.ok:
                                    emails = await resp.json()
                                    # use the primary email as the user's email
                                    primary_email = next(
                                        (e['email'] for e in emails if e.get('primary')),
                                        None,
                                    )
                                    if primary_email:
                                        email = primary_email
                                    else:
                                        log.warning('No primary email found in GitHub response')
                                        raise HTTPException(400, detail=ERROR_MESSAGES.OAUTH_LOGIN_FAILED)
                                else:
                                    log.warning('Failed to fetch GitHub email')
                                    raise HTTPException(400, detail=ERROR_MESSAGES.OAUTH_LOGIN_FAILED)
                    except Exception as e:
                        log.warning(f'Error fetching GitHub email: {e}')
                        raise HTTPException(400, detail=ERROR_MESSAGES.OAUTH_LOGIN_FAILED)
                elif ENABLE_OAUTH_EMAIL_FALLBACK:
                    email = f'{provider}@{sub}.local'
                else:
                    log.warning(f'OAuth callback failed, email is missing: {user_data}')
                    raise HTTPException(400, detail=ERROR_MESSAGES.OAUTH_LOGIN_FAILED)

            email = email.lower()
            # If allowed domains are configured, check if the email domain is in the list
            if (
                '*' not in auth_config.OAUTH_ALLOWED_DOMAINS
                and email.split('@')[-1] not in auth_config.OAUTH_ALLOWED_DOMAINS
            ):
                log.warning(f'OAuth callback failed, e-mail domain is not in the list of allowed domains: {user_data}')
                raise HTTPException(400, detail=ERROR_MESSAGES.OAUTH_LOGIN_FAILED)

            # Check if the user exists
            user = await Users.get_user_by_oauth_sub(provider, sub, db=db)
            if not user:
                # If the user does not exist, check if merging is enabled
                if auth_config.OAUTH_MERGE_ACCOUNTS_BY_EMAIL:
                    # Check if the user exists by email
                    user = await Users.get_user_by_email(email, db=db)
                    if user and not user.archived_at:
                        # Update the user with the new oauth sub
                        user = await Users.update_user_oauth_by_id(user.id, provider, sub, db=db) or user

            if user and user.archived_at:
                raise HTTPException(status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)

            if user:
                provider_oauth = (user.oauth or {}).get(provider) if isinstance(user.oauth, dict) else None
                # Lazy repair for legacy rows that stored numeric provider ids as JSON numbers.
                if isinstance(provider_oauth, dict) and provider_oauth.get('sub') != sub:
                    user = await Users.update_user_oauth_by_id(user.id, provider, sub, db=db) or user

            if user:
                user = await self.update_user_role_from_oauth(
                    request=request,
                    user=user,
                    user_data=user_data,
                    provider=provider,
                    db=db,
                )

                updated_fields = []

                if auth_config.OAUTH_UPDATE_NAME_ON_LOGIN:
                    username_claim = auth_config.OAUTH_USERNAME_CLAIM
                    if username_claim:
                        new_name = user_data.get(username_claim)
                        if new_name and new_name != user.name:
                            updated_user = await Users.update_user_by_id(user.id, {'name': new_name}, db=db)
                            if updated_user:
                                user = updated_user
                                updated_fields.append('name')
                                log.debug('Updated name for user %s', user.email)

                if auth_config.OAUTH_UPDATE_EMAIL_ON_LOGIN:
                    email_claim = auth_config.OAUTH_EMAIL_CLAIM
                    if email_claim:
                        new_email = user_data.get(email_claim)
                        if new_email and new_email.lower() != user.email.lower():
                            existing_user = await Users.get_user_by_email(new_email, db=db)
                            if existing_user:
                                log.error(
                                    f'Cannot update email to {new_email} for user {user.id} because it is already taken.'
                                )
                            elif await Auths.update_email_by_id(user.id, new_email.lower(), db=db):
                                user = await Users.get_user_by_id(user.id, db=db) or user
                                updated_fields.append('email')
                                log.debug('Updated email for user %s', user.id)

                # Update profile picture if enabled and different from current
                if auth_config.OAUTH_UPDATE_PICTURE_ON_LOGIN:
                    picture_claim = auth_config.OAUTH_PICTURE_CLAIM
                    if picture_claim:
                        new_picture_url = user_data.get(
                            picture_claim,
                            OAUTH_PROVIDERS[provider].get('picture_url', ''),
                        )
                        processed_picture_url = await self._process_picture_url(
                            new_picture_url, self._get_picture_access_token(provider, new_picture_url, token)
                        )
                        if processed_picture_url and processed_picture_url != user.profile_image_url:
                            updated_user = await Users.update_user_profile_image_url_by_id(
                                user.id, processed_picture_url, db=db
                            )
                            if updated_user:
                                user = updated_user
                                updated_fields.append('profile_image_url')
                                log.debug('Updated profile picture for user %s', user.email)

                if updated_fields:
                    await publish_event(
                        request,
                        EVENTS.USER_UPDATED,
                        actor=user,
                        subject_id=user.id,
                        source='oauth',
                        data={'updated_fields': updated_fields, 'provider': provider},
                    )
            else:
                # If the user does not exist, check if signups are enabled
                if auth_config.ENABLE_OAUTH_SIGNUP:
                    # Check if an existing user with the same email already exists
                    existing_user = await Users.get_user_by_email(email, db=db)
                    if existing_user:
                        raise HTTPException(400, detail=ERROR_MESSAGES.EMAIL_TAKEN)

                    picture_claim = auth_config.OAUTH_PICTURE_CLAIM
                    if picture_claim:
                        picture_url = user_data.get(
                            picture_claim,
                            OAUTH_PROVIDERS[provider].get('picture_url', ''),
                        )
                        picture_url = (
                            await self._process_picture_url(
                                picture_url, self._get_picture_access_token(provider, picture_url, token)
                            )
                            or '/user.png'
                        )
                    else:
                        picture_url = '/user.png'
                    username_claim = auth_config.OAUTH_USERNAME_CLAIM

                    name = user_data.get(username_claim)
                    if not name:
                        log.warning('Username claim is missing, using email as name')
                        name = email

                    user = await Auths.insert_new_auth(
                        email=email,
                        password=await get_password_hash(str(uuid.uuid4())),  # Random password, not used
                        name=name,
                        profile_image_url=picture_url,
                        role=await self.get_user_role(None, user_data),
                        oauth=oauth_data,
                        db=db,
                    )

                    if not user:
                        raise HTTPException(500, detail=ERROR_MESSAGES.CREATE_USER_ERROR)

                    # Atomically check if this is the only user *after* the
                    # insert to avoid TOCTOU race on first-user registration.
                    # Matches signup_handler pattern.
                    if await Users.get_num_users(db=db, include_archived=True) == 1:
                        await Users.update_user_role_by_id(user.id, 'admin', db=db)
                        user = await Users.get_user_by_id(user.id, db=db)

                    default_group_id = await Config.get('ui.default_group_id')
                    await apply_default_group_assignment(default_group_id, user.id, db=db)
                    await publish_event(
                        request,
                        EVENTS.USER_CREATED,
                        actor=user,
                        subject_id=user.id,
                        source='oauth',
                        data={'role': user.role, 'provider': provider},
                    )

                else:
                    raise HTTPException(
                        status.HTTP_403_FORBIDDEN,
                        detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
                    )

            if auth_config.ENABLE_OAUTH_GROUP_MANAGEMENT:
                await self.update_user_groups(
                    request=request,
                    user=user,
                    user_data=user_data,
                    default_permissions=await Config.get('user.permissions'),
                    db=db,
                )

        except Exception as e:
            log.error(f'Error during OAuth process: {e}')
            error_message = (
                e.detail
                if isinstance(e, HTTPException) and e.detail
                else ERROR_MESSAGES.DEFAULT('Error during OAuth process')
            )

        webui_url = await Config.get('webui.url')
        redirect_base_url = (str(webui_url or request.base_url)).rstrip('/')
        redirect_url = f'{redirect_base_url}/auth'

        if error_message:
            redirect_url = f'{redirect_url}?error={urllib.parse.quote_plus(error_message)}'
            return RedirectResponse(url=redirect_url, headers=response.headers)

        response = RedirectResponse(url=redirect_url, headers=response.headers)

        # Match the OAuth cookie to the browser session timeout.
        expires_delta = parse_duration(auth_config.BROWSER_SESSION_MAX_AGE)
        cookie_max_age = int(expires_delta.total_seconds()) if expires_delta else None

        session = None

        if token:
            try:
                _normalize_token_expiry(token)

                # Enforce max concurrent sessions per user/provider to prevent
                # unbounded growth while allowing multi-device usage
                sessions = await OAuthSessions.get_sessions_by_user_id(user.id, db=db)
                provider_sessions = sorted(
                    [session for session in sessions if session.provider == provider],
                    key=lambda session: session.updated_at,
                    reverse=True,
                )
                # Keep the newest sessions up to the limit, prune the rest
                if len(provider_sessions) >= OAUTH_MAX_SESSIONS_PER_USER:
                    for old_session in provider_sessions[OAUTH_MAX_SESSIONS_PER_USER - 1 :]:
                        log.warning(
                            'Session limit reached for user %s, provider %s, deleting session %s',
                            user.id,
                            provider,
                            old_session.id,
                        )
                        await OAuthSessions.delete_session_by_id(old_session.id, db=db)

                session = await OAuthSessions.create_session(
                    user_id=user.id,
                    provider=provider,
                    token=token,
                    db=db,
                )

            except Exception as e:
                log.error(f'Failed to store OAuth session server-side: {e}')

        from open_webui.routers.mfa import CHALLENGE_COOKIE
        from open_webui.utils.auth import create_signin_response
        from open_webui.utils.sessions import clear_browser_cookies

        # A silent OIDC sign-in must not reset a known authentication time.
        identity = (token or {}).get('userinfo')
        auth_time = (
            identity.get('auth_time') if (token or {}).get('id_token') and isinstance(identity, UserInfo) else None
        )
        result = await create_signin_response(
            request,
            user,
            db=db,
            auth_time=auth_time if type(auth_time) is int else 0,
            response=response,
            set_cookie=True,
            source='oauth',
            oauth_session_id=session.id if session else None,
            provider=provider,
        )
        response.headers['Cache-Control'] = 'no-store'
        if result.get('next_step'):
            clear_browser_cookies(response)
            if result['next_step'] == 'pending':
                response.headers['location'] = f'{redirect_url}?pending=1'
            else:
                response.set_cookie(
                    CHALLENGE_COOKIE,
                    result['challenge_token'],
                    max_age=300,
                    httponly=True,
                    path='/api/v1/auths/mfa',
                    secure=WEBUI_AUTH_COOKIE_SECURE or request.url.scheme == 'https',
                    samesite=WEBUI_AUTH_COOKIE_SAME_SITE,
                )
                response.headers['location'] = f'{redirect_url}?mfa=1'
        else:
            response.headers['location'] = f'{redirect_url}?oauth=1'
            if session:
                response.set_cookie(
                    'oauth_session_id',
                    session.id,
                    httponly=True,
                    samesite=WEBUI_AUTH_COOKIE_SAME_SITE,
                    secure=WEBUI_AUTH_COOKIE_SECURE or request.url.scheme == 'https',
                    **({'max_age': cookie_max_age} if cookie_max_age is not None else {}),
                )
            if ENABLE_OAUTH_ID_TOKEN_COOKIE and token.get('id_token'):
                response.set_cookie(
                    'oauth_id_token',
                    token['id_token'],
                    httponly=True,
                    samesite=WEBUI_AUTH_COOKIE_SAME_SITE,
                    secure=WEBUI_AUTH_COOKIE_SECURE or request.url.scheme == 'https',
                    **({'max_age': cookie_max_age} if cookie_max_age is not None else {}),
                )

        return response

    async def handle_backchannel_logout(self, request, db=None):
        """
        Handle an OIDC Back-Channel Logout request.
        Validates the logout_token, identifies the user, revokes their
        sessions in the database, and deletes their OAuth sessions.
        Returns a JSONResponse per the OIDC Back-Channel Logout 1.0 spec.
        """
        from fastapi.responses import JSONResponse

        # 1. Extract logout_token from form body
        try:
            form = await request.form()
            logout_token = form.get('logout_token')
        except Exception:
            logout_token = None

        if not logout_token:
            return JSONResponse(
                status_code=400,
                content={'error': 'invalid_request', 'error_description': 'Missing logout_token parameter'},
            )

        # 2. Peek at unverified issuer to match against configured providers
        try:
            unverified_claims = jwt.decode(logout_token, options={'verify_signature': False})
            token_issuer = unverified_claims.get('iss')
        except Exception as e:
            log.warning(f'Back-channel logout: cannot decode logout_token: {e}')
            return JSONResponse(
                status_code=400,
                content={'error': 'invalid_request', 'error_description': 'Malformed logout_token'},
            )

        if not token_issuer:
            return JSONResponse(
                status_code=400,
                content={'error': 'invalid_request', 'error_description': 'logout_token missing iss claim'},
            )

        # 3. Find the configured provider whose issuer matches the token
        matched_provider = None
        matched_client = None
        matched_jwks_uri = None

        for provider_name in OAUTH_PROVIDERS:
            client = self.get_client(provider_name)
            if not client:
                continue

            try:
                oidc_config = await client.load_server_metadata()
            except Exception as e:
                log.debug('Back-channel logout: error checking provider %s: %s', provider_name, e)
                continue

            if oidc_config.get('issuer') == token_issuer:
                matched_provider = provider_name
                matched_client = client
                matched_jwks_uri = oidc_config.get('jwks_uri')
                break

        if not matched_provider or not matched_client or not matched_client.client_id or not matched_jwks_uri:
            log.warning(f'Back-channel logout: no configured provider matches issuer {token_issuer}')
            return JSONResponse(
                status_code=400,
                content={
                    'error': 'invalid_request',
                    'error_description': 'No configured provider matches token issuer',
                },
            )

        # 4. Validate the logout_token signature and claims
        try:
            token_kid = jwt.get_unverified_header(logout_token).get('kid')
            if not token_kid:
                raise jwt.InvalidTokenError('logout_token missing kid header')

            try:
                jwk_set = jwt.PyJWKSet.from_dict(await matched_client.fetch_jwk_set())
            except jwt.PyJWTError as e:
                raise jwt.InvalidTokenError(str(e))

            signing_key = next(
                (key for key in jwk_set.keys if key.key_id == token_kid and key.public_key_use in ['sig', None]),
                None,
            )
            if not signing_key:
                raise jwt.InvalidTokenError('no signing key matches the token kid')

            claims = jwt.decode(
                logout_token,
                signing_key.key,
                algorithms=['RS256', 'RS384', 'RS512', 'ES256', 'ES384', 'ES512'],
                audience=matched_client.client_id,
                issuer=token_issuer,
                options={
                    'require': ['iss', 'aud', 'iat', 'events'],
                },
            )
        except jwt.InvalidTokenError as e:
            log.warning(f'Back-channel logout: invalid logout_token: {e}')
            return JSONResponse(
                status_code=400,
                content={'error': 'invalid_request', 'error_description': f'Invalid logout_token: {e}'},
            )
        except Exception as e:
            log.error(f'Back-channel logout: error validating logout_token: {e}')
            return JSONResponse(
                status_code=400,
                content={'error': 'invalid_request', 'error_description': 'Failed to validate logout_token'},
            )

        # 5. Validate events claim per spec
        events = claims.get('events', {})
        if 'http://schemas.openid.net/event/backchannel-logout' not in events:
            log.warning('Back-channel logout: missing required backchannel-logout event claim')
            return JSONResponse(
                status_code=400,
                content={'error': 'invalid_request', 'error_description': 'Missing backchannel-logout event claim'},
            )

        # 6. Per spec, back-channel logout tokens MUST NOT contain a nonce
        if 'nonce' in claims:
            log.warning('Back-channel logout: logout_token contains nonce (rejected per spec)')
            return JSONResponse(
                status_code=400,
                content={'error': 'invalid_request', 'error_description': 'logout_token must not contain nonce'},
            )

        # 7. Extract sub and/or sid — at least one must be present
        sub = claims.get('sub')
        sid = claims.get('sid')

        if not sub and not sid:
            log.warning('Back-channel logout: logout_token contains neither sub nor sid')
            return JSONResponse(
                status_code=400,
                content={'error': 'invalid_request', 'error_description': 'logout_token must contain sub or sid'},
            )

        # 8. Identify users to log out
        users_to_logout = []
        if sub:
            user = await Users.get_user_by_oauth_sub(matched_provider, str(sub), db=db)
            if user:
                users_to_logout.append(user)

        if not users_to_logout and sid:
            log.debug('Back-channel logout: no user found by sub, sid-based lookup not yet supported (sid=%s)', sid)

        if not users_to_logout:
            log.debug(
                'Back-channel logout: no matching user for provider=%s, sub=%s, sid=%s', matched_provider, sub, sid
            )
            return JSONResponse(status_code=200, content={})

        # 9. Account-wide revocation is persisted in the database, even without Redis.
        for user in users_to_logout:
            sessions = await OAuthSessions.get_sessions_by_user_id(user.id, db=db)
            for oauth_session in sessions:
                log.warning(
                    'Back-channel logout: user %s, provider %s, deleting session %s',
                    user.id,
                    oauth_session.provider,
                    oauth_session.id,
                )
                await OAuthSessions.delete_session_by_id(oauth_session.id, db=db)

            await revoke_user_tokens(request, user.id)

            log.info(
                'Back-channel logout: revoked sessions for user %s (email=%s, provider=%s, sessions_deleted=%s)',
                user.id,
                user.email,
                matched_provider,
                len(sessions),
            )

        log.info('Back-channel logout: completed for %s user(s)', len(users_to_logout))
        return JSONResponse(status_code=200, content={})
