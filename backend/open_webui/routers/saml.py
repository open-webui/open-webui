"""SAML 2.0 sign-in. Mounted at /oauth/saml only when SAML_IDP_METADATA_URL is set."""

import asyncio
import html
import logging
import re
import time
import urllib.parse

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from onelogin.saml2.auth import OneLogin_Saml2_Auth
from onelogin.saml2.constants import OneLogin_Saml2_Constants
from onelogin.saml2.idp_metadata_parser import OneLogin_Saml2_IdPMetadataParser
from onelogin.saml2.response import OneLogin_Saml2_Response
from onelogin.saml2.settings import OneLogin_Saml2_Settings
from onelogin.saml2.xml_utils import OneLogin_Saml2_XML
from open_webui.constants import ERROR_MESSAGES
from open_webui.env import REDIS_KEY_PREFIX
from open_webui.internal.db import get_async_session
from open_webui.models.config import Config
from open_webui.models.nonces import Nonces
from open_webui.utils.oauth import get_oauth_runtime_config
from open_webui.utils.secrets import resolve_secret
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import HTMLResponse, RedirectResponse

log = logging.getLogger(__name__)

# The enveloped-signature and canonicalization transforms, the only ones a SAML signature needs
ALLOWED_TRANSFORMS = {
    'http://www.w3.org/2000/09/xmldsig#enveloped-signature',
    'http://www.w3.org/2001/10/xml-exc-c14n#',
    'http://www.w3.org/2001/10/xml-exc-c14n#WithComments',
    'http://www.w3.org/TR/2001/REC-xml-c14n-20010315',
    'http://www.w3.org/TR/2001/REC-xml-c14n-20010315#WithComments',
    'http://www.w3.org/2006/12/xml-c14n11',
    'http://www.w3.org/2006/12/xml-c14n11#WithComments',
}


async def check_oauth_enabled():
    if not (await get_oauth_runtime_config()).ENABLE_OAUTH:
        raise HTTPException(404)


router = APIRouter(dependencies=[Depends(check_oauth_enabled)])


async def get_base_url(request: Request) -> str:
    return str(await Config.get('webui.url') or request.base_url).rstrip('/')


async def get_saml_settings(request: Request, idp: bool = True) -> dict:
    config = await Config.get_namespace('oauth.saml')
    if not (await Config.get('webui.url') or config.get('oauth.saml.sp_entity_id')):
        raise HTTPException(400, detail=ERROR_MESSAGES.REQUIRED_FIELD_EMPTY('WebUI URL or SAML_SP_ENTITY_ID'))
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
            'privateKey': await resolve_secret(config.get('oauth.saml.sp_private_key')) or '',
        },
        'security': {'wantAssertionsSigned': True, 'requestedAuthnContext': False},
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


class SAMLResponse(OneLogin_Saml2_Response):
    """Rejects XML processing instructions that xmlsec would run before it authenticates the response."""

    def _decrypt_assertion(self, xml):
        # Runs on construction, ahead of every other check. Key references can point anywhere in the document.
        if OneLogin_Saml2_XML.query(xml, '//xenc:CipherReference'):
            raise ValueError('Unsupported cipher reference')
        key_references = OneLogin_Saml2_XML.query(xml, '//ds:RetrievalMethod | //*[local-name()="KeyInfoReference"]')
        if len(key_references) > 10:
            raise ValueError('Too many key references')
        for key_reference in key_references:
            if not re.fullmatch(r'#[\w.-]+', key_reference.get('URI', '')) or len(key_reference):
                raise ValueError('Unsupported key reference')
        self.check_transforms(xml)
        return super()._decrypt_assertion(xml)

    def process_signed_elements(self):
        # Sees the decrypted assertion too: anyone can encrypt one with the public SP certificate
        for signature in self._query('//ds:Signature'):
            if len(OneLogin_Saml2_XML.query(signature, './/ds:Reference')) != 1:
                raise ValueError('Signature must have exactly one reference')
            if len(OneLogin_Saml2_XML.query(signature, './/ds:Transform')) > 2:
                raise ValueError('Signature has too many transforms')
            self.check_transforms(signature)
        return super().process_signed_elements()

    @staticmethod
    def check_transforms(xml):
        for transform in OneLogin_Saml2_XML.query(xml, './/ds:Transform'):
            if transform.get('Algorithm') not in ALLOWED_TRANSFORMS:
                raise ValueError('Unsupported transform')


class SAMLAuth(OneLogin_Saml2_Auth):
    response_class = SAMLResponse


def get_saml_auth(settings: dict, post_data: dict | None = None) -> SAMLAuth:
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
    return SAMLAuth(request_data, settings)


async def mark_assertion_used(request: Request, assertion_id: str, not_on_or_after: int) -> bool:
    """Record an assertion ID until it expires; False if it was already used."""
    key = f'auth:saml:{assertion_id}'
    redis = request.app.state.redis
    if redis:
        ttl = max(not_on_or_after - int(time.time()), 1)
        return bool(await redis.set(f'{REDIS_KEY_PREFIX}:{key}', '1', ex=ttl, nx=True))
    # Shared by every worker and kept across restarts, like Redis
    return await Nonces.claim(key, not_on_or_after)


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
    login_url = auth.login()
    request_ids = request.session.get('saml_request_ids', [])
    request.session['saml_request_ids'] = [*request_ids, auth.get_last_request_id()][-5:]
    return RedirectResponse(login_url)


@router.get('/metadata')
async def saml_metadata(request: Request):
    settings = OneLogin_Saml2_Settings(await get_saml_settings(request, idp=False), sp_validation_only=True)
    return Response(settings.get_sp_metadata(), media_type='application/xml')


@router.post('/acs')
async def saml_acs(request: Request, response: Response, db: AsyncSession = Depends(get_async_session)):
    try:
        post_data = dict(await request.form())
        auth = get_saml_auth(await get_saml_settings(request), post_data)
        await asyncio.to_thread(auth.process_response)
        error = auth.get_last_error_reason() or ', '.join(auth.get_errors())
    except Exception as e:
        return await get_error_redirect(request, str(e) or type(e).__name__)
    if not error and not auth.is_authenticated():
        error = 'Not authenticated'
    # The Web SSO profile requires NotOnOrAfter on bearer assertions; it bounds the replay check.
    if not error and not auth.get_last_assertion_not_on_or_after():
        error = 'Assertion has no NotOnOrAfter'
    request_id = auth.get_last_response_in_response_to()
    if not error and not request_id:
        return RedirectResponse(f'{await get_base_url(request)}/oauth/saml/login', 303)
    if not error and request_id not in request.session.get('saml_request_ids', []):
        if 'reposted' not in post_data:
            # The IdP's POST has no SameSite cookies, so post again from here, with a referrer to keep the Origin
            return HTMLResponse(
                '<meta name="referrer" content="same-origin"><body onload="document.forms[0].submit()">'
                '<form method="post"><input type="hidden" name="reposted">'
                f'<input type="hidden" name="SAMLResponse" value="{html.escape(post_data["SAMLResponse"])}"></form>'
            )
        error = 'Response does not match a request from this browser'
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
