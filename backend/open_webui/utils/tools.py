from __future__ import annotations

import asyncio
import base64
import copy
import inspect
import json
import logging
import ntpath
import os
import posixpath
import re
import time
from functools import cache, partial, update_wrapper, wraps
from typing import (
    Any,
    Awaitable,
    Callable,
    Literal,
    Optional,
    Type,
    get_args,
    get_origin,
    get_type_hints,
)
from urllib.parse import quote, urlencode

import aiohttp
import yaml
from fastapi import HTTPException, Request
from open_webui.utils.machines import is_machine_ref
from open_webui.config import BYPASS_ADMIN_ACCESS_CONTROL
from open_webui.env import (
    AIOHTTP_CLIENT_ALLOW_REDIRECTS,
    AIOHTTP_CLIENT_SESSION_SSL,
    AIOHTTP_CLIENT_SESSION_TOOL_SERVER_SSL,
    AIOHTTP_CLIENT_TIMEOUT,
    AIOHTTP_CLIENT_TIMEOUT_TOOL_SERVER,
    AIOHTTP_CLIENT_TIMEOUT_TOOL_SERVER_DATA,
    ENABLE_FORWARD_USER_INFO_HEADERS,
    ENABLE_TOOL_SERVERS,
    ENABLE_TOOLS,
    FORWARD_SESSION_INFO_HEADER_CHAT_ID,
    FORWARD_SESSION_INFO_HEADER_MESSAGE_ID,
    REDIS_KEY_PREFIX,
)
from open_webui.models.access_grants import AccessGrants
from open_webui.models.config import Config
from open_webui.models.files import Files
from open_webui.models.groups import Groups
from open_webui.models.tools import Tools
from open_webui.models.users import UserModel, Users
from open_webui.tools.builtin import (
    ask_user,
    delegate_task,
    display_file,
    execute_code,
    fetch_url,
    generate_image,
    generate_video,
    get_current_timestamp,
    grep_chat_files,
    grep_knowledge_files,
    kb_exec,
    list_automations,
    list_calendars,
    list_chat_files,
    list_knowledge,
    list_memories,
    list_memory_paths,
    manage_automation,
    manage_calendar_event,
    manage_model,
    manage_task,
    manage_tool,
    notify,
    query_chat_files,
    query_knowledge_bases,
    query_knowledge_files,
    read_memory_path,
    render_visualization,
    run_program,
    search_calendar_events,
    search_channel_messages,
    search_channels,
    search_chats,
    search_knowledge_bases,
    search_knowledge_files,
    search_memories,
    search_notes,
    search_tasks,
    search_users,
    search_web,
    send_message,
    timer,
    update_memory,
    view_channel_message,
    view_chat,
    view_file,
    view_skill,
    read_skill_file,
    grep_skill_files,
    create_skill,
    update_skill_files,
    manage_note,
    search_canvases,
    manage_canvas,
    search_artifacts,
    manage_artifact,
    write_todos,
)
from open_webui.tools.visualizations import DEFAULT_VISUALIZATION_PROMPT_TEMPLATE
from open_webui.utils.access_control import get_permissions, has_access, has_connection_access
from open_webui.utils.access_control.files import has_access_to_file
from open_webui.utils.chat_id import is_saved_chat_id, is_temporary_chat_id
from open_webui.utils.headers import (
    bearer_auth_header,
    get_custom_headers,
    include_user_info_headers,
    normalize_bearer_token,
)
from open_webui.utils.json_codec import JSONCodec
from open_webui.utils.mcp.client import MCPClient, OAuthTokenAuth
from open_webui.utils.misc import is_string_allowed
from open_webui.utils.oauth import get_system_oauth_token
from open_webui.utils.secrets import SecretError, resolve_secret
from open_webui.utils.plugin import (
    get_tool_contents_cache,
    get_tools_cache,
    load_tool_module_by_id,
    set_tool_module_in_cache,
    sync_tool_sandbox_engine,
)
from open_webui.utils.tether import RelayInterrupted, get_tether_connections
from open_webui.utils.machines import (
    get_machine_client,
    get_machine_url,
)
from open_webui.utils.valves import decrypt_valves
from open_webui.utils.voice_avatar import avatar_animation_tools
from pydantic import BaseModel, Field, create_model
from pydantic.fields import FieldInfo

log = logging.getLogger(__name__)


async def build_tool_server_headers(
    connection: dict,
    request,
    user,
    server_id: str = '',
    metadata: dict | None = None,
    refresh: bool = False,
) -> tuple[dict, dict]:
    """Build auth headers and cookies for a tool server connection.

    Handles bearer, session, system_oauth, and oauth_2.1 auth types plus
    custom header interpolation and user-info forwarding.
    Shared by MCP and OpenAPI paths.

    Returns (headers, cookies).
    """
    metadata = metadata or {}

    auth_type = connection.get('auth_type', 'bearer')
    headers = {}
    cookies = getattr(request, 'cookies', {}) if connection.get('forward_cookies', False) else {}

    if auth_type == 'bearer':
        headers.update(bearer_auth_header(await resolve_secret(connection.get('key', ''))))
    elif auth_type == 'session':
        headers.update(bearer_auth_header(request.state.token.credentials))
    elif auth_type == 'system_oauth':
        oauth_token = await get_system_oauth_token(request, user)
        if oauth_token:
            headers.update(bearer_auth_header(oauth_token.get('access_token', '')))
    elif auth_type in ('oauth_2.1', 'oauth_2.1_static', 'oauth_2.1_cimd'):
        try:
            splits = server_id.split(':')
            oauth_server_id = splits[-1] if len(splits) > 1 else server_id
            connection_type = connection.get('type', 'openapi')
            oauth_token = await request.app.state.oauth_client_manager.get_oauth_token(
                user.id, f'{connection_type}:{oauth_server_id}', force_refresh=refresh
            )
            if oauth_token:
                headers.update(bearer_auth_header(oauth_token.get('access_token', '')))
        except Exception as e:
            log.error(f'Error getting OAuth token: {e}')

    # Interpolate template vars in custom connection headers
    connection_headers = connection.get('headers', None)
    if connection_headers and isinstance(connection_headers, dict):
        for key, value in (await get_custom_headers(connection_headers, user, metadata)).items():
            headers['Authorization' if key.lower() == 'authorization' else key] = value

    # Add user info headers if enabled
    if ENABLE_FORWARD_USER_INFO_HEADERS and user:
        headers = include_user_info_headers(headers, user)
        if metadata.get('chat_id'):
            headers[FORWARD_SESSION_INFO_HEADER_CHAT_ID] = metadata['chat_id']
        if metadata.get('message_id'):
            headers[FORWARD_SESSION_INFO_HEADER_MESSAGE_ID] = metadata['message_id']

    return headers, cookies


async def connect_mcp_server(
    request,
    server_id: str,
    user,
    extra_params: dict,
) -> tuple[MCPClient, list[dict]] | None:
    """Resolve an MCP server connection, authenticate, and return (client, tool_specs).

    Returns None if the server is not found or access is denied.
    """
    if not ENABLE_TOOL_SERVERS:
        log.debug('MCP resolution skipped: external plugins are disabled')
        return None

    mcp_server_connection = None
    if server_id.startswith('tether:'):
        server = next(
            (item for item in await get_tether_tool_servers(user, 'mcp') if 'tether:' + item['id'] == server_id), None
        )
        if server:
            mcp_server_connection = {
                'auth_type': 'none',
                'config': {
                    'enable': True,
                    'access_grants': [{'principal_type': 'user', 'principal_id': user.id, 'permission': 'read'}],
                },
                'tether': {
                    'user_id': user.id,
                    'device_id': server['device_id'],
                    'service': server['service'],
                    'transport': server['transport'],
                },
            }
    else:
        for server_connection in await Config.get('tool_server.connections', []):
            if (
                server_connection.get('type', '') == 'mcp'
                and (server_connection.get('info') or {}).get('id') == server_id
            ):
                mcp_server_connection = server_connection
                break

    if not mcp_server_connection or not (mcp_server_connection.get('config') or {}).get('enable'):
        log.error('MCP server with id %s not found', server_id[:64])
        return None

    if not await has_connection_access(user, mcp_server_connection):
        log.warning(f'Access denied to MCP server {server_id} for user {user.id}')
        return None

    metadata = extra_params.get('__metadata__', {})

    async def get_headers(refresh=False):
        headers, _ = await build_tool_server_headers(
            mcp_server_connection, request, user, server_id=server_id, metadata=metadata, refresh=refresh
        )
        return headers

    auth_type = mcp_server_connection.get('auth_type')
    if auth_type in ('oauth_2.1', 'oauth_2.1_static', 'oauth_2.1_cimd') and not (await get_headers()).get(
        'Authorization'
    ):
        raise HTTPException(status_code=401, detail='Auth required')

    auth = (
        OAuthTokenAuth(get_headers)
        if auth_type in ('system_oauth', 'oauth_2.1', 'oauth_2.1_static', 'oauth_2.1_cimd')
        else None
    )
    headers = {} if auth else await get_headers()

    client = MCPClient(
        event_caller=extra_params.get('__event_call__') if metadata.get('session_id') else None,
        server_name=server_id,
    )
    try:
        await client.connect(
            url=mcp_server_connection.get('url', ''),
            headers=headers if headers else None,
            auth=auth,
            **({'tether': mcp_server_connection['tether']} if mcp_server_connection.get('tether') else {}),
        )
        function_name_filter_list = (mcp_server_connection.get('config') or {}).get('function_name_filter_list', '')
        if isinstance(function_name_filter_list, str):
            function_name_filter_list = function_name_filter_list.split(',')

        tool_specs = await client.list_tool_specs()
        if function_name_filter_list:
            tool_specs = [spec for spec in tool_specs if is_string_allowed(spec['name'], function_name_filter_list)]
            client.tool_definitions = {
                name: tool
                for name, tool in client.tool_definitions.items()
                if is_string_allowed(name, function_name_filter_list)
            }
        return client, tool_specs
    except BaseException:
        await client.disconnect()
        raise


async def find_tool(request, user, path: str, extra_params: dict, builtins: dict) -> tuple[dict | None, dict | None]:
    """The tool "namespace.name" means for this user, and an MCP tool's own definition.

    Automations and artifacts save what this returns, so they later reach that tool and nothing else.
    """
    if len(path) > 256 or path.count('.') > 8:
        return None, None
    # A namespace may itself contain dots, so try each split, shortest namespace first.
    parts = path.split('.')
    for i in range(1, len(parts)):
        namespace, name = '.'.join(parts[:i]), '.'.join(parts[i:])
        source = definition = None
        if namespace == 'builtin':
            source = {'type': 'builtin'} if name in builtins else None
        elif name in await get_tools(request, [namespace], user, extra_params):
            source = {'type': 'tool', 'tool_id': namespace}
        elif connected := await connect_mcp_server(request, namespace, user, extra_params):
            client, _ = connected
            if name in client.tool_definitions:
                source = {'type': 'mcp', 'server_id': namespace}
                definition = client.tool_definitions[name]
            await client.disconnect()
        if source:
            return {'namespace': namespace, 'name': name, 'source': {**source, 'name': name}}, definition
    return None, None


async def call_tool_source(request, user, source: dict, arguments: dict, extra_params: dict, builtins: dict):
    """Call a tool saved by `find_tool`, as this user. Returns JSON values."""
    name = source['name']
    if source['type'] == 'mcp':
        connected = await connect_mcp_server(request, source['server_id'], user, extra_params)
        if not connected:
            raise ValueError(f'MCP server {source["server_id"]} is not available.')
        client, _ = connected
        try:
            if name not in client.tool_definitions:
                raise ValueError(f'Tool "{source["server_id"]}.{name}" is not available.')
            raw = await client.call_tool_raw(name, arguments)
        finally:
            await client.disconnect()
        texts = [item['text'] for item in raw.get('content', []) if item.get('type') == 'text']
        if raw.get('isError'):
            raise ValueError('\n'.join(texts) or 'The MCP tool returned an error.')
        if raw.get('structuredContent') is not None:
            return raw['structuredContent']
        result = '\n'.join(texts)
    else:
        tools = (
            builtins
            if source['type'] == 'builtin'
            else await get_tools(request, [source['tool_id']], user, extra_params)
        )
        if not tools or name not in tools:
            namespace = source.get('tool_id', 'builtin')
            raise ValueError(f'Tool "{namespace}.{name}" is not available.')
        result = await tools[name]['callable'](**arguments)
        result = result[0] if isinstance(result, tuple) else result
    if isinstance(result, str):
        try:
            return json.loads(result)
        except ValueError:
            return result
    return json.loads(json.dumps(result, default=str))


# Let no function be called without need, and let what
# it yields justify the cost of running it.
async def get_async_tool_function_and_apply_extra_params(
    function: Callable, extra_params: dict, function_introspection=None
) -> Callable[..., Awaitable]:
    if function_introspection is None:
        sig = inspect.signature(function)
        try:
            type_hints = get_type_hints(function)
        except Exception:
            type_hints = {}
    else:
        sig, type_hints = function_introspection

    def coerce_kwargs(kwargs):
        # Automations and artifacts pass their arguments straight here; they can't set what we inject, like __user__.
        kwargs = {
            name: value for name, value in kwargs.items() if not (name.startswith('__') and name in sig.parameters)
        }
        for name, value in kwargs.items():
            if name not in sig.parameters:
                continue

            annotation = type_hints.get(name, sig.parameters[name].annotation)
            if get_origin(annotation) is Literal and value not in get_args(annotation):
                raise ValueError(f'{name} must be one of: {", ".join(map(str, get_args(annotation)))}')
            if value is None:
                continue

            args = set(get_args(annotation))
            if isinstance(value, str) and (annotation is int or args == {int, type(None)}):
                kwargs[name] = int(value)
            elif (
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and (annotation is str or args == {str, type(None)})
            ):
                kwargs[name] = str(value)
        return kwargs

    extra_params = {k: v for k, v in extra_params.items() if k in sig.parameters}
    partial_func = partial(function, **extra_params)

    # Remove the 'frozen' keyword arguments from the signature
    # python-genai uses the signature to infer the tool properties for native function calling
    parameters = []
    for name, parameter in sig.parameters.items():
        # Exclude keyword arguments that are frozen
        if name in extra_params:
            continue
        # Keep remaining parameters
        parameters.append(parameter)

    new_sig = inspect.Signature(parameters=parameters, return_annotation=sig.return_annotation)

    if inspect.iscoroutinefunction(function):
        # wrap the functools.partial as python-genai has trouble with it
        # https://github.com/googleapis/python-genai/issues/907
        async def new_function(*args, **kwargs):
            return await partial_func(*args, **coerce_kwargs(kwargs))

    else:
        # Make it a coroutine function when it is not already
        async def new_function(*args, **kwargs):
            return partial_func(*args, **coerce_kwargs(kwargs))

    update_wrapper(new_function, function)
    new_function.__signature__ = new_sig

    new_function.__function__ = function  # type: ignore
    new_function.__extra_params__ = extra_params  # type: ignore

    return new_function


async def get_updated_tool_function(function: Callable, extra_params: dict):
    # Get the original function and merge updated params
    __function__ = getattr(function, '__function__', None)
    __extra_params__ = getattr(function, '__extra_params__', None)

    if __function__ is not None and __extra_params__ is not None:
        updated = await get_async_tool_function_and_apply_extra_params(
            __function__,
            {**__extra_params__, **extra_params},
        )
        tool_id = getattr(function, '__tool_id__', None)
        return guard_tool_enabled(tool_id, updated) if tool_id is not None else updated

    return function


def guard_tool_enabled(tool_id: str, function: Callable) -> Callable:
    @wraps(function)
    async def guarded(*args, **kwargs):
        # Resolve again at invocation: a chat may have prepared this callable before a toggle.
        if not await Tools.is_tool_active(tool_id):
            raise HTTPException(status_code=403, detail='Tool is disabled or no longer available')
        return await function(*args, **kwargs)

    guarded.__tool_id__ = tool_id
    return guarded


async def get_tools(request: Request, tool_ids: list[str], user: UserModel, extra_params: dict) -> dict[str, dict]:
    """Load tools for the given tool_ids, checking access control."""
    if not tool_ids:
        return {}

    enabled_ids = [
        tool_id for tool_id in tool_ids if (ENABLE_TOOL_SERVERS if tool_id.startswith('server:') else ENABLE_TOOLS)
    ]
    if len(enabled_ids) != len(tool_ids):
        log.debug('Excluded tools disabled by plugin configuration')
    tool_ids = enabled_ids
    if not tool_ids:
        return {}

    tools_dict = {}
    await sync_tool_sandbox_engine(request)

    bypass_access_control = user.role == 'admin' and BYPASS_ADMIN_ACCESS_CONTROL

    # Get user's group memberships for access control checks
    user_group_ids = (
        set()
        if bypass_access_control
        else {group.id for group in await Groups.get_groups_by_member_id(user.id, include_inherited=True)}
    )

    # Batch-fetch all DB tools in one query instead of one per tool_id
    local_tool_ids = [tool_id for tool_id in tool_ids if not tool_id.startswith('server:')]
    tool_models = await Tools.get_tools_by_ids(local_tool_ids) if local_tool_ids else {}
    granted_tool_ids = (
        set()
        if bypass_access_control
        else await AccessGrants.get_accessible_resource_ids(
            user_id=user.id,
            resource_type='tool',
            resource_ids=[tool.id for tool in tool_models.values() if tool.is_active and tool.user_id != user.id],
            permission='read',
            user_group_ids=user_group_ids,
        )
    )
    accessible_tool_ids = {
        tool.id
        for tool in tool_models.values()
        if tool.is_active and (bypass_access_control or tool.user_id == user.id or tool.id in granted_tool_ids)
    }
    valves_by_id: dict[str, dict] | None = None
    user_valves_by_id: dict | None = None
    tool_servers: list[dict] | None = None
    connections: list[dict] | None = None

    for tool_id in tool_ids:
        tool = tool_models.get(tool_id)
        if tool:
            if not tool.is_active:
                continue
            # Check access control for local tools
            if tool.id not in accessible_tool_ids:
                log.warning(f'Access denied to tool {tool_id} for user {user.id}')
                continue

            tools_cache = get_tools_cache(request)
            tool_contents_cache = get_tool_contents_cache(request)
            module = tools_cache.get(tool_id)
            if module is None or tool_contents_cache.get(tool_id) != tool.content:
                try:
                    module, _, source_module = await load_tool_module_by_id(tool_id, content=tool.content)
                except Exception:
                    await Tools.update_tool_by_id(tool_id, {'is_active': False})
                    raise
                set_tool_module_in_cache(request, tool_id, tool.content, module, source_module)

            __user__ = {
                **extra_params['__user__'],
            }

            # Set valves for the tool
            if hasattr(module, 'valves') and hasattr(module, 'Valves'):
                if valves_by_id is None:
                    valves_by_id = await Tools.get_tool_valves_by_ids(list(accessible_tool_ids))
                valves = valves_by_id.get(tool_id) or {}
                module.valves = module.Valves(**valves)
            if hasattr(module, 'UserValves'):
                if user_valves_by_id is None:
                    current = await Users.get_user_by_id(user.id)
                    user_settings = current.settings.model_dump() if current and current.settings else {}
                    user_valves_by_id = (user_settings.get('tools') or {}).get('valves') or {}
                __user__['valves'] = module.UserValves(  # type: ignore
                    **decrypt_valves(user_valves_by_id.get(tool_id))
                )

            for spec in tool.specs:
                # TODO: Fix hack for OpenAI API
                # Some times breaks OpenAI but others don't. Leaving the comment
                for val in spec.get('parameters', {}).get('properties', {}).values():
                    if val.get('type') == 'str':
                        val['type'] = 'string'

                # Remove internal reserved parameters (e.g. __id__, __user__)
                spec['parameters']['properties'] = {
                    key: val for key, val in spec['parameters']['properties'].items() if not key.startswith('__')
                }

                # convert to function that takes only model params and inserts custom params
                function_name = spec['name']
                tool_function = getattr(module, function_name)
                callable = await get_async_tool_function_and_apply_extra_params(
                    tool_function,
                    {
                        **extra_params,
                        '__id__': tool_id,
                        '__user__': __user__,
                    },
                )
                callable = guard_tool_enabled(tool_id, callable)

                # TODO: Support Pydantic models as parameters
                if callable.__doc__ and callable.__doc__.strip() != '':
                    s = re.split(':(param|return)', callable.__doc__, 1)
                    spec['description'] = s[0]
                else:
                    spec['description'] = function_name

                tool_dict = {
                    'tool_id': tool_id,
                    'callable': callable,
                    'spec': spec,
                    # Misc info
                    'metadata': {
                        'file_handler': hasattr(module, 'file_handler') and module.file_handler,
                        'citation': hasattr(module, 'citation') and module.citation,
                    },
                }

                # Handle function name collisions
                while function_name in tools_dict:
                    log.warning(f'Tool {function_name} already exists in another tools!')
                    # Prepend tool ID to function name
                    function_name = f'{tool_id}_{function_name}'

                tool_dict['spec'] = {**tool_dict['spec'], 'name': function_name}
                tools_dict[function_name] = tool_dict
        else:
            if tool_id.startswith('server:'):
                splits = tool_id.split(':')

                if len(splits) == 2:
                    type = 'openapi'
                    server_id = splits[1]
                elif len(splits) >= 3:
                    type = splits[1]
                    server_id = ':'.join(splits[2:])

                server_id_splits = server_id.split('|')
                if len(server_id_splits) == 2:
                    server_id = server_id_splits[0]
                    function_names = server_id_splits[1].split(',')

                if type == 'tether':
                    # A tool server the user added in Tether, reached through it.
                    loaded = await get_tether_tool_server(user, server_id)
                    if loaded is None:
                        log.warning(f"Tool server {server_id} is not offered by any of the user's devices")
                        continue
                    tool_server_data, tool_server_connection = loaded
                elif type == 'openapi':
                    if tool_servers is None:
                        tool_servers = await get_tool_servers(request)
                    tool_server_data = None
                    for server in tool_servers:
                        if server['id'] == server_id:
                            tool_server_data = server
                            break

                    if tool_server_data is None:
                        log.warning(f'Tool server data not found for {server_id}')
                        continue

                    tool_server_idx = tool_server_data.get('idx', 0)
                    if connections is None:
                        connections = await Config.get('tool_server.connections', []) or []
                    if tool_server_idx >= len(connections):
                        log.warning(
                            f'Tool server index {tool_server_idx} out of range '
                            f'(have {len(connections)} connections), skipping server {server_id}'
                        )
                        continue
                    tool_server_connection = connections[tool_server_idx]

                    # Check access control for tool server
                    if not await has_connection_access(user, tool_server_connection, user_group_ids):
                        log.warning(f'Access denied to tool server {server_id} for user {user.id}')
                        continue

                else:
                    continue

                specs = tool_server_data.get('specs', [])
                function_name_filter_list = tool_server_connection.get('config', {}).get(
                    'function_name_filter_list', ''
                )

                if isinstance(function_name_filter_list, str):
                    function_name_filter_list = function_name_filter_list.split(',')

                for spec in specs:
                    function_name = spec['name']
                    if function_name_filter_list:
                        if not is_string_allowed(function_name, function_name_filter_list):
                            # Skip this function
                            continue

                    metadata = extra_params.get('__metadata__', {})

                    async def make_tool_function(function_name, tool_server_data, connection, server_id, metadata):
                        async def tool_function(**kwargs):
                            headers, cookies = await build_tool_server_headers(
                                connection, request, user, server_id=server_id, metadata=metadata
                            )
                            headers.setdefault('Content-Type', 'application/json')
                            return await execute_tool_server(
                                url=tool_server_data['url'],
                                headers=headers,
                                cookies=cookies,
                                name=function_name,
                                params=kwargs,
                                server_data=tool_server_data,
                            )

                        return tool_function

                    tool_function = await make_tool_function(
                        function_name, tool_server_data, tool_server_connection, server_id, metadata
                    )

                    callable = await get_async_tool_function_and_apply_extra_params(
                        tool_function,
                        {},
                    )

                    tool_dict = {
                        'tool_id': tool_id,
                        'callable': callable,
                        'spec': clean_openai_tool_schema(spec),
                        # Misc info
                        'type': 'external',
                    }

                    # Handle function name collisions
                    while function_name in tools_dict:
                        log.warning(f'Tool {function_name} already exists in another tools!')
                        # Prepend server ID to function name
                        function_name = re.sub(r'[^a-zA-Z0-9_-]', '_', f'{server_id}_{function_name}')

                    tool_dict['spec'] = {**tool_dict['spec'], 'name': function_name}
                    tools_dict[function_name] = tool_dict

    return tools_dict


def is_file_context_enabled(model: dict, metadata: dict) -> bool:
    # Calls without a session get no file tools, so they need the file text.
    return (model.get('info', {}).get('meta', {}).get('capabilities') or {}).get(
        'file_context',
        metadata.get('params', {}).get('function_calling') == 'legacy' or not metadata.get('session_id'),
    )


async def get_attached_knowledge(model: dict, metadata: dict, user: UserModel) -> list[dict]:
    model_meta = model.get('info', {}).get('meta', {})
    knowledge = []
    seen = set()

    for source, items in (
        ('model', model_meta.get('knowledge') or []),
        ('folder', metadata.get('folder_knowledge') or []),
    ):
        for item in items:
            if not isinstance(item, dict):
                continue
            key = (item.get('type'), item.get('id'))
            if not all(key) or key in seen:
                continue
            knowledge.append({**item, 'source': source})
            seen.add(key)

    if not is_file_context_enabled(model, metadata):
        for item in metadata.get('files') or []:
            if not isinstance(item, dict) or item.get('type') not in ('collection', 'note'):
                continue
            key = (item.get('type'), item.get('id'))
            if not all(key) or key in seen:
                continue
            knowledge.append(
                {
                    'type': item.get('type'),
                    'id': item.get('id'),
                    'name': item.get('name'),
                    'source': 'chat',
                }
            )
            seen.add(key)

    if user.role != 'admin':
        file_owner_ids = await Files.get_owner_ids_by_file_ids(
            [item['id'] for item in knowledge if item['type'] == 'file' and item['source'] == 'model']
        )
        knowledge = [
            item
            for item in knowledge
            if item['type'] != 'file'
            or item['source'] != 'model'
            or file_owner_ids.get(item['id']) == model.get('info', {}).get('user_id')
            or await has_access_to_file(item['id'], 'read', user)
        ]

    return knowledge


async def get_builtin_tools(
    request: Request, extra_params: dict, features: dict = None, model: dict = None, is_note_chat: bool = False
) -> dict[str, dict]:
    """
    Get built-in tools for native function calling.
    Note chats can still use permitted note tools when the model disables built-ins.
    """
    tools_dict = {}
    builtin_functions = []
    features = features or {}
    model = model or {}

    # Helper to get model capabilities (defaults to True if not specified)
    def get_model_capability(name: str, default: bool = True) -> bool:
        return (model.get('info', {}).get('meta', {}).get('capabilities') or {}).get(name, default)

    # Helper to check if a builtin tool category is enabled via meta.builtinTools
    # Defaults to True if not specified (backward compatible)
    def is_builtin_tool_enabled(category: str, default: bool = True) -> bool:
        builtin_tools = model.get('info', {}).get('meta', {}).get('builtinTools', {})
        return builtin_tools.get(category, default)

    # Helper to check user-level feature permission (admins always pass)
    user = extra_params.get('__user__', {})
    config = await Config.get_many(
        'memories.enable',
        'web.search.enable',
        'image_generation.enable',
        'images.edit.enable',
        'video_generation.enable',
        'code_interpreter.enable',
        'notes.enable',
        'channels.enable',
        'automations.enable',
        'tasks.enable',
        'canvas.enable',
        'artifacts.enable',
        'folders.enable',
        'calendar.enable',
        'ui.enable_user_webhooks',
        'subagents.enable',
        'chat.visualizations.prompt_template',
        'chat.programmatic_tool_calling.enable',
        'user.permissions',
    )

    user_permissions: dict | None = None

    async def has_user_permission(permission_key: str) -> bool:
        nonlocal user_permissions
        if user.get('role') == 'admin':
            return True
        if user_permissions is None:
            user_permissions = await get_permissions(user.get('id', ''), config.get('user.permissions'))
        section, key = permission_key.split('.', 1) if '.' in permission_key else ('features', permission_key)
        return bool(user_permissions.get(section, {}).get(key))

    async def has_user_chat_permission(permission_key: str) -> bool:
        return await has_user_permission(f'chat.{permission_key}')

    notes_allowed = (
        (is_note_chat or is_builtin_tool_enabled('notes'))
        and config.get('notes.enable')
        and await has_user_permission('notes')
    )
    note_functions = [search_notes, manage_note] if notes_allowed else []
    if is_note_chat and not get_model_capability('builtin_tools'):
        # Keep the note editor functional without opting into any other built-ins.
        return await _build_builtin_tools(request, extra_params, note_functions, config, model)

    gestures = (model.get('info', {}).get('meta', {}).get('voice_avatar') or {}).get('gestures', [])
    event_call = extra_params.get('__event_call__')
    if (
        features.get('voice')
        and gestures
        and event_call
        and get_model_capability('builtin_tools')
        and not getattr(request.state, 'internal', False)
        and await has_user_chat_permission('call')
    ):
        spec = avatar_animation_tools(gestures)[0]
        spec.pop('type')
        names = set(spec['parameters']['properties']['name']['enum'])

        async def play_animation(name: str):
            if not isinstance(name, str) or name not in names:
                return {'status': 'unavailable'}
            try:
                result = await asyncio.wait_for(
                    event_call({'type': 'voice:play_animation', 'data': {'name': name, 'model_id': model['id']}}),
                    timeout=3,
                )
                if isinstance(result, dict) and result.get('status') in {'started', 'cancelled', 'unavailable'}:
                    return {'status': result['status']}
            except Exception:
                pass
            return {'status': 'unavailable'}

        tools_dict['play_animation'] = {
            'tool_id': 'builtin:play_animation',
            'callable': play_animation,
            'spec': spec,
            'type': 'builtin',
        }

    if is_builtin_tool_enabled('visualizations', False):
        builtin_functions.append(render_visualization)

    # Time utilities - available for date calculations
    if is_builtin_tool_enabled('time'):
        builtin_functions.append(get_current_timestamp)

    if is_builtin_tool_enabled('user_input', True) and getattr(request.state, 'subagent', False) is not True:
        builtin_functions.append(ask_user)

    metadata = extra_params.get('__metadata__') or {}
    chat_files = metadata.get('files') or extra_params.get('__files__') or []
    has_chat_files = any(
        isinstance(item, dict)
        and item.get('type', 'file') == 'file'
        and (item.get('id') or item.get('url'))
        and not str(item.get('id') or item.get('url')).startswith(('http://', 'https://', 'data:'))
        for item in chat_files
    )

    if (
        is_builtin_tool_enabled('files')
        and get_model_capability('file_upload')
        and not is_file_context_enabled(model, metadata)
        and has_chat_files
        and await has_user_chat_permission('file_upload')
    ):
        builtin_functions.extend([list_chat_files, query_chat_files, grep_chat_files, view_file, display_file])

    # Knowledge base tools - conditional injection based on model knowledge
    # If model has attached knowledge (any type), only provide query_knowledge_files
    # Otherwise, provide all KB browsing tools
    model_knowledge = await get_attached_knowledge(model, metadata, UserModel(**user))
    if is_builtin_tool_enabled('knowledge'):
        from open_webui.env import ENABLE_KB_EXEC

        if ENABLE_KB_EXEC:
            builtin_functions.append(kb_exec)
            builtin_functions.append(query_knowledge_files)
            builtin_functions.append(display_file)
            # Notes attached to the model need manage_note's view since kb_exec is file-only
            if model_knowledge:
                knowledge_types = {item.get('type') for item in model_knowledge}
                if 'note' in knowledge_types:
                    builtin_functions.append(manage_note)
            if not model_knowledge:
                builtin_functions.append(query_knowledge_bases)
                builtin_functions.append(search_knowledge_bases)
        elif model_knowledge:
            builtin_functions.extend(
                [list_knowledge, search_knowledge_files, grep_knowledge_files, query_knowledge_files]
            )

            knowledge_types = {item.get('type') for item in model_knowledge}
            if 'file' in knowledge_types or 'collection' in knowledge_types:
                builtin_functions.extend([view_file, display_file])
            if 'note' in knowledge_types:
                builtin_functions.append(manage_note)
        else:
            builtin_functions.extend(
                [
                    search_knowledge_bases,
                    query_knowledge_bases,
                    grep_knowledge_files,
                    search_knowledge_files,
                    query_knowledge_files,
                    view_file,
                    display_file,
                ]
            )

    # Chats tools - search chat history
    if is_builtin_tool_enabled('chats'):
        builtin_functions.extend([search_chats, view_chat])

    # Users tools - search the user directory (e.g. to resolve @mentions)
    if is_builtin_tool_enabled('users'):
        builtin_functions.append(search_users)

    if (
        is_builtin_tool_enabled('subagents')
        and config.get('subagents.enable')
        and not is_temporary_chat_id(metadata.get('chat_id'))
        and await has_user_permission('subagents')
    ):
        if is_saved_chat_id(metadata.get('chat_id')):
            builtin_functions.append(send_message)
        if not getattr(request.state, 'subagent', False):
            builtin_functions.extend([delegate_task, timer])

    # Add memory tools when memory is enabled and the model allows this builtin category.
    if (
        is_builtin_tool_enabled('memory')
        and config.get('memories.enable')
        and features.get('memory')
        and get_model_capability('memory')
        and await has_user_permission('memories')
    ):
        builtin_functions.extend(
            [
                search_memories,
                list_memory_paths,
                read_memory_path,
                list_memories,
                update_memory,
            ]
        )

    # Add web search tools if builtin category enabled AND enabled globally AND model has web_search capability
    if (
        is_builtin_tool_enabled('web_search')
        and config.get('web.search.enable')
        and get_model_capability('web_search')
        and features.get('web_search')
        and await has_user_permission('web_search')
    ):
        builtin_functions.extend([search_web, fetch_url])

    # Add the image tool if builtin category enabled, generation or editing
    # globally enabled, and allowed by model capability.
    if (
        is_builtin_tool_enabled('image_generation')
        and (config.get('image_generation.enable') or config.get('images.edit.enable'))
        and get_model_capability('image_generation')
        and features.get('image_generation')
        and await has_user_permission('image_generation')
    ):
        builtin_functions.append(generate_image)

    # Add video generation tool if builtin category enabled,
    # globally enabled, and allowed by model capability.
    if (
        is_builtin_tool_enabled('video_generation')
        and config.get('video_generation.enable')
        and get_model_capability('video_generation')
        and features.get('video_generation')
        and await has_user_permission('video_generation')
    ):
        builtin_functions.append(generate_video)

    # Add code interpreter tool if builtin category enabled,
    # globally enabled, and allowed by model capability.
    if (
        is_builtin_tool_enabled('code_interpreter')
        and config.get('code_interpreter.enable')
        and get_model_capability('code_interpreter')
        and features.get('code_interpreter')
        and await has_user_permission('code_interpreter')
    ):
        builtin_functions.append(execute_code)

    # Programmatic tool calling - a program calls the other tools; only its output returns
    if config.get('chat.programmatic_tool_calling.enable'):
        builtin_functions.append(run_program)

    builtin_functions.extend(note_functions)

    # Canvas tools - find, read and draw on canvases
    if is_builtin_tool_enabled('canvas') and config.get('canvas.enable') and await has_user_permission('canvas'):
        builtin_functions.extend([search_canvases, manage_canvas])

    # Artifact tools - find, build and edit saved pages
    if (
        is_builtin_tool_enabled('artifacts')
        and config.get('artifacts.enable')
        and await has_user_permission('artifacts')
    ):
        builtin_functions.extend([search_artifacts, manage_artifact])

    # Channels tools - search channels and messages
    if is_builtin_tool_enabled('channels') and config.get('channels.enable') and await has_user_permission('channels'):
        builtin_functions.extend(
            [
                search_channels,
                search_channel_messages,
                view_channel_message,
            ]
        )

    # Skills tools - overview, targeted search, and bounded reads of relevant passages.
    skill_ids = sorted(set(extra_params.get('__skill_ids__') or []))
    workspace_skill_ids = [skill_id for skill_id in skill_ids if not is_machine_ref(skill_id)]
    if is_builtin_tool_enabled('skills'):
        # Keep the tool list stable across turns when a connected machine adds its first skill.
        if skill_ids or metadata.get('machine_id'):
            builtin_functions.extend([view_skill, read_skill_file, grep_skill_files])
        if workspace_skill_ids:
            builtin_functions.append(update_skill_files)
        if await has_user_permission('workspace.skills'):
            builtin_functions.append(create_skill)

    if ENABLE_TOOLS and is_builtin_tool_enabled('tools'):
        if await has_user_permission('workspace.tools'):
            builtin_functions.append(manage_tool)

    # Model tool - view, create and update workspace models
    if is_builtin_tool_enabled('models') and await has_user_permission('workspace.models'):
        builtin_functions.append(manage_model)

    # Task management - break down complex work into trackable steps
    # Task state is stored on the chats row; local/channel IDs do not have one.
    if is_builtin_tool_enabled('todos') and is_saved_chat_id(metadata.get('chat_id')):
        builtin_functions.append(write_todos)

    # Automation tools - create and manage scheduled automations from chat
    if (
        is_builtin_tool_enabled('automations')
        and config.get('automations.enable')
        and await has_user_permission('automations')
    ):
        builtin_functions.extend([manage_automation, list_automations])

    # Task tools - find, read, create and change the tasks in folders
    if (
        is_builtin_tool_enabled('tasks')
        and config.get('tasks.enable')
        and config.get('folders.enable') is not False
        and await has_user_permission('folders')
    ):
        builtin_functions.extend([search_tasks, manage_task])

    # Calendar tools - list calendars, search/create/update/delete events
    if is_builtin_tool_enabled('calendar') and config.get('calendar.enable') and await has_user_permission('calendar'):
        builtin_functions.extend(
            [
                list_calendars,
                search_calendar_events,
                manage_calendar_event,
            ]
        )

    if (
        is_builtin_tool_enabled('notifications')
        and config.get('ui.enable_user_webhooks')
        and await has_user_permission('webhooks')
    ):
        builtin_functions.append(notify)

    if getattr(request.state, 'internal', False) is True or getattr(request.state, 'subagent', False) is True:
        from open_webui.utils.subagents import MUTATING_MEMORY_TOOLS

        builtin_functions = [func for func in builtin_functions if func.__name__ not in MUTATING_MEMORY_TOOLS]

    tools_dict.update(
        await _build_builtin_tools(request, extra_params, builtin_functions, config, model, chat_files, model_knowledge)
    )
    return tools_dict


async def _build_builtin_tools(
    request: Request,
    extra_params: dict,
    builtin_functions: list[Callable],
    config: dict,
    model: dict,
    chat_files: list | None = None,
    model_knowledge: list | None = None,
) -> dict[str, dict]:
    tools_dict = {}
    user = extra_params.get('__user__', {})
    for func in dict.fromkeys(builtin_functions):
        callable = await get_async_tool_function_and_apply_extra_params(
            func,
            {
                '__request__': request,
                '__user__': user,
                '__event_emitter__': extra_params.get('__event_emitter__'),
                '__event_call__': extra_params.get('__event_call__'),
                '__metadata__': extra_params.get('__metadata__'),
                '__files__': chat_files,
                '__chat_id__': extra_params.get('__chat_id__'),
                '__message_id__': extra_params.get('__message_id__'),
                '__model_knowledge__': model_knowledge,
            },
            get_builtin_function_introspection(func),
        )

        spec = get_builtin_tool_spec(func)
        if func.__name__ == 'render_visualization':
            prompt = config.get('chat.visualizations.prompt_template') or ''
            spec['description'] = prompt if prompt.strip() else DEFAULT_VISUALIZATION_PROMPT_TEMPLATE
        if func.__name__ == 'generate_image':
            # One tool generates and edits; offer only what is turned on.
            if not config.get('images.edit.enable'):
                spec['parameters']['properties'].pop('image_urls', None)
            elif not config.get('image_generation.enable'):
                spec['parameters'].setdefault('required', []).append('image_urls')
        if func.__name__ == 'manage_note' and search_notes not in builtin_functions:
            # Without the notes tools, manage_note is here only for notes attached as knowledge: view only.
            spec['parameters']['properties']['method']['enum'] = ['view']
            view_only = callable

            async def callable(method: str = 'view', _view_only=view_only, **kwargs):
                if method != 'view':
                    return JSONCodec.dumps({'error': 'Notes are read-only in this chat', 'code': 'read_only'})
                return await _view_only(method=method, **kwargs)

        if func.__name__ == 'delegate_task':
            from open_webui.utils.subagents import get_subagent_models

            parameters = spec.get('parameters', {})
            properties = parameters.get('properties', {})
            subagent_models = await get_subagent_models(request, UserModel(**user), model) if user else []
            if subagent_models:
                properties['model_id']['enum'] = [model['id'] for model in subagent_models]
                spec['description'] += f' Available models: {JSONCodec.dumps(subagent_models)}'
            else:
                properties.pop('model_id', None)

        tools_dict[func.__name__] = {
            'tool_id': f'builtin:{func.__name__}',
            'callable': callable,
            'spec': spec,
            'type': 'builtin',
        }

    return tools_dict


def parse_description(docstring: str | None) -> str:
    """
    Parse a function's docstring to extract the description.

    Args:
        docstring (str): The docstring to parse.

    Returns:
        str: The description.
    """

    if not docstring:
        return ''

    lines = [line.strip() for line in docstring.strip().split('\n')]
    description_lines: list[str] = []

    for line in lines:
        if re.match(r':param', line) or re.match(r':return', line):
            break

        description_lines.append(line)

    return '\n'.join(description_lines)


def parse_docstring(docstring):
    """
    Parse a function's docstring to extract parameter descriptions in reST format.

    Args:
        docstring (str): The docstring to parse.

    Returns:
        dict: A dictionary where keys are parameter names and values are descriptions.
    """
    if not docstring:
        return {}

    # Regex to match `:param name: description` format
    param_pattern = re.compile(r':param (\w+):\s*(.*)')
    param_descriptions = {}
    current_param = None

    for line in docstring.splitlines():
        line = line.strip()
        match = param_pattern.match(line)
        if match:
            param_name, param_description = match.groups()
            current_param = None if param_name.startswith('__') else param_name
            if current_param:
                param_descriptions[current_param] = param_description
            continue

        if line.startswith(':'):
            current_param = None
            continue

        if current_param and line:
            param_descriptions[current_param] = '\n'.join(filter(None, [param_descriptions[current_param], line]))

    return param_descriptions


def convert_function_to_pydantic_model(func: Callable, function_introspection=None) -> type[BaseModel]:
    """
    Converts a Python function's type hints and docstring to a Pydantic model,
    including support for nested types, default values, and descriptions.

    Args:
        func: The function whose type hints and docstring should be converted.
        model_name: The name of the generated Pydantic model.

    Returns:
        A Pydantic model class.
    """
    if function_introspection is None:
        type_hints = get_type_hints(func)
        signature = inspect.signature(func)
    else:
        signature, type_hints = function_introspection
    parameters = signature.parameters

    docstring = func.__doc__

    function_description = parse_description(docstring)
    function_param_descriptions = parse_docstring(docstring)

    field_defs = {}
    for name, param in parameters.items():
        # Internal reserved parameters (e.g. __id__, __user__) are not part of the spec
        if name.startswith('__'):
            continue

        type_hint = type_hints.get(name, Any)
        default_value = param.default if param.default is not param.empty else ...

        param_description = function_param_descriptions.get(name, None)

        if param_description:
            field_defs[name] = (
                type_hint,
                Field(default_value, description=param_description),
            )
        else:
            field_defs[name] = type_hint, default_value

    model = create_model(func.__name__, **field_defs)
    model.__doc__ = function_description

    return model


def _resolve_schema_ref(root_schema: dict[str, Any], path: str) -> Any:
    parts = path.split('/')
    if parts[0] != '#':
        raise ValueError('Ref paths must be URI fragments starting with #.')
    target: Any = root_schema
    for segment in parts[1:]:
        key = segment.replace('~1', '/').replace('~0', '~')
        if not isinstance(target, dict) or key not in target:
            raise KeyError(f"Reference '{path}' not found.")
        target = target[key]
    return target


def _dereference_schema_refs(
    node: Any,
    root_schema: dict[str, Any],
    active_refs: frozenset[str] = frozenset(),
    in_properties: bool = False,
) -> Any:
    if isinstance(node, list):
        return [_dereference_schema_refs(item, root_schema, active_refs) for item in node]
    if not isinstance(node, dict):
        return node
    ref_path = node.get('$ref') if not in_properties else None
    is_ref = isinstance(ref_path, str)
    mapped: dict[str, Any] = {}
    for key, value in node.items():
        if not in_properties and key in ('$defs', 'title'):
            continue
        if is_ref and key == '$ref':
            continue
        if not in_properties and key in ('default', 'const', 'enum', 'examples'):
            mapped[key] = value
        else:
            mapped[key] = _dereference_schema_refs(
                value,
                root_schema,
                active_refs,
                in_properties=(not in_properties and key == 'properties'),
            )
    if not is_ref or ref_path in active_refs:
        return mapped
    resolved = _dereference_schema_refs(
        _resolve_schema_ref(root_schema, ref_path), root_schema, active_refs | {ref_path}
    )
    return {**resolved, **mapped} if mapped else resolved


def convert_pydantic_model_to_openai_function_spec(model: type[BaseModel]) -> dict[str, Any]:
    raw_schema = model.model_json_schema()
    root_target = (
        _resolve_schema_ref(raw_schema, raw_schema['$ref']) if isinstance(raw_schema.get('$ref'), str) else raw_schema
    )
    schema = _dereference_schema_refs(raw_schema, raw_schema)
    title = raw_schema.get('title') or (root_target.get('title', '') if isinstance(root_target, dict) else '')
    description = schema.pop('description', '')
    return {
        'name': title,
        'description': description,
        'parameters': schema,
    }


def clean_properties(schema: dict):
    if not isinstance(schema, dict):
        return

    if 'anyOf' in schema:
        non_null_types = [t for t in schema['anyOf'] if t.get('type') != 'null']
        if len(non_null_types) == 1:
            schema.update(non_null_types[0])
            del schema['anyOf']
        else:
            schema['anyOf'] = non_null_types

    if 'default' in schema and schema['default'] is None:
        del schema['default']

    # fix missing type
    if 'type' not in schema and 'anyOf' not in schema and 'properties' not in schema:
        schema['type'] = 'string'

    if 'properties' in schema:
        for prop_name, prop_schema in schema['properties'].items():
            clean_properties(prop_schema)

    if 'items' in schema:
        clean_properties(schema['items'])


def clean_openai_tool_schema(spec: dict) -> dict:

    cleaned_spec = copy.deepcopy(spec)

    if 'parameters' in cleaned_spec:
        clean_properties(cleaned_spec['parameters'])

    return cleaned_spec


@cache
def get_builtin_function_introspection(func: Callable):
    try:
        type_hints = get_type_hints(func)
    except Exception:
        type_hints = {}
    return inspect.signature(func), type_hints


@cache
def build_builtin_tool_spec_json(func: Callable) -> str:
    pydantic_model = convert_function_to_pydantic_model(func, get_builtin_function_introspection(func))
    spec = convert_pydantic_model_to_openai_function_spec(pydantic_model)
    return JSONCodec.dumps(clean_openai_tool_schema(spec))


def get_builtin_tool_spec(func: Callable) -> dict:
    # callers mutate the spec, so parse a fresh copy out of the cached JSON
    return JSONCodec.loads(build_builtin_tool_spec_json(func))


def get_functions_from_tool(tool: object) -> list[Callable]:
    return [
        getattr(tool, func)
        for func in dir(tool)
        if callable(getattr(tool, func))  # checks if the attribute is callable (a method or function).
        and not func.startswith('_')  # filters out internal methods (starting with _) and special (dunder) methods.
        and not inspect.isclass(
            getattr(tool, func)
        )  # ensures that the callable is not a class itself, just a method or function.
    ]


def get_tool_specs(tool_module: object) -> list[dict]:
    function_models = map(convert_function_to_pydantic_model, get_functions_from_tool(tool_module))

    specs = [
        clean_openai_tool_schema(convert_pydantic_model_to_openai_function_spec(function_model))
        for function_model in function_models
    ]

    return specs


# Valid HTTP methods per OpenAPI 3.x – used to skip extension keys (x-*)
# and non-operation path-item fields (summary, description, servers, parameters).
OPENAPI_HTTP_METHODS = {'get', 'put', 'post', 'delete', 'options', 'head', 'patch', 'trace'}
MAX_TOOL_SERVER_SPEC_BYTES = 16 * 1024 * 1024


def resolve_schema(schema, components, resolved_schemas=None, budget: list[int] | None = None):
    """
    Recursively resolves a JSON schema using OpenAPI components.
    """
    if budget is None:
        budget = [MAX_TOOL_SERVER_SPEC_BYTES]

    if not isinstance(schema, dict) or not schema:
        return {}

    budget[0] -= 64
    if budget[0] <= 0:
        raise ValueError('Tool server spec is too large')

    is_root = resolved_schemas is None
    if is_root:
        resolved_schemas = set()

    if '$ref' in schema:
        ref_path = schema['$ref']
        schema_name = ref_path.split('/')[-1]

        if schema_name in resolved_schemas:
            # Avoid infinite recursion on circular references
            return {}

        ref_parts = ref_path.strip('#/').split('/')
        resolved = components
        for part in ref_parts[1:]:  # Skip the initial 'components'
            resolved = resolved.get(part, {})
        # Per-path visited set so sibling refs to the same schema still resolve
        if isinstance(resolved, dict) and resolved:
            budget[0] -= len(json.dumps(resolved, default=str))
            if budget[0] <= 0:
                raise ValueError('Tool server spec is too large')
        return resolve_schema(resolved, components, resolved_schemas | {schema_name}, budget)

    if is_root:
        budget[0] -= len(json.dumps(schema, default=str))
        if budget[0] <= 0:
            raise ValueError('Tool server spec is too large')

    resolved_schema = copy.deepcopy(schema)

    # Recursively resolve inner schemas
    if 'properties' in resolved_schema:
        for prop, prop_schema in resolved_schema['properties'].items():
            resolved_schema['properties'][prop] = resolve_schema(prop_schema, components, resolved_schemas, budget)

    if 'items' in resolved_schema:
        resolved_schema['items'] = resolve_schema(resolved_schema['items'], components, resolved_schemas, budget)

    # Resolve composition keywords (oneOf, anyOf, allOf) which may contain $ref
    for keyword in ('oneOf', 'anyOf', 'allOf'):
        if keyword in resolved_schema and isinstance(resolved_schema[keyword], list):
            resolved_schema[keyword] = [
                resolve_schema(inner, components, resolved_schemas, budget) for inner in resolved_schema[keyword]
            ]

    return resolved_schema


def convert_openapi_to_tool_payload(openapi_spec):
    """
    Converts an OpenAPI specification into a custom tool payload structure.

    Args:
        openapi_spec (dict): The OpenAPI specification as a Python dict.

    Returns:
        list: A list of tool payloads.
    """
    tool_payload = []
    budget = [MAX_TOOL_SERVER_SPEC_BYTES]

    for path, methods in openapi_spec.get('paths', {}).items():
        if not isinstance(methods, dict):
            continue

        # Path-level parameters apply to all operations under this path
        # unless overridden at the operation level (matched by name + in).
        path_level_params = methods.get('parameters', [])
        if not isinstance(path_level_params, list):
            path_level_params = []

        for method, operation in methods.items():
            if method not in OPENAPI_HTTP_METHODS:
                continue
            if not isinstance(operation, dict):
                continue
            if operation.get('operationId'):
                tool = {
                    'name': operation.get('operationId'),
                    'description': operation.get(
                        'description',
                        operation.get('summary', 'No description available.'),
                    ),
                    'parameters': {'type': 'object', 'properties': {}, 'required': []},
                }

                # Merge path-level and operation-level parameters.
                # Operation-level params override path-level params with the
                # same (name, in) pair per the OpenAPI spec.
                op_params = operation.get('parameters', [])
                if not isinstance(op_params, list):
                    op_params = []
                merged_params = {}
                for param in path_level_params:
                    if isinstance(param, dict) and param.get('name'):
                        merged_params[(param['name'], param.get('in', ''))] = param
                for param in op_params:
                    if isinstance(param, dict) and param.get('name'):
                        merged_params[(param['name'], param.get('in', ''))] = param

                for param in merged_params.values():
                    param_name = param.get('name')
                    if not param_name:
                        continue
                    param_schema = param.get('schema', {})
                    description = param_schema.get('description', '')
                    if not description:
                        description = param.get('description') or ''
                    if param_schema.get('enum') and isinstance(param_schema.get('enum'), list):
                        description += f'. Possible values: {", ".join(str(v) for v in param_schema.get("enum"))}'
                    param_property = {
                        **resolve_schema(param_schema, openapi_spec.get('components', {}), budget=budget),
                        'description': description,
                    }

                    # Filter out None values to prevent schema validation errors
                    param_property = {k: v for k, v in param_property.items() if v is not None}

                    tool['parameters']['properties'][param_name] = param_property
                    if param.get('required'):
                        tool['parameters']['required'].append(param_name)

                # Extract and resolve requestBody if available
                request_body = operation.get('requestBody')
                if request_body:
                    content = request_body.get('content', {})
                    json_schema = content.get('application/json', {}).get('schema')
                    if json_schema:
                        resolved_schema = resolve_schema(json_schema, openapi_spec.get('components', {}), budget=budget)

                        if resolved_schema.get('properties'):
                            tool['parameters']['properties'].update(resolved_schema['properties'])
                            if 'required' in resolved_schema:
                                tool['parameters']['required'] = list(
                                    dict.fromkeys(tool['parameters']['required'] + resolved_schema['required'])
                                )
                        elif resolved_schema.get('type') == 'array':
                            tool['parameters'] = resolved_schema  # special case for array

                tool_payload.append(tool)

    return tool_payload


TOOL_SERVERS_RETRY_COOLDOWN_SECONDS = 30


def _has_enabled_openapi_tool_servers(connections: list[dict[str, Any]]) -> bool:
    return any(
        connection.get('config', {}).get('enable') and connection.get('type', 'openapi') == 'openapi'
        for connection in connections
    )


async def set_tool_servers(request: Request):
    if not ENABLE_TOOL_SERVERS:
        return []

    connections = await Config.get('tool_server.connections', []) or []
    has_enabled_openapi = _has_enabled_openapi_tool_servers(connections)

    try:
        request.app.state.TOOL_SERVERS = await get_tool_servers_data(connections)
    except Exception as e:
        log.error(f'Error fetching tool server data: {e}')
        request.app.state.TOOL_SERVERS = getattr(request.app.state, 'TOOL_SERVERS', None) or []

    # Short negative-cache cooldown so offline OpenAPI servers do not stall every request.
    is_negative_cache = not request.app.state.TOOL_SERVERS and has_enabled_openapi
    request.app.state.TOOL_SERVERS_RETRY_AFTER = (
        time.monotonic() + TOOL_SERVERS_RETRY_COOLDOWN_SECONDS if is_negative_cache else None
    )

    try:
        if request.app.state.redis is not None:
            redis_kwargs = {'ex': TOOL_SERVERS_RETRY_COOLDOWN_SECONDS} if is_negative_cache else {}
            await request.app.state.redis.set(
                f'{REDIS_KEY_PREFIX}:tool_servers',
                JSONCodec.dumps(request.app.state.TOOL_SERVERS),
                **redis_kwargs,
            )
    except Exception as e:
        log.error(f'Error caching tool_servers to Redis: {e}')

    return request.app.state.TOOL_SERVERS


async def get_tool_servers(request: Request):
    if not ENABLE_TOOL_SERVERS:
        return []

    try:
        tool_servers = None
        use_memory_cache = request.app.state.redis is None
        if request.app.state.redis is not None:
            data = None
            try:
                data = await request.app.state.redis.get(f'{REDIS_KEY_PREFIX}:tool_servers')
                if data is not None:
                    tool_servers = JSONCodec.loads(data)
                    request.app.state.TOOL_SERVERS = tool_servers
            except Exception as e:
                log.error(f'Error fetching tool_servers from Redis: {e}')
                # Rebuild a value that fails to parse, so Redis gets a fresh copy.
                use_memory_cache = data is None

        cached_tool_servers = getattr(request.app.state, 'TOOL_SERVERS', None)
        if use_memory_cache and cached_tool_servers is not None:
            retry_after = getattr(request.app.state, 'TOOL_SERVERS_RETRY_AFTER', None)
            if retry_after is None or time.monotonic() < retry_after:
                tool_servers = cached_tool_servers

        if tool_servers is None:
            tool_servers = await set_tool_servers(request)

        return tool_servers
    except Exception as e:
        log.error(f'Failed to load tool servers, skipping: {e}')
        return getattr(request.app.state, 'TOOL_SERVERS', None) or []


async def get_machine_cwd(
    base_url: str,
    headers: dict,
    cookies: dict | None = None,
    service: str = 'open_terminal',
) -> str | None:
    """Fetch the current working directory from a terminal server."""
    try:
        cwd_url = f'{base_url.rstrip("/")}/files/cwd'
        async with get_machine_client(
            base_url,
            headers.get('X-User-Id'),
            service=service,
            timeout=aiohttp.ClientTimeout(total=5),
            trust_env=True,
        ) as session:
            async with session.get(
                cwd_url, headers=headers, cookies=cookies or {}, ssl=AIOHTTP_CLIENT_SESSION_SSL
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return data.get('cwd')
    except Exception as e:
        log.debug('Failed to fetch terminal CWD: %s', e)
    return None


async def get_machine_system_prompt(
    base_url: str,
    headers: dict,
    cookies: dict | None = None,
    service: str = 'open_terminal',
) -> str | None:
    """Fetch the system prompt from a terminal server.

    Checks ``/api/config`` for the ``system`` feature flag first;
    only fetches ``/system`` if the flag is present.  Returns *None*
    silently when the server doesn't support the endpoint.
    """
    base = base_url.rstrip('/')
    try:
        async with get_machine_client(
            base_url,
            headers.get('X-User-Id'),
            service=service,
            timeout=aiohttp.ClientTimeout(total=3),
            trust_env=True,
        ) as session:
            # 1. Check feature flag
            async with session.get(
                f'{base}/api/config', headers=headers, cookies=cookies or {}, ssl=AIOHTTP_CLIENT_SESSION_SSL
            ) as resp:
                if resp.status != 200:
                    return None
                config = await resp.json()
                if not config.get('features', {}).get('system'):
                    return None

            # 2. Fetch system prompt
            async with session.get(
                f'{base}/system', headers=headers, cookies=cookies or {}, ssl=AIOHTTP_CLIENT_SESSION_SSL
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return data.get('prompt')
    except Exception as e:
        log.debug('Failed to fetch terminal system prompt: %s', e)
    return None


async def set_machines(request: Request):
    """Load and cache OpenAPI specs from all machine connections."""
    if not ENABLE_TOOL_SERVERS:
        return []

    connections = await Config.get('machines.connections', []) or []

    # Build server configs compatible with get_tool_servers_data
    # Machine connections store id/name at top level; translate to info dict
    server_configs = []
    for connection in connections:
        if not connection.get('url') or connection.get('server_type') == 'orchestrator':
            continue

        enabled = connection.get('enabled', True)

        base_url = get_machine_url(connection)

        # Spec discovery has no user, so Session connections use the orchestrator key
        auth_type = connection.get('auth_type', 'bearer')
        if auth_type == 'session':
            auth_type = 'bearer'

        server_configs.append(
            {
                'url': base_url,
                'key': normalize_bearer_token(connection.get('key', '')),
                'auth_type': auth_type,
                'path': connection.get('path', '/openapi.json'),
                'spec_type': 'url',
                # get_tool_servers_data reads config.enable to filter active servers
                'config': {'enable': enabled},
                'info': {
                    'id': connection.get('id', ''),
                    'name': connection.get('name', ''),
                },
            }
        )

    request.app.state.MACHINES = await get_tool_servers_data(server_configs)

    # Fetch system prompts concurrently (runs at cache time, not per-request)
    connections_by_id = {c.get('id'): c for c in connections if c.get('id')}

    async def _fetch_system_prompt(server):
        connection = connections_by_id.get(server.get('id'))
        if not connection:
            return
        headers = {}
        if connection.get('auth_type', 'bearer') == 'bearer':
            headers.update(bearer_auth_header(await resolve_secret(connection.get('key', ''))))
        prompt = await get_machine_system_prompt(server['url'], headers)
        if prompt:
            server['system_prompt'] = prompt

    await asyncio.gather(
        *[_fetch_system_prompt(s) for s in request.app.state.MACHINES],
        return_exceptions=True,
    )

    if request.app.state.redis is not None:
        await request.app.state.redis.set(f'{REDIS_KEY_PREFIX}:machines', JSONCodec.dumps(request.app.state.MACHINES))

    return request.app.state.MACHINES


async def get_machines(request: Request):
    """Return cached terminal server specs, loading if needed."""
    if not ENABLE_TOOL_SERVERS:
        return []

    machines = None
    if request.app.state.redis is not None:
        try:
            data = await request.app.state.redis.get(f'{REDIS_KEY_PREFIX}:machines')
            if data is not None:
                machines = JSONCodec.loads(data)
                connections = await Config.get('machines.connections', []) or []
                if machines or not any(
                    connection.get('url') and connection.get('enabled', True) for connection in connections
                ):
                    request.app.state.MACHINES = machines
                else:
                    machines = None
        except Exception as e:
            log.error(f'Error fetching machines from Redis: {e}')
    elif request.app.state.MACHINES:
        machines = request.app.state.MACHINES

    if machines is None:
        machines = await set_machines(request)

    return machines


# Machine tools whose session the user can watch in a tab beside the chat.
MACHINE_TAB_TOOLS = {'manage_browser': 'browser', 'manage_terminal': 'terminal', 'manage_desktop': 'desktop'}


async def get_machine_tools(
    request: Request,
    machine_id: str,
    user: UserModel,
    extra_params: dict,
) -> dict[str, dict] | tuple[dict[str, dict], str | None]:
    """Resolve tools for a terminal server identified by machine_id.

    - Finds the connection in machines.connections
    - Checks access_grants
    - Loads specs from cache
    - Builds callables that route through the terminal proxy
    """
    if not ENABLE_TOOL_SERVERS:
        return {}

    from open_webui.utils.machines import (
        find_machine_connection,
        machine_headers,
        needs_content_extraction,
        parse_machine_document,
    )

    connection = await find_machine_connection(user, machine_id, extra_params.get('__metadata__', {}), request=request)
    if connection is None:
        # The lookup skips disabled machines. Say so only to users who could otherwise use it.
        connections = await Config.get('machines.connections', []) or []
        configured = next((c for c in connections if c.get('id') == machine_id), None)
        if configured and not configured.get('enabled', True) and await has_connection_access(user, configured):
            raise RuntimeError(f"Machine '{configured.get('name') or machine_id}' is disabled")
        raise RuntimeError(f"Machine '{machine_id}' not found")

    user_group_ids = {group.id for group in await Groups.get_groups_by_member_id(user.id, include_inherited=True)}
    if not await has_connection_access(user, connection, user_group_ids):
        raise RuntimeError(f'Access denied to machine {machine_id}')

    # Find the cached spec data for this machine
    if connection.get('template_id'):
        url = get_machine_url(connection)
        discovery_headers = {
            **bearer_auth_header(await resolve_secret(connection['key'])),
            **machine_headers(connection),
        }
        openapi = await get_tool_server_data(url + '/openapi.json', discovery_headers)
        server_data = {
            'id': machine_id,
            'url': url,
            'openapi': openapi,
            'specs': convert_openapi_to_tool_payload(openapi),
        }
    elif connection.get('owner_id') == user.id:
        url = connection['url']
        service = connection.get('service', 'open_terminal')
        openapi = await get_tool_server_data(url + '/openapi.json', {'X-User-Id': user.id}, service=service)
        server_data = {
            'id': machine_id,
            'url': url,
            'openapi': openapi,
            'specs': convert_openapi_to_tool_payload(openapi),
            'service': service,
        }
    else:
        machines = await get_machines(request)
        server_data = next((server for server in machines if server.get('id') == machine_id), None)
    if server_data is None:
        raise RuntimeError(f"Machine '{machine_id}' is unavailable")

    specs = server_data.get('specs', [])
    if not specs:
        raise RuntimeError(f"Machine '{machine_id}' has no available tools")

    # Build auth headers
    auth_type = connection.get('auth_type', 'bearer')
    cookies = getattr(request, 'cookies', {}) if connection.get('forward_cookies', False) else {}
    headers = {'Content-Type': 'application/json', 'X-User-Id': user.id}

    if auth_type == 'bearer':
        headers.update(bearer_auth_header(await resolve_secret(connection.get('key', ''))))
    elif auth_type == 'session':
        headers.update(bearer_auth_header(request.state.token.credentials))
    elif auth_type == 'system_oauth':
        oauth_token = extra_params.get('__oauth_token__', None)
        if oauth_token:
            headers.update(bearer_auth_header(oauth_token.get('access_token', '')))
    # auth_type == "none": no Authorization header

    # Use chat_id as the per-session key for cwd tracking
    metadata = extra_params.get('__metadata__', {})
    session_id = metadata.get('chat_id')
    if session_id:
        headers['X-Session-Id'] = session_id
    # Like background sub-agents: a channel can't be continued later, and automation and sub-agent runs end with
    # their reply.
    background = is_saved_chat_id(session_id) and not metadata.get('automation_id') and not metadata.get('internal')

    headers.update(machine_headers(connection))
    # Commands the model runs reach Open WebUI back through the machine's tunnel, with `owui`.
    from open_webui.utils.machines.tunnel import get_tunnel

    await get_tunnel(request, user, {**metadata, 'machine_id': machine_id})

    # Fetch live with the user's credentials so prompt changes apply without a restart
    connection_config = connection.get('config') or {}
    machine_cwd = None
    if connection_config.get('working_directory_context', True):
        service = server_data.get('service', 'open_terminal')
        machine_cwd, system_prompt = await asyncio.gather(
            get_machine_cwd(server_data['url'], headers, cookies, service),
            get_machine_system_prompt(server_data['url'], headers, cookies, service),
        )
    else:
        system_prompt = await get_machine_system_prompt(
            server_data['url'], headers, cookies, server_data.get('service', 'open_terminal')
        )
    if not system_prompt:
        system_prompt = server_data.get('system_prompt')

    tools_dict = {}
    for spec in specs:
        function_name = spec['name']
        # The user's own shells stay out of automation and sub-agent runs, which have run_command.
        if function_name == 'manage_terminal' and (metadata.get('automation_id') or metadata.get('internal')):
            continue
        tool_spec = clean_openai_tool_schema(
            get_builtin_tool_spec(display_file) if function_name == 'display_file' else spec
        )

        if function_name == 'run_command' and machine_cwd:
            tool_spec['description'] = (
                tool_spec.get('description', '') + f'\n\nThe current working directory is: {machine_cwd}'
            )
        if function_name == 'run_command' and background:
            tool_spec['description'] = (
                tool_spec.get('description', '')
                + '\n\nA command still running when the call returns keeps running, and its result starts your '
                'next reply when it exits.'
            )
        if function_name in MACHINE_TAB_TOOLS:
            tool_spec['parameters']['properties']['open'] = {
                'type': 'boolean',
                'description': (
                    'Show it in a tab beside the chat. '
                    + (
                        'Set it when the user asks to see the desktop.'
                        if function_name == 'manage_desktop'
                        else 'create shows it unless this is false; view and update show it only when true.'
                    )
                ),
            }

        async def make_tool_function(fn_name, srv_data, hdrs, cks):
            async def tool_function(**kwargs):
                call_headers = dict(hdrs)
                current = connection
                if connection.get('template_id'):
                    current = await find_machine_connection(
                        user, machine_id, {**metadata, 'scope': connection.get('scope')}, request=request
                    )
                    if current is None:
                        raise HTTPException(403, 'Machine access revoked')
                    call_headers.update(machine_headers(current))
                params = dict(kwargs)
                if fn_name == 'display_file':
                    params.pop('page', None)
                open_tab = params.pop('open', None) if fn_name in MACHINE_TAB_TOOLS else False
                if open_tab is None:
                    open_tab = params.get('method') == 'create'
                path = params.get('path') or ''
                if (
                    fn_name == 'read_file'
                    and connection_config.get('content_extraction')
                    and connection_config.get('open_webui_access', False)
                    and needs_content_extraction(path)
                ):
                    if not posixpath.isabs(path) and not ntpath.isabs(path):
                        cwd = await get_machine_cwd(
                            srv_data['url'], call_headers, cks, srv_data.get('service', 'open_terminal')
                        )
                        path = (ntpath if ntpath.splitdrive(cwd)[0] else posixpath).join(cwd, path) if cwd else ''
                    content = None
                    try:
                        if path:
                            content = await parse_machine_document(
                                request, user, {**metadata, 'machine_id': machine_id}, path
                            )
                    except Exception:
                        # The machine reads it itself, as it does with the setting off.
                        log.warning('Could not read %s with the Content Extraction Engine', path, exc_info=True)
                    if content is not None:
                        lines = content.splitlines(keepends=True)
                        start = params.get('start_line') or 1
                        return {
                            'path': path,
                            'content': ''.join(lines[start - 1 : params.get('end_line')]),
                            'total_lines': len(lines),
                        }
                result = await execute_tool_server(
                    url=srv_data['url'],
                    headers=call_headers,
                    cookies=cks,
                    name=fn_name,
                    params=params,
                    server_data=srv_data,
                )
                process = result[0] if isinstance(result, tuple) else result
                if (
                    fn_name == 'run_command'
                    and background
                    and isinstance(process, dict)
                    and process.get('status') == 'running'
                ):
                    from open_webui.utils.subagents import watch_process

                    await watch_process(request, user, metadata, current, process)
                    process['note'] = (
                        'Still running. Its result starts your next reply when it exits. Do only other work, then '
                        'end this reply with one line on what is running. Do not poll it with get_process_status '
                        'or set a timer for it.'
                    )
                # A desktop is one per machine and its tools return a picture, so only an error is a dict.
                session = process if isinstance(process, dict) else {}
                emitter = extra_params.get('__event_emitter__')
                if (
                    open_tab
                    and emitter
                    and (session.get('session_id') or (fn_name == 'manage_desktop' and 'error' not in session))
                ):
                    await emitter(
                        {
                            'type': 'chat:tab:open',
                            'data': {
                                'kind': MACHINE_TAB_TOOLS[fn_name],
                                'machine_id': machine_id,
                                'session_id': session.get('session_id'),
                                'url': session.get('url'),
                            },
                        }
                    )
                return result

            return tool_function

        tool_function = await make_tool_function(function_name, server_data, headers, cookies)
        callable = await get_async_tool_function_and_apply_extra_params(tool_function, {})

        tools_dict[function_name] = {
            'tool_id': f'machine:{machine_id}',
            'callable': callable,
            'spec': tool_spec,
            'type': 'terminal',
            'user_shell_tools': connection_config.get('user_shell_tools', 'auto'),
        }

    return tools_dict, system_prompt


class _ToolServerSpecLoader(yaml.SafeLoader):
    def flatten_mapping(self, node: yaml.MappingNode, _seen: set[int] | None = None) -> None:
        seen = set() if _seen is None else _seen
        if id(node) in seen:
            raise ValueError('Tool server spec is too large')
        seen.add(id(node))
        size = len(node.value)
        for key, value in node.value:
            if key.tag != 'tag:yaml.org,2002:merge':
                continue
            for part in value.value if isinstance(value, yaml.SequenceNode) else [value]:
                if isinstance(part, yaml.MappingNode):
                    self.flatten_mapping(part, seen)
                    size += len(part.value)
                    if size > 10_000:
                        raise ValueError('Tool server spec is too large')
        seen.discard(id(node))
        super().flatten_mapping(node)


def _check_expanded_size(obj: Any, limit: int = MAX_TOOL_SERVER_SPEC_BYTES) -> None:
    sizes: dict[int, int] = {}
    stack = [(obj, False)]
    visiting: set[int] = set()
    while stack:
        current, expanded = stack.pop()
        obj_id = id(current)
        if obj_id in sizes:
            continue
        if isinstance(current, dict):
            children = [child for pair in current.items() for child in pair]
        elif isinstance(current, (list, tuple, set)):
            children = list(current)
        else:
            sizes[obj_id] = len(current.encode('utf-8')) if isinstance(current, str) else len(str(current))
            continue
        if not expanded:
            if obj_id in visiting:
                continue
            visiting.add(obj_id)
            stack.append((current, True))
            stack.extend((child, False) for child in children if id(child) not in sizes and id(child) not in visiting)
        else:
            visiting.discard(obj_id)
            total = min(64 + sum(sizes.get(id(child), 0) for child in children), limit + 1)
            if total > limit:
                raise ValueError('Tool server spec is too large')
            sizes[obj_id] = total


async def get_tool_server_data(
    url: str, headers: dict | None, service: str = 'open_terminal', user_id: str | None = None
) -> dict[str, Any]:
    if not ENABLE_TOOL_SERVERS:
        raise RuntimeError('Tool servers are disabled')

    _headers = {
        'Accept': 'application/json',
        'Content-Type': 'application/json',
    }

    if headers:
        _headers.update(headers)

    error = None
    try:
        timeout = aiohttp.ClientTimeout(total=AIOHTTP_CLIENT_TIMEOUT_TOOL_SERVER_DATA)
        async with get_machine_client(
            url, user_id or _headers.get('X-User-Id'), service=service, timeout=timeout, trust_env=True
        ) as session:
            async with session.get(url, headers=_headers, ssl=AIOHTTP_CLIENT_SESSION_TOOL_SERVER_SSL) as response:
                raw = bytearray()
                async for chunk in response.content.iter_chunked(64 * 1024):
                    if len(raw) + len(chunk) > MAX_TOOL_SERVER_SPEC_BYTES:
                        raise ValueError('Tool server spec is too large')
                    raw.extend(chunk)
                text_content = raw.decode(getattr(response, 'charset', None) or 'utf-8', errors='replace')
                if response.status != 200:
                    raise Exception(JSONCodec.loads(text_content))

                # Check if URL ends with .yaml or .yml to determine format
                if url.lower().endswith(('.yaml', '.yml')):
                    res = await asyncio.to_thread(yaml.load, text_content, Loader=_ToolServerSpecLoader)
                    await asyncio.to_thread(_check_expanded_size, res)
                else:
                    try:
                        res = await asyncio.to_thread(JSONCodec.loads, text_content)
                    except JSONCodec.JSONDecodeError:
                        # Fall back to YAML for non-.yml URLs that aren't valid JSON
                        res = await asyncio.to_thread(yaml.load, text_content, Loader=_ToolServerSpecLoader)
                        await asyncio.to_thread(_check_expanded_size, res)

    except (aiohttp.ClientConnectionError, TimeoutError) as err:
        error = str(err) or type(err).__name__
        log.error(f'Could not fetch tool server spec from {url}: {error}')
        raise Exception(error)
    except Exception as err:
        log.exception(f'Could not fetch tool server spec from {url}')
        if isinstance(err, dict) and 'detail' in err:
            error = err['detail']
        else:
            error = str(err)
        raise Exception(error)

    log.debug('Fetched data: %s', res)
    return res


async def get_tether_tool_servers(user, type='openapi') -> list[dict]:
    """Personal tool servers, scoped to the requesting user and device."""
    if not ENABLE_TOOL_SERVERS:
        return []
    return [
        {
            'id': f'{presence["connection_id"]}:{item["service"]}',
            'name': f'{presence["name"]} · {item["name"]}',
            'url': f'tether://{presence["connection_id"]}',
            'service': item['service'],
            'device_id': presence['connection_id'],
            'transport': item.get('transport'),
        }
        for presence, item in await get_tether_connections(user.id, type)
    ]


async def get_tether_tool_server(user, server_id: str) -> tuple[dict, dict] | None:
    """Spec data and connection for a tool server the user added in Tether. Tether adds the key."""
    server = next((s for s in await get_tether_tool_servers(user) if s['id'] == server_id), None)
    if server is None:
        return None
    grant = {'principal_type': 'user', 'principal_id': user.id, 'permission': 'read'}
    connection = {
        'url': server['url'],
        'path': 'openapi.json',
        'auth_type': 'none',
        'info': {'id': server_id, 'name': server['name']},
        'service': server['service'],
        'user_id': user.id,
        'config': {'enable': True, 'access_grants': [grant]},
    }
    data = await get_tool_servers_data([connection])
    return (data[0], connection) if data else None


async def get_tool_servers_data(servers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # Prepare list of enabled servers along with their original index

    if not ENABLE_TOOL_SERVERS:
        return []

    tasks = []
    server_entries = []
    for idx, server in enumerate(servers):
        if server.get('config', {}).get('enable') and server.get('type', 'openapi') == 'openapi':
            info = server.get('info', {})

            auth_type = server.get('auth_type', 'bearer')
            token = None

            if auth_type == 'bearer':
                try:
                    token = await resolve_secret(server.get('key', ''))
                except SecretError as e:
                    # Leave this server out instead of failing the others.
                    log.error('Skipping tool server %s: %s', info.get('id') or idx, e.reason)
                    continue
            elif auth_type == 'none':
                # No authentication
                pass

            id = info.get('id')
            if not id:
                id = str(idx)

            server_url = server.get('url')
            spec_type = server.get('spec_type', 'url')

            # Create async tasks to fetch data
            task = None
            if spec_type == 'url':
                # Path (to OpenAPI spec URL) can be either a full URL or a path to append to the base URL
                openapi_path = server.get('path', 'openapi.json')
                spec_url = get_tool_server_url(server_url, openapi_path)
                # Fetch from URL
                task = get_tool_server_data(
                    spec_url,
                    {'Authorization': f'Bearer {token}'} if token else None,
                    service=server.get('service', 'open_terminal'),
                    user_id=server.get('user_id'),
                )
            elif spec_type == 'json' and server.get('spec', ''):
                # Use provided JSON spec
                spec_json = None
                try:
                    spec_json = JSONCodec.loads(server.get('spec', ''))
                except Exception as e:
                    log.error(f'Error parsing JSON spec for tool server {id}: {e}')

                if spec_json:
                    task = asyncio.sleep(
                        0,
                        result=spec_json,
                    )

            if task:
                tasks.append(task)
                server_entries.append((id, idx, server, server_url, info, token))

    # Execute tasks concurrently
    responses = await asyncio.gather(*tasks, return_exceptions=True)

    # Build final results with index and server metadata
    results = []
    for (id, idx, server, url, info, _), response in zip(server_entries, responses):
        if isinstance(response, Exception):
            log.error(f'Failed to connect to {url} OpenAPI tool server')
            continue

        # Guard against invalid or non-OpenAPI specs (e.g., MCP-style configs)
        if not isinstance(response, dict) or 'paths' not in response:
            log.warning(f"Invalid OpenAPI spec from {url}: missing 'paths'")
            continue

        try:
            specs = await asyncio.to_thread(convert_openapi_to_tool_payload, response)
        except Exception as e:
            log.error('Failed to convert OpenAPI spec from %s: %s', url, e)
            continue

        response = {
            'openapi': response,
            'info': response.get('info', {}),
            'specs': specs,
        }

        openapi_data = response.get('openapi', {})
        if info and isinstance(openapi_data, dict):
            openapi_data['info'] = openapi_data.get('info', {})

            if info.get('name'):
                openapi_data['info']['title'] = info['name']

            if 'description' in info:
                openapi_data['info']['description'] = info.get('description', '')

        results.append(
            {
                'id': str(id),
                'idx': idx,
                'url': (server.get('url') or '').rstrip('/'),
                'openapi': openapi_data,
                'info': response.get('info'),
                'specs': response.get('specs'),
                # A tool server the user added in Tether is reached through it.
                **({'service': server['service'], 'user_id': server.get('user_id')} if server.get('service') else {}),
            }
        )

    return results


async def execute_tool_server(
    url: str,
    headers: dict[str, str],
    cookies: dict[str, str],
    name: str,
    params: dict[str, Any],
    server_data: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any | None]]:
    if not ENABLE_TOOL_SERVERS:
        raise RuntimeError('Tool servers are disabled')

    error = None
    try:
        openapi = server_data.get('openapi', {})
        paths = openapi.get('paths', {})

        matching_route = None
        for route_path, methods in paths.items():
            if not isinstance(methods, dict):
                continue
            for http_method, operation in methods.items():
                if http_method not in OPENAPI_HTTP_METHODS:
                    continue
                if isinstance(operation, dict) and operation.get('operationId') == name:
                    matching_route = (route_path, methods)
                    break
            if matching_route:
                break

        if not matching_route:
            raise Exception(f'No matching route found for operationId: {name}')

        route_path, methods = matching_route

        method_entry = None
        for http_method, operation in methods.items():
            if http_method not in OPENAPI_HTTP_METHODS:
                continue
            if not isinstance(operation, dict):
                continue
            if operation.get('operationId') == name:
                method_entry = (http_method.lower(), operation)
                break

        if not method_entry:
            raise Exception(f'No matching method found for operationId: {name}')

        http_method, operation = method_entry

        path_params = {}
        query_params = {}
        body_params = {}
        declared_param_names = set()

        # Merge path-level and operation-level parameters for execution.
        path_level_params = methods.get('parameters', [])
        if not isinstance(path_level_params, list):
            path_level_params = []
        op_params = operation.get('parameters', [])
        if not isinstance(op_params, list):
            op_params = []
        merged_params = {}
        for param in path_level_params:
            if isinstance(param, dict) and param.get('name'):
                merged_params[(param['name'], param.get('in', ''))] = param
        for param in op_params:
            if isinstance(param, dict) and param.get('name'):
                merged_params[(param['name'], param.get('in', ''))] = param

        for param in merged_params.values():
            param_name = param.get('name')
            if not param_name:
                continue
            declared_param_names.add(param_name)
            param_in = param.get('in')
            if param_name in params:
                if param_in == 'path':
                    path_params[param_name] = params[param_name]
                if param_in == 'query':
                    value = params[param_name]
                    # Skip empty values for optional params (LLMs sometimes
                    # pass "" instead of omitting optional parameters).
                    if value is None or (value == '' and not param.get('required')):
                        continue
                    query_params[param_name] = value

        final_url = f'{url.rstrip("/")}{route_path}'
        for key, value in path_params.items():
            final_url = final_url.replace(f'{{{key}}}', quote(str(value), safe=''))

        if query_params:
            final_url = f'{final_url}?{urlencode(query_params, doseq=True)}'

        request_body_content = operation.get('requestBody', {}).get('content')
        if request_body_content and params:
            json_schema = request_body_content.get('application/json', {}).get('schema')
            resolved_body_schema = resolve_schema(json_schema, openapi.get('components', {}))
            is_composed_schema = any(keyword in resolved_body_schema for keyword in ('allOf', 'anyOf', 'oneOf'))
            body_properties = {} if is_composed_schema else (resolved_body_schema.get('properties') or {})
            # Strict servers reject declared parameters in the body, unless the body schema declares them too.
            if body_properties:
                body_params = {k: v for k, v in params.items() if k in body_properties or k not in declared_param_names}
            else:
                body_params = params

        async with get_machine_client(
            url,
            server_data.get('user_id') or (headers or {}).get('X-User-Id'),
            service=server_data.get('service', 'open_terminal'),
            trust_env=True,
            timeout=aiohttp.ClientTimeout(total=AIOHTTP_CLIENT_TIMEOUT_TOOL_SERVER),
        ) as session:
            request_method = getattr(session, http_method.lower())

            if http_method in ['post', 'put', 'patch', 'delete']:
                async with request_method(
                    final_url,
                    json=body_params,
                    headers=headers,
                    cookies=cookies,
                    ssl=AIOHTTP_CLIENT_SESSION_TOOL_SERVER_SSL,
                    allow_redirects=AIOHTTP_CLIENT_ALLOW_REDIRECTS,
                ) as response:
                    if response.status >= 400:
                        text = await response.text()
                        raise Exception(f'HTTP error {response.status}: {text}')

                    try:
                        response_data = await response.json()
                    except Exception:
                        content_type = response.headers.get('Content-Type', '').split(';')[0].strip()
                        if content_type.startswith('text/') or not content_type:
                            response_data = await response.text()
                        else:
                            raw = await response.read()
                            b64 = base64.b64encode(raw).decode()
                            response_data = f'data:{content_type};base64,{b64}'

                    response_headers = response.headers
                    return (response_data, response_headers)
            else:
                async with request_method(
                    final_url,
                    headers=headers,
                    cookies=cookies,
                    ssl=AIOHTTP_CLIENT_SESSION_TOOL_SERVER_SSL,
                    allow_redirects=AIOHTTP_CLIENT_ALLOW_REDIRECTS,
                ) as response:
                    if response.status >= 400:
                        text = await response.text()
                        raise Exception(f'HTTP error {response.status}: {text}')

                    try:
                        response_data = await response.json()
                    except Exception:
                        content_type = response.headers.get('Content-Type', '').split(';')[0].strip()
                        if content_type.startswith('text/') or not content_type:
                            response_data = await response.text()
                        else:
                            raw = await response.read()
                            b64 = base64.b64encode(raw).decode()
                            response_data = f'data:{content_type};base64,{b64}'

                    response_headers = response.headers
                    return (response_data, response_headers)

    except RelayInterrupted as err:
        result = err.result()
        if err.disconnected:
            result['code'] = 'tether_unavailable'
        return (result, None)
    except Exception as err:
        error = str(err) or type(err).__name__
        log.warning(f'API Request Error: {error}')
        if isinstance(err, HTTPException) and err.status_code == 503 and url.startswith('tether://'):
            return ({'error': error, 'code': 'tether_unavailable', 'retryable': False}, None)
        return ({'error': error}, None)


def get_tool_server_url(url: str | None, path: str) -> str:
    """
    Build the full URL for a tool server, given a base url and a path.
    """
    if '://' in path:
        # If it contains "://", it's a full URL
        return path
    if url:
        url = url.rstrip('/')
    if not path.startswith('/'):
        # Ensure the path starts with a slash
        path = f'/{path}'
    return f'{url}{path}'
