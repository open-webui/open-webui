"""SAML 2.0 sign-in. Mounted at /oauth/saml only when SAML_IDP_METADATA_URL is set."""

import asyncio
import logging
import time
import urllib.parse

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from onelogin.saml2.auth import OneLogin_Saml2_Auth
from onelogin.saml2.constants import OneLogin_Saml2_Constants
from onelogin.saml2.idp_metadata_parser import OneLogin_Saml2_IdPMetadataParser
from onelogin.saml2.settings import OneLogin_Saml2_Settings
from open_webui.constants import ERROR_MESSAGES
from open_webui.env import REDIS_KEY_PREFIX
from open_webui.internal.db import get_async_session
from open_webui.models.config import Config
from open_webui.utils.oauth import get_oauth_runtime_config
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import RedirectResponse

log = logging.getLogger(__name__)

# Assertion ID -> NotOnOrAfter, used when Redis is not configured
used_assertions: dict[str, int] = {}


async def check_oauth_enabled():
    if not (await get_oauth_runtime_config()).ENABLE_OAUTH:
        raise HTTPException(404)


router = APIRouter(dependencies=[Depends(check_oauth_enabled)])


async def get_base_url(request: Request) -> str:
    return str(await Config.get('webui.url') or request.base_url).rstrip('/')


async def get_saml_settings(request: Request, idp: bool = True) -> dict:
    config = await Config.get_namespace('oauth.saml')
    base_url = await get_base_url(request)
    settings = {
        'strict': True,
        'sp': {
            'entityId': config.get('oauth.saml.sp_entity_id') or f'{base_url}/oauth/saml/metadata',
            'assertionConsumerService': {
                'url': f'{base_url}/oauth/saml/acs',
                'binding': OneLogin_Saml2_Constants.BINDING_HTTP_POST,
            },
            'x509cert': config.get('oauth.saml.sp_cert') or '',
            'privateKey': config.get('oauth.saml.sp_private_key') or '',
        },
        'security': {'wantAssertionsSigned': True},
    }
    if not idp:
        return settings

    # Fetched on each login so IdP certificate rotation needs no restart
    timeout = await Config.get('oauth.timeout')
    idp_settings = await asyncio.to_thread(
        OneLogin_Saml2_IdPMetadataParser.parse_remote,
        config.get('oauth.saml.idp_metadata_url'),
        timeout=int(timeout) if timeout else None,
    )
    return OneLogin_Saml2_IdPMetadataParser.merge_settings(settings, idp_settings)


def get_saml_auth(settings: dict, post_data: dict | None = None) -> OneLogin_Saml2_Auth:
    # Describe the request as the ACS URL the IdP was told to post to, so the response's
    # Destination check holds behind a reverse proxy.
    acs_url = urllib.parse.urlparse(settings['sp']['assertionConsumerService']['url'])
    request_data = {
        'https': 'on' if acs_url.scheme == 'https' else 'off',
        'http_host': acs_url.netloc,
        'script_name': acs_url.path,
        'get_data': {},
        'post_data': post_data or {},
    }
    return OneLogin_Saml2_Auth(request_data, settings)


async def mark_assertion_used(request: Request, assertion_id: str, not_on_or_after: int) -> bool:
    """Record an assertion ID until it expires; False if it was already used."""
    ttl = max(not_on_or_after - int(time.time()), 1)
    redis = request.app.state.redis
    if redis:
        return bool(await redis.set(f'{REDIS_KEY_PREFIX}:auth:saml:{assertion_id}', '1', ex=ttl, nx=True))

    now = int(time.time())
    for expired_id in [key for key, expiry in used_assertions.items() if expiry < now]:
        used_assertions.pop(expired_id)
    if assertion_id in used_assertions:
        return False
    used_assertions[assertion_id] = now + ttl
    return True


async def get_error_redirect(request: Request, error: str) -> RedirectResponse:
    log.warning('SAML login failed: %s', error)
    message = urllib.parse.quote_plus(ERROR_MESSAGES.OAUTH_LOGIN_FAILED)
    return RedirectResponse(f'{await get_base_url(request)}/auth?error={message}', 303)


@router.get('/login')
async def saml_login(request: Request):
    try:
        auth = get_saml_auth(await get_saml_settings(request))
    except Exception as e:
        return await get_error_redirect(request, str(e) or type(e).__name__)
    return RedirectResponse(auth.login())


@router.get('/metadata')
async def saml_metadata(request: Request):
    settings = OneLogin_Saml2_Settings(await get_saml_settings(request, idp=False), sp_validation_only=True)
    return Response(settings.get_sp_metadata(), media_type='application/xml')


@router.post('/acs')
async def saml_acs(request: Request, response: Response, db: AsyncSession = Depends(get_async_session)):
    try:
        auth = get_saml_auth(await get_saml_settings(request), dict(await request.form()))
        auth.process_response()
        error = auth.get_last_error_reason() or ', '.join(auth.get_errors())
    except Exception as e:
        return await get_error_redirect(request, str(e) or type(e).__name__)
    if not error and not auth.is_authenticated():
        error = 'Not authenticated'
    # The Web SSO profile requires NotOnOrAfter on bearer assertions; it bounds the replay check.
    if not error and not auth.get_last_assertion_not_on_or_after():
        error = 'Assertion has no NotOnOrAfter'
    if not error and not await mark_assertion_used(
        request, auth.get_last_assertion_id(), auth.get_last_assertion_not_on_or_after()
    ):
        error = 'Assertion already used'
    if error:
        return await get_error_redirect(request, error)

    # Attributes arrive as {name: [values]}; unwrap single values so the
    # OAUTH_*_CLAIM settings read them like OIDC claims.
    user_data = {name: values[0] if len(values) == 1 else values for name, values in auth.get_attributes().items()}
    user_data['sub'] = auth.get_nameid()
    if auth.get_nameid_format() == OneLogin_Saml2_Constants.NAMEID_EMAIL_ADDRESS:
        auth_config = await get_oauth_runtime_config()
        user_data.setdefault(auth_config.OAUTH_EMAIL_CLAIM, auth.get_nameid())

    redirect = await request.app.state.oauth_manager.handle_callback(
        request, 'saml', response, db=db, user_data=user_data, token={}
    )
    redirect.status_code = 303  # The IdP POSTed here; the browser must GET /auth
    return redirect
