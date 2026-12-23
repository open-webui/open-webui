from __future__ import annotations

import logging
import re
from typing import Any, Literal, Optional

import aiohttp
from fastapi import APIRouter, Depends, HTTPException, Request
from mcp.shared.auth import OAuthMetadata
from open_webui.config import BannerModel
from open_webui.env import (
    AIOHTTP_CLIENT_SESSION_SSL,
    AIOHTTP_CLIENT_TIMEOUT,
    AIOHTTP_CLIENT_TIMEOUT_MODEL_LIST,
    ENABLE_TOOL_SERVERS,
    OFFLINE_MODE,
    VERSION,
)
from open_webui.events import EVENTS, publish_event
from open_webui.models.config import Config
from open_webui.models.models import Models
from open_webui.models.oauth_sessions import OAuthSessions
from open_webui.utils.auth import get_admin_user, get_verified_user
from open_webui.utils.headers import bearer_auth_header, get_custom_headers
from open_webui.utils.machines import MANAGED_SCHEMES
from open_webui.utils.mcp.client import MCPClient
from open_webui.utils.oauth import (
    OAUTH_MAX_FIELD_SIZE,
    OAuthClientInformationFull,
    _get_oauth_server_metadata,
    apply_connection_oauth_options,
    decrypt_data,
    encrypt_data,
    get_discovery_urls,
    get_oauth_client_info_with_client_id_metadata_document,
    get_oauth_client_info_with_dynamic_client_registration,
    get_oauth_client_info_with_static_credentials,
    get_protected_resource_metadata,
    recover_oauth_client_metadata,
    resolve_oauth_client_info,
)
from open_webui.utils.tool_search import ToolSearchError, validate_decisions_config
from open_webui.utils.tools import (
    get_tool_server_data,
    get_tool_server_url,
    set_machines,
    set_tool_servers,
)
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

router = APIRouter()

log = logging.getLogger(__name__)

CONNECTIONS_CONFIG_KEYS = {
    'ENABLE_BASE_MODELS_CACHE': 'models.base_models_cache',
}
CODE_EXECUTION_CONFIG_KEYS = {
    'ENABLE_CODE_EXECUTION': 'code_execution.enable',
    'CODE_EXECUTION_ENGINE': 'code_execution.engine',
    'CODE_EXECUTION_JUPYTER_URL': 'code_execution.jupyter.url',
    'CODE_EXECUTION_JUPYTER_AUTH': 'code_execution.jupyter.auth',
    'CODE_EXECUTION_JUPYTER_AUTH_TOKEN': 'code_execution.jupyter.auth_token',
    'CODE_EXECUTION_JUPYTER_AUTH_PASSWORD': 'code_execution.jupyter.auth_password',
    'CODE_EXECUTION_JUPYTER_TIMEOUT': 'code_execution.jupyter.timeout',
    'ENABLE_CODE_INTERPRETER': 'code_interpreter.enable',
    'CODE_INTERPRETER_ENGINE': 'code_interpreter.engine',
    'CODE_INTERPRETER_PROMPT_TEMPLATE': 'code_interpreter.prompt_template',
    'CODE_INTERPRETER_JUPYTER_URL': 'code_interpreter.jupyter.url',
    'CODE_INTERPRETER_JUPYTER_AUTH': 'code_interpreter.jupyter.auth',
    'CODE_INTERPRETER_JUPYTER_AUTH_TOKEN': 'code_interpreter.jupyter.auth_token',
    'CODE_INTERPRETER_JUPYTER_AUTH_PASSWORD': 'code_interpreter.jupyter.auth_password',
    'CODE_INTERPRETER_JUPYTER_TIMEOUT': 'code_interpreter.jupyter.timeout',
}
MODELS_CONFIG_KEYS = {
    'DEFAULT_MODELS': 'ui.default_models',
    'DEFAULT_PINNED_MODELS': 'ui.default_pinned_models',
    'MODEL_ORDER_LIST': 'ui.model_order_list',
    'DEFAULT_MODEL_METADATA': 'models.default_metadata',
    'DEFAULT_MODEL_PARAMS': 'models.default_params',
}
SUBAGENTS_CONFIG_KEYS = {
    'ENABLE_SUBAGENTS': 'subagents.enable',
    'SUBAGENTS_MAX_CONCURRENT': 'subagents.max_concurrent',
    'SUBAGENTS_MAX_ASYNC': 'subagents.max_async',
    'SUBAGENTS_MAX_ITERATIONS': 'subagents.max_iterations',
    'SUBAGENTS_MAX_OUTPUT': 'subagents.max_output',
    'SUBAGENTS_SYSTEM_PROMPT': 'subagents.system_prompt',
    'SUBAGENTS_MODEL_IDS': 'subagents.model_ids',
}
ROUTER_MODELS_CONFIG_KEYS = {
    'ROUTER_MODELS': 'router.models',
}


async def get_config_values(key_map: dict[str, str]) -> dict:
    values = await Config.get_many(*key_map.values())
    return {field: values[storage_key] for field, storage_key in key_map.items() if storage_key in values}


def config_updates(data: dict, key_map: dict[str, str]) -> dict:
    return {key_map[field]: value for field, value in data.items() if field in key_map}


# Import Config
# Let what we prepare in quiet hold when the world grows loud,
# and let those who depend on it find steadiness through change.


class ImportConfigForm(BaseModel):
    config: dict


@router.post('/import', response_model=dict)
async def import_config(request: Request, form_data: ImportConfigForm, user=Depends(get_admin_user)):
    from open_webui.utils.mfa import update_mfa_config

    await update_mfa_config(request, form_data.config)
    affected_domains = ['config']
    if 'tool_server.connections' in form_data.config:
        await set_tool_servers(request)
        await request.app.state.oauth_client_manager.sync_from_config()
        affected_domains.append('tool_servers')
    if 'machines.connections' in form_data.config:
        await set_machines(request)
        affected_domains.append('machines')
    if any(k.startswith(('openai.', 'ollama.', 'models.', 'router.')) for k in form_data.config):
        from open_webui.utils.models import invalidate_models_cache

        await invalidate_models_cache(request, clear_base_models=True, reason='config_imported', notify_cluster=False)
        affected_domains.append('models')
    if any(k.startswith('oauth.') for k in form_data.config):
        await request.app.state.oauth_manager.reload()
        affected_domains.append('oauth')
    if any(k.startswith('rag.') for k in form_data.config):
        affected_domains.append('retrieval')
    if any(k.startswith('audio.') for k in form_data.config):
        affected_domains.append('audio')

    from open_webui.utils.cluster import notify_cluster_change

    await notify_cluster_change(
        request.app,
        affected_domains,
        reason='config_imported',
        options={'clear_base_models': 'models' in affected_domains},
    )
    await publish_event(
        request,
        EVENTS.CONFIG_IMPORTED,
        actor=user,
        subject_id='import',
        data={'keys': list(form_data.config.keys())},
    )
    return await Config.get_all()


# Export Config


@router.get('/export', response_model=dict)
async def export_config(user=Depends(get_admin_user)):
    return await Config.get_all()


@router.get('/namespace/{namespace}', response_model=dict)
async def get_config_namespace(namespace: str, user=Depends(get_admin_user)):
    return await Config.get_namespace(namespace)


class InterfaceVisibilityForm(BaseModel):
    visibility: dict[str, StrictBool]


@router.post('/interface/visibility', response_model=InterfaceVisibilityForm)
async def set_interface_visibility(request: Request, form_data: InterfaceVisibilityForm, user=Depends(get_admin_user)):
    await Config.upsert({'ui.visibility': form_data.visibility})
    await publish_event(
        request,
        EVENTS.CONFIG_UPDATED,
        actor=user,
        subject_id='interface',
        subject_type='config',
        data={'keys': ['ui.visibility']},
    )
    return form_data


# Connections Config


class ConnectionsConfigForm(BaseModel):
    ENABLE_BASE_MODELS_CACHE: bool


@router.get('/connections', response_model=ConnectionsConfigForm)
async def get_connections_config(request: Request, user=Depends(get_admin_user)):
    return await get_config_values(CONNECTIONS_CONFIG_KEYS)


@router.post('/connections', response_model=ConnectionsConfigForm)
async def set_connections_config(
    request: Request,
    form_data: ConnectionsConfigForm,
    user=Depends(get_admin_user),
):
    await Config.upsert(config_updates(form_data.model_dump(exclude_unset=True), CONNECTIONS_CONFIG_KEYS))
    from open_webui.utils.models import invalidate_models_cache

    await invalidate_models_cache(request, clear_base_models=True, reason='connections_config_updated')
    values = await get_config_values(CONNECTIONS_CONFIG_KEYS)
    await publish_event(
        request,
        EVENTS.CONFIG_CONNECTIONS_UPDATED,
        actor=user,
        subject_id='connections',
        subject_type='config',
        data=values,
    )
    return values


CATALOG_URL = 'https://catalog.openwebui.com'


async def get_catalog(path: str):
    if OFFLINE_MODE:
        raise HTTPException(status_code=404, detail='The catalog is unavailable in offline mode')
    try:
        timeout = aiohttp.ClientTimeout(total=AIOHTTP_CLIENT_TIMEOUT_MODEL_LIST)
        async with aiohttp.ClientSession(timeout=timeout, trust_env=True) as session:
            async with session.get(
                f'{CATALOG_URL}/{path}',
                headers={'User-Agent': f'open-webui/{VERSION}'},
                ssl=AIOHTTP_CLIENT_SESSION_SSL,
            ) as response:
                response.raise_for_status()
                return await response.json()
    except Exception as e:
        log.warning(f'Catalog fetch failed for {path}: {e}')
        raise HTTPException(status_code=502, detail=f'Could not load the catalog: {e}')


@router.get('/connections/catalog')
async def get_connections_catalog(user=Depends(get_admin_user)):
    """The providers an admin can add as a connection."""
    return await get_catalog('v1/providers')


@router.get('/connectors/catalog')
async def get_connectors_catalog(user=Depends(get_admin_user)):
    """The MCP servers an admin can add as a connector."""
    return await get_catalog('v1/connectors')


class ConnectorAuthForm(BaseModel):
    url: str


@router.post('/connectors/auth')
async def get_connector_auth(request: Request, form_data: ConnectorAuthForm, user=Depends(get_admin_user)):
    """How an MCP server wants to be signed in to, read from the server itself.

    OAuth when it points to an authorization server, in the MCP authorization spec's order: `oauth_2.1_cimd` if that
    server takes Client ID Metadata Documents and Open WebUI is served over HTTPS, `oauth_2.1` if it takes dynamic
    client registration, else `oauth_2.1_static`. Otherwise `bearer` if an anonymous request is refused, else `none`.
    """
    try:
        resource_metadata = await get_protected_resource_metadata(form_data.url)
        if resource_metadata.authorization_servers:
            oauth_metadata, _ = await _get_oauth_server_metadata(form_data.url, resource_metadata)
            webui_url = await Config.get('webui.url')
            if oauth_metadata.client_id_metadata_document_supported and str(webui_url or request.base_url).startswith(
                'https://'
            ):
                return {'auth_type': 'oauth_2.1_cimd'}
            return {'auth_type': 'oauth_2.1' if oauth_metadata.registration_endpoint else 'oauth_2.1_static'}

        timeout = aiohttp.ClientTimeout(total=AIOHTTP_CLIENT_TIMEOUT_MODEL_LIST)
        async with aiohttp.ClientSession(timeout=timeout, trust_env=True) as session:
            async with session.post(
                form_data.url,
                json={'jsonrpc': '2.0', 'method': 'initialize', 'params': {}, 'id': 1},
                headers={'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream'},
                ssl=AIOHTTP_CLIENT_SESSION_SSL,
            ) as response:
                return {'auth_type': 'bearer' if response.status in (401, 403) else 'none'}
    except Exception as e:
        log.warning(f'Connector auth detection failed for {form_data.url}: {e}')
        raise HTTPException(status_code=502, detail=f'Could not reach the server: {e}')


class OAuthClientRegistrationForm(BaseModel):
    url: str
    client_id: str
    client_name: str | None = None
    client_secret: str | None = None
    auth_type: str | None = None
    oauth_server_url: str | None = None
    oauth_scope: str | None = None


@router.post('/oauth/clients/register')
async def register_oauth_client(
    request: Request,
    form_data: OAuthClientRegistrationForm,
    type: str | None = None,
    user=Depends(get_admin_user),
):
    if not ENABLE_TOOL_SERVERS:
        raise HTTPException(status_code=403, detail='Tool servers are disabled')

    try:
        oauth_client_id = form_data.client_id
        if type:
            oauth_client_id = f'{type}:{form_data.client_id}'

        oauth_server_url = form_data.oauth_server_url if form_data.oauth_server_url else form_data.url

        if form_data.client_secret:
            # Static credentials: skip dynamic registration, build from provided credentials
            oauth_client_info = await get_oauth_client_info_with_static_credentials(
                request,
                oauth_client_id,
                oauth_server_url,
                oauth_client_id=form_data.client_id,
                oauth_client_secret=form_data.client_secret,
                oauth_scope=form_data.oauth_scope,
            )
        elif form_data.auth_type == 'oauth_2.1_cimd':
            oauth_client_info = await get_oauth_client_info_with_client_id_metadata_document(
                request, oauth_client_id, oauth_server_url, oauth_scope=form_data.oauth_scope
            )
        else:
            oauth_client_info = await get_oauth_client_info_with_dynamic_client_registration(
                request, oauth_client_id, oauth_server_url, oauth_scope=form_data.oauth_scope
            )
        return {
            'status': True,
            'oauth_client_info': encrypt_data(oauth_client_info.model_dump(mode='json')),
        }
    except Exception as e:
        log.debug('Failed to register OAuth client: %s', e)
        raise HTTPException(
            status_code=400,
            detail=f'Failed to register OAuth client: {e}',
        )


# ToolServers Config


class ToolServerConnection(BaseModel):
    url: str
    path: str
    type: str | None = 'openapi'  # openapi, mcp
    auth_type: str | None
    forward_cookies: bool = False
    headers: dict | str | None = None
    key: str | None
    config: dict | None
    info: dict | None = None

    model_config = ConfigDict(extra='allow')


class ToolServersConfigForm(BaseModel):
    TOOL_SERVER_CONNECTIONS: list[ToolServerConnection]


@router.get('/connectors', response_model=ToolServersConfigForm)
# The old path, kept so existing API clients still work.
@router.get('/tool_servers', response_model=ToolServersConfigForm, include_in_schema=False)
async def get_tool_servers_config(request: Request, user=Depends(get_admin_user)):
    return {'TOOL_SERVER_CONNECTIONS': await Config.get('tool_server.connections')}


@router.post('/connectors', response_model=ToolServersConfigForm)
@router.post('/tool_servers', response_model=ToolServersConfigForm, include_in_schema=False)
async def set_tool_servers_config(
    request: Request,
    form_data: ToolServersConfigForm,
    user=Depends(get_admin_user),
):
    existing_connections = await Config.get('tool_server.connections', []) or []
    for connection in existing_connections:
        server_type = connection.get('type', 'openapi')
        auth_type = connection.get('auth_type', 'none')

        if auth_type in ('oauth_2.1', 'oauth_2.1_static', 'oauth_2.1_cimd'):
            # Remove existing OAuth clients for tool servers
            server_id = (connection.get('info') or {}).get('id')
            client_key = f'{server_type}:{server_id}'

            try:
                request.app.state.oauth_client_manager.remove_client(client_key)
            except Exception:
                pass

    # Set new tool server connections
    connections = [connection.model_dump() for connection in form_data.TOOL_SERVER_CONNECTIONS]
    await Config.upsert({'tool_server.connections': connections})

    await set_tool_servers(request)

    for connection in connections if ENABLE_TOOL_SERVERS else []:
        server_type = connection.get('type', 'openapi')
        if server_type == 'mcp':
            server_id = (connection.get('info') or {}).get('id')
            auth_type = connection.get('auth_type', 'none')

            if auth_type in ('oauth_2.1', 'oauth_2.1_static', 'oauth_2.1_cimd') and server_id:
                try:
                    oauth_client_info = resolve_oauth_client_info(connection)
                    oauth_client_info = await recover_oauth_client_metadata(connection, oauth_client_info)
                    oauth_client_info = apply_connection_oauth_options(connection, oauth_client_info)
                    request.app.state.oauth_client_manager.add_client(
                        f'{server_type}:{server_id}',
                        OAuthClientInformationFull(**oauth_client_info),
                    )
                except Exception as e:
                    log.debug(
                        'Failed to add OAuth client for MCP tool server %s: %s',
                        server_id,
                        f'{type(e).__name__}: {e}' if str(e) else type(e).__name__,
                    )
                    continue

    from open_webui.utils.cluster import notify_cluster_change

    await notify_cluster_change(request.app, ['tool_servers'], reason='tool_servers_config_updated')
    await publish_event(
        request,
        EVENTS.CONFIG_TOOL_SERVERS_UPDATED,
        actor=user,
        subject_id='tool_server.connections',
        subject_type='config',
        data={'count': len(connections), 'types': [connection.get('type', 'openapi') for connection in connections]},
    )
    return {'TOOL_SERVER_CONNECTIONS': connections}


class MachineConnection(BaseModel):
    id: str | None = ''
    name: str | None = ''

    enabled: bool | None = True

    url: str
    path: str | None = '/openapi.json'

    key: str | None = ''
    auth_type: str | None = 'bearer'
    forward_cookies: bool = False

    config: dict | None = None

    server_type: str | None = None
    model_config = ConfigDict(extra='allow')


class MachinesConfigForm(BaseModel):
    # TERMINAL_SERVER_CONNECTIONS is the former name, still accepted.
    MACHINE_CONNECTIONS: list[MachineConnection] = Field(
        validation_alias=AliasChoices('MACHINE_CONNECTIONS', 'TERMINAL_SERVER_CONNECTIONS')
    )


@router.get('/machines')
async def get_machines_config(request: Request, user=Depends(get_admin_user)):
    return {'MACHINE_CONNECTIONS': await Config.get('machines.connections')}


@router.post('/machines')
async def set_machines_config(
    request: Request,
    form_data: MachinesConfigForm,
    user=Depends(get_admin_user),
):
    connections = [
        connection.model_dump(exclude={'policy', 'lifecycle'}) for connection in form_data.MACHINE_CONNECTIONS
    ]

    # Managed machines (SSH, this computer) are run by /api/v1/machines: the browser can rename
    # or disable them, but never change where they point or their key.
    stored = await Config.get('machines.connections', []) or []
    machines = {c['id']: c for c in stored if (c.get('ssh') or c.get('local')) and c.get('id')}
    for connection in connections:
        machine = machines.get(connection.get('id'))
        if machine:
            connection.pop('ssh', None)
            connection.pop('local', None)
            connection.update({k: machine[k] for k in ('url', 'key', 'ssh', 'local') if k in machine})
    # ssh:// and local:// entries that are not stored machines were removed elsewhere; never re-create them.
    connections = [
        c for c in connections if c.get('id') in machines or not str(c.get('url') or '').startswith(MANAGED_SCHEMES)
    ]
    # A page opened before a machine was added does not know about it, so keep machines the
    # form left out. Removing a machine goes through DELETE /api/v1/machines/{id}.
    submitted = {connection.get('id') for connection in connections}
    connections += [machine for machine_id, machine in machines.items() if machine_id not in submitted]

    await Config.upsert({'machines.connections': connections})

    await set_machines(request)

    from open_webui.utils.cluster import notify_cluster_change

    await notify_cluster_change(request.app, ['machines'], reason='machines_config_updated')
    await publish_event(
        request,
        EVENTS.CONFIG_MACHINES_UPDATED,
        actor=user,
        subject_id='machines.connections',
        subject_type='config',
        data={'count': len(connections)},
    )
    return {'MACHINE_CONNECTIONS': connections}


@router.post('/machines/verify')
async def verify_machine_connection(request: Request, form_data: MachineConnection, user=Depends(get_admin_user)):
    """
    Verify the connection to a terminal server by detecting its type.

    Tries GET {url}/api/v1/terminals/templates (orchestrator) then GET {url}/api/config
    (plain terminal).  Returns ``{status: true, type: "orchestrator"|"terminal"}``.
    """
    if not ENABLE_TOOL_SERVERS:
        raise HTTPException(status_code=403, detail='Tool servers are disabled')

    base_url = (form_data.url or '').rstrip('/')
    if not base_url:
        raise HTTPException(status_code=400, detail='Machine URL is required')

    headers = {}
    if form_data.auth_type in ('bearer', 'session') and form_data.key:
        headers.update(bearer_auth_header(form_data.key))

    timeout = aiohttp.ClientTimeout(total=AIOHTTP_CLIENT_TIMEOUT)
    if base_url.startswith(MANAGED_SCHEMES):
        from open_webui.utils.machines import get_machine_client

        client = get_machine_client(base_url, timeout=timeout)  # through the machine's socket
    else:
        client = aiohttp.ClientSession(trust_env=True, timeout=timeout)

    try:
        async with client as session:
            # Orchestrators expose a templates API; plain machines don't.
            try:
                async with session.get(
                    f'{base_url}/api/v1/terminals/templates', headers=headers, ssl=AIOHTTP_CLIENT_SESSION_SSL
                ) as resp:
                    if resp.ok:
                        return {'status': True, 'type': 'orchestrator'}
            except Exception:
                pass

            # Fall back to open-terminal config endpoint.
            try:
                async with session.get(
                    f'{base_url}/api/config', headers=headers, ssl=AIOHTTP_CLIENT_SESSION_SSL
                ) as resp:
                    if resp.ok:
                        return {'status': True, 'type': 'terminal'}
            except Exception:
                pass

    except Exception as e:
        log.debug('Failed to connect to the terminal server: %s', e)

    raise HTTPException(status_code=400, detail='Failed to connect to the machine')


@router.post('/connectors/verify')
@router.post('/tool_servers/verify', include_in_schema=False)
async def verify_tool_servers_config(request: Request, form_data: ToolServerConnection, user=Depends(get_admin_user)):
    """
    Verify the connection to the tool server.
    """
    if not ENABLE_TOOL_SERVERS:
        raise HTTPException(status_code=403, detail='Tool servers are disabled')

    try:
        if form_data.type == 'mcp':
            if form_data.auth_type in ('oauth_2.1', 'oauth_2.1_static', 'oauth_2.1_cimd'):
                oauth_server_url = (
                    form_data.info.get('oauth_server_url')
                    if form_data.info and form_data.info.get('oauth_server_url')
                    else form_data.url
                )
                discovery_urls = await get_discovery_urls(oauth_server_url)
                for discovery_url in discovery_urls:
                    log.debug('Trying to fetch OAuth 2.1 discovery document from %s', discovery_url)
                    async with aiohttp.ClientSession(
                        trust_env=True,
                        timeout=aiohttp.ClientTimeout(total=AIOHTTP_CLIENT_TIMEOUT),
                        max_field_size=OAUTH_MAX_FIELD_SIZE,
                    ) as session:
                        async with session.get(
                            discovery_url, ssl=AIOHTTP_CLIENT_SESSION_SSL
                        ) as oauth_server_metadata_response:
                            if oauth_server_metadata_response.status == 200:
                                try:
                                    oauth_server_metadata = OAuthMetadata.model_validate(
                                        await oauth_server_metadata_response.json()
                                    )
                                    return {
                                        'status': True,
                                        'oauth_server_metadata': oauth_server_metadata.model_dump(mode='json'),
                                    }
                                except Exception as e:
                                    log.info('Failed to parse OAuth 2.1 discovery document: %s', e)
                                    raise HTTPException(
                                        status_code=400,
                                        detail=f'Failed to parse OAuth 2.1 discovery document from {discovery_url}',
                                    )

                raise HTTPException(
                    status_code=400,
                    detail=f'Failed to fetch OAuth 2.1 discovery document from {discovery_urls}',
                )
            else:
                try:
                    client = MCPClient()
                    headers = None

                    token = None
                    if form_data.auth_type == 'bearer':
                        token = form_data.key
                    elif form_data.auth_type == 'session':
                        token = request.state.token.credentials
                    elif form_data.auth_type == 'system_oauth':
                        oauth_token = None
                        try:
                            if request.cookies.get('oauth_session_id', None):
                                oauth_token = await request.app.state.oauth_manager.get_oauth_token(
                                    user.id,
                                    request.cookies.get('oauth_session_id', None),
                                )

                                if oauth_token:
                                    token = oauth_token.get('access_token', '')
                        except Exception as e:
                            pass
                    if token:
                        headers = {'Authorization': f'Bearer {token}'}

                    if form_data.headers and isinstance(form_data.headers, dict):
                        if headers is None:
                            headers = {}
                        custom_headers = await get_custom_headers(form_data.headers, user)
                        headers.update(custom_headers)

                    await client.connect(form_data.url, headers=headers)
                    specs = await client.list_tool_specs()
                    return {
                        'status': True,
                        'specs': specs,
                    }
                except Exception as e:
                    log.debug('Failed to create MCP client: %s', e)
                    raise HTTPException(
                        status_code=400,
                        detail=f'Failed to create MCP client',
                    )
                finally:
                    if client:
                        await client.disconnect()
        else:  # openapi
            token = None
            headers = None
            if form_data.auth_type == 'bearer':
                token = form_data.key
            elif form_data.auth_type == 'session':
                token = request.state.token.credentials
            elif form_data.auth_type == 'system_oauth':
                try:
                    if request.cookies.get('oauth_session_id', None):
                        oauth_token = await request.app.state.oauth_manager.get_oauth_token(
                            user.id,
                            request.cookies.get('oauth_session_id', None),
                        )

                        if oauth_token:
                            token = oauth_token.get('access_token', '')

                except Exception as e:
                    pass

            if token:
                headers = {'Authorization': f'Bearer {token}'}

            if form_data.headers and isinstance(form_data.headers, dict):
                if headers is None:
                    headers = {}
                custom_headers = await get_custom_headers(form_data.headers, user)
                headers.update(custom_headers)

            url = get_tool_server_url(form_data.url, form_data.path)
            return await get_tool_server_data(url, headers=headers)
    except HTTPException as e:
        raise e
    except Exception as e:
        log.debug('Failed to connect to the tool server: %s', e)
        raise HTTPException(
            status_code=400,
            detail=f'Failed to connect to the tool server',
        )


# Code Interpreter Config
class CodeInterpreterConfigForm(BaseModel):
    ENABLE_CODE_EXECUTION: bool
    CODE_EXECUTION_ENGINE: str
    CODE_EXECUTION_JUPYTER_URL: str | None
    CODE_EXECUTION_JUPYTER_AUTH: str | None
    CODE_EXECUTION_JUPYTER_AUTH_TOKEN: str | None
    CODE_EXECUTION_JUPYTER_AUTH_PASSWORD: str | None
    CODE_EXECUTION_JUPYTER_TIMEOUT: int | None
    ENABLE_CODE_INTERPRETER: bool
    CODE_INTERPRETER_ENGINE: str
    CODE_INTERPRETER_PROMPT_TEMPLATE: str | None
    CODE_INTERPRETER_JUPYTER_URL: str | None
    CODE_INTERPRETER_JUPYTER_AUTH: str | None
    CODE_INTERPRETER_JUPYTER_AUTH_TOKEN: str | None
    CODE_INTERPRETER_JUPYTER_AUTH_PASSWORD: str | None
    CODE_INTERPRETER_JUPYTER_TIMEOUT: int | None


@router.get('/code_execution', response_model=CodeInterpreterConfigForm)
async def get_code_execution_config(request: Request, user=Depends(get_admin_user)):
    return await get_config_values(CODE_EXECUTION_CONFIG_KEYS)


@router.post('/code_execution', response_model=CodeInterpreterConfigForm)
async def set_code_execution_config(
    request: Request, form_data: CodeInterpreterConfigForm, user=Depends(get_admin_user)
):
    await Config.upsert(config_updates(form_data.model_dump(), CODE_EXECUTION_CONFIG_KEYS))
    values = await get_config_values(CODE_EXECUTION_CONFIG_KEYS)
    await publish_event(
        request,
        EVENTS.CONFIG_CODE_EXECUTION_UPDATED,
        actor=user,
        subject_id='code_execution',
        subject_type='config',
        data={
            'code_execution_enabled': values.get('ENABLE_CODE_EXECUTION'),
            'code_execution_engine': values.get('CODE_EXECUTION_ENGINE'),
            'code_interpreter_enabled': values.get('ENABLE_CODE_INTERPRETER'),
            'code_interpreter_engine': values.get('CODE_INTERPRETER_ENGINE'),
        },
    )
    return values


# Set Default Models
class ModelsConfigForm(BaseModel):
    DEFAULT_MODELS: str | None
    DEFAULT_PINNED_MODELS: str | None
    MODEL_ORDER_LIST: list[str] | None
    DEFAULT_MODEL_METADATA: dict | None = None
    DEFAULT_MODEL_PARAMS: dict | None = None


@router.get('/models/defaults')
async def get_models_defaults(request: Request, user=Depends(get_verified_user)):
    return {
        'DEFAULT_MODEL_METADATA': await Config.get('models.default_metadata'),
        'DEFAULT_FUNCTION_CALLING': (await Config.get('models.default_params') or {}).get('function_calling'),
    }


@router.get('/models', response_model=ModelsConfigForm)
async def get_models_config(request: Request, user=Depends(get_admin_user)):
    return await get_config_values(MODELS_CONFIG_KEYS)


@router.post('/models', response_model=ModelsConfigForm)
async def set_models_config(request: Request, form_data: ModelsConfigForm, user=Depends(get_admin_user)):
    await Config.upsert(config_updates(form_data.model_dump(), MODELS_CONFIG_KEYS))
    from open_webui.utils.models import invalidate_models_cache

    await invalidate_models_cache(request, clear_base_models=False, reason='models_config_updated')
    values = await get_config_values(MODELS_CONFIG_KEYS)
    await publish_event(
        request,
        EVENTS.CONFIG_MODELS_UPDATED,
        actor=user,
        subject_id='models',
        subject_type='config',
        data={
            'default_models': values.get('DEFAULT_MODELS'),
            'default_pinned_models': values.get('DEFAULT_PINNED_MODELS'),
            'model_order_count': len(values.get('MODEL_ORDER_LIST') or []),
        },
    )
    return values


class SubagentsConfigForm(BaseModel):
    ENABLE_SUBAGENTS: bool
    SUBAGENTS_MAX_CONCURRENT: int | None = Field(default=None, gt=0)
    SUBAGENTS_MAX_ASYNC: int | None = Field(default=None, gt=0)
    SUBAGENTS_MAX_ITERATIONS: int | None = Field(default=None, gt=0)
    SUBAGENTS_MAX_OUTPUT: int | None = Field(default=None, gt=0)
    SUBAGENTS_SYSTEM_PROMPT: str
    SUBAGENTS_MODEL_IDS: list[str] = []

    @field_validator(
        'SUBAGENTS_MAX_CONCURRENT',
        'SUBAGENTS_MAX_ASYNC',
        'SUBAGENTS_MAX_ITERATIONS',
        'SUBAGENTS_MAX_OUTPUT',
        mode='before',
    )
    @classmethod
    def normalize_limit(cls, value):
        return None if value in ('', 0) else value

    @field_validator('SUBAGENTS_MAX_CONCURRENT', 'SUBAGENTS_MAX_ASYNC', mode='before')
    @classmethod
    def normalize_legacy_unlimited(cls, value):
        return None if value == -1 else value


@router.get('/subagents', response_model=SubagentsConfigForm)
async def get_subagents_config(user=Depends(get_admin_user)):
    return await get_config_values(SUBAGENTS_CONFIG_KEYS)


@router.post('/subagents', response_model=SubagentsConfigForm)
async def set_subagents_config(
    request: Request,
    form_data: SubagentsConfigForm,
    user=Depends(get_admin_user),
):
    await Config.upsert(config_updates(form_data.model_dump(), SUBAGENTS_CONFIG_KEYS))
    values = await get_config_values(SUBAGENTS_CONFIG_KEYS)
    await publish_event(
        request,
        EVENTS.CONFIG_UPDATED,
        actor=user,
        subject_id='subagents',
        subject_type='config',
        data={'enabled': values.get('ENABLE_SUBAGENTS')},
    )
    return values


class RouterModelRoute(BaseModel):
    model_id: str
    condition: str | None = None
    pattern: str | None = None
    model_config = ConfigDict(extra='forbid')

    @field_validator('condition', 'pattern', mode='before')
    @classmethod
    def normalize_empty(cls, value):
        return value if (value or '').strip() else None

    @model_validator(mode='after')
    def validate_match(self):
        if self.condition and self.pattern:
            raise ValueError('A route can have a condition or a pattern, not both.')
        if self.pattern:
            try:
                re.compile(self.pattern)
            except re.error as e:
                raise ValueError(f'Invalid pattern: {e}')
        return self


class RouterModelMeta(BaseModel):
    routes: list[RouterModelRoute] = Field(min_length=1)
    strategy: Literal['first', 'random'] = 'first'
    model_config = ConfigDict(extra='allow')

    @model_validator(mode='before')
    @classmethod
    def drop_access_grants(cls, data):
        # Access lives on the model row (/models/model/access/update), like any model.
        if isinstance(data, dict):
            data = {key: value for key, value in data.items() if key != 'access_grants'}
        return data

    @field_validator('routes')
    @classmethod
    def group_routes(cls, routes):
        # Stored in the order they're evaluated: patterns, conditions, defaults.
        return (
            [route for route in routes if route.pattern]
            + [route for route in routes if route.condition]
            + [route for route in routes if not (route.pattern or route.condition)]
        )


class RouterModelDecisionsConfig(BaseModel):
    # Structured Outputs asks model_id, a connected model, the same questions as the Decisions API.
    engine: Literal['decisions', 'structured_outputs'] = 'decisions'
    model_id: str = ''
    api_base_url: str = 'https://api.openai.com/v1'
    api_key: str = ''
    model: str = 'gpt-6-luna'
    threshold: float = Field(default=0.5, ge=0, le=1)
    prompt: str = ''


class RouterModelConfig(BaseModel):
    decisions: RouterModelDecisionsConfig | None = None
    model_config = ConfigDict(extra='allow')


class RouterModel(BaseModel):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    meta: RouterModelMeta
    config: RouterModelConfig = Field(default_factory=RouterModelConfig)

    @model_validator(mode='after')
    def validate_decisions(self):
        if any(route.condition for route in self.meta.routes):
            decisions = self.config.decisions
            if not decisions:
                raise ValueError('Routes with a condition need a scoring engine.')
            if decisions.engine == 'structured_outputs':
                if not decisions.model_id.strip():
                    raise ValueError('Structured Outputs needs a model.')
            else:
                try:
                    validate_decisions_config(decisions.api_base_url.strip(), decisions.model.strip())
                except ToolSearchError as e:
                    raise ValueError(str(e))
        else:
            self.config.decisions = None
        return self


class RouterModelsConfigForm(BaseModel):
    ROUTER_MODELS: list[RouterModel]

    @field_validator('ROUTER_MODELS')
    @classmethod
    def validate_unique_ids(cls, value):
        ids = [model.id for model in value]
        if len(ids) != len(set(ids)):
            raise ValueError('Router model IDs must be unique.')
        return value


@router.get('/router_models', response_model=RouterModelsConfigForm)
async def get_router_models_config(user=Depends(get_admin_user)):
    return await get_config_values(ROUTER_MODELS_CONFIG_KEYS)


@router.post('/router_models', response_model=RouterModelsConfigForm)
async def set_router_models_config(
    request: Request,
    form_data: RouterModelsConfigForm,
    user=Depends(get_admin_user),
):
    from open_webui.utils.models import get_all_models

    if not request.app.state.MODELS:
        await get_all_models(request, user=user)
    models = request.app.state.MODELS
    router_model_ids = {model.id for model in form_data.ROUTER_MODELS}

    for router_model in form_data.ROUTER_MODELS:
        existing = models.get(router_model.id)
        if existing and existing.get('owned_by') != 'router':
            raise HTTPException(400, f'Model ID "{router_model.id}" is already in use.')
        for route in router_model.meta.routes:
            if route.model_id in router_model_ids or (models.get(route.model_id) or {}).get('owned_by') == 'router':
                raise HTTPException(400, 'A route cannot use another router model.')

    previous_ids = {model.get('id') for model in await Config.get('router.models', []) or []}
    await Config.upsert(
        config_updates(
            form_data.model_dump(exclude_none=True),
            ROUTER_MODELS_CONFIG_KEYS,
        )
    )
    # A deleted router model takes its model row (and access grants) with it.
    for model_id in previous_ids - router_model_ids:
        if await Models.get_model_by_id(model_id):
            await Models.delete_model_by_id(model_id)
    from open_webui.utils.models import invalidate_models_cache

    await invalidate_models_cache(request, clear_base_models=False, reason='router_models_config_updated')
    values = await get_config_values(ROUTER_MODELS_CONFIG_KEYS)
    await publish_event(
        request,
        EVENTS.CONFIG_UPDATED,
        actor=user,
        subject_id='router_models',
        subject_type='config',
        data={'count': len(values.get('ROUTER_MODELS') or [])},
    )
    return values


class PromptSuggestion(BaseModel):
    title: list[str]
    content: str


class SetDefaultSuggestionsForm(BaseModel):
    suggestions: list[PromptSuggestion] | None
    i18n: dict[str, Any] | None = None


@router.post('/suggestions', response_model=dict)
async def set_default_suggestions(
    request: Request,
    form_data: SetDefaultSuggestionsForm,
    user=Depends(get_admin_user),
):
    data = form_data.model_dump()
    await Config.upsert(
        {
            'ui.prompt_suggestions': data['suggestions'],
            'ui.prompt_suggestions_i18n': data.get('i18n') or {},
        }
    )
    suggestions = await Config.get('ui.prompt_suggestions')
    suggestions_i18n = await Config.get('ui.prompt_suggestions_i18n')
    await publish_event(
        request,
        EVENTS.CONFIG_SUGGESTIONS_UPDATED,
        actor=user,
        subject_id='ui.prompt_suggestions',
        subject_type='config',
        data={'count': len(suggestions or [])},
    )
    return {'suggestions': suggestions, 'i18n': suggestions_i18n}


# Set Banners


class SetBannersForm(BaseModel):
    banners: list[BannerModel]


@router.post('/banners', response_model=list[BannerModel])
async def set_banners(
    request: Request,
    form_data: SetBannersForm,
    user=Depends(get_admin_user),
):
    data = form_data.model_dump()
    await Config.upsert({'ui.banners': data['banners']})
    banners = await Config.get('ui.banners')
    await publish_event(
        request,
        EVENTS.CONFIG_BANNERS_UPDATED,
        actor=user,
        subject_id='ui.banners',
        subject_type='config',
        data={'count': len(banners or [])},
    )
    return banners


@router.get('/banners', response_model=list[BannerModel])
async def get_banners(
    request: Request,
    user=Depends(get_verified_user),
):
    return await Config.get('ui.banners')
