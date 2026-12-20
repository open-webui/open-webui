"""Open WebUI's tools as MCP servers, over Streamable HTTP.

`/api/v1/mcp` is one server with every tool a chat would get: the built-in tools the user and model allow,
plus workspace tools, OpenAPI tool servers and MCP connectors, named as chats name them. With `?turn=`, it
serves the tools of that running agent turn (utils/agents/runner.py) in its chat, with its machine's Browser,
Terminal and Desktop tabs. Without it, the built-ins that need no chat and every MCP connector the user can
use. `/api/v1/mcp/{server_id}` serves one connector under its own tool names.

Agents on a machine reach both through the machine's tunnel (utils/machines/tunnel.py). Both are stateless:
every message builds the tools, answers and disconnects, and replies are plain JSON.
"""

import asyncio
import json
import logging
import re
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from mcp.types import LATEST_PROTOCOL_VERSION
from mcp.types.version import SUPPORTED_PROTOCOL_VERSIONS

from open_webui.env import VERSION
from open_webui.models.config import Config
from open_webui.socket.main import get_event_call, get_event_emitter
from open_webui.utils.auth import get_verified_user
from open_webui.utils.oauth import get_system_oauth_token
from open_webui.utils.tools import (
    MACHINE_TAB_TOOLS,
    connect_mcp_server,
    get_builtin_tools,
    get_machine_tools,
    get_tools,
)

log = logging.getLogger(__name__)

router = APIRouter()

# Agents already have these, or they only work inside a chat's own turn loop.
AGENT_TOOLS = {
    'ask_user',
    'execute_code',
    'run_program',
    'display_file',
    'write_todos',
    'timer',
    'view_skill',
    'read_skill_file',
    'grep_skill_files',
}

# Turn id -> what a running agent turn shares with its tools (utils/agents/runner.py).
turns = {}


def tool_name(server_id, name):
    # As chats name a connector's tools (utils/middleware.py).
    return re.sub(r'[^a-zA-Z0-9_-]', '_', f'{server_id}_{name}')


def unavailable(server_id, result):
    if isinstance(result, HTTPException) and result.status_code == 401:
        return f'Sign in to {server_id} in Open WebUI first, then try again.'
    if result is None:
        return f'{server_id} is not an MCP connector you can use.'
    return f'{server_id} is unavailable: {result}'


async def connect(request, server_id, user):
    try:
        return await connect_mcp_server(request, server_id, user, {})
    except Exception as e:
        return e


async def read_message(request):
    """The JSON-RPC request to answer, or the response to send instead."""
    try:
        message = await request.json()
    except ValueError:
        return None, JSONResponse({'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Parse error'}})
    if not isinstance(message, dict):
        return None, Response(status_code=400)
    if not isinstance(message.get('method'), str) or 'id' not in message:
        # Notifications and replies to us need no answer.
        return None, Response(status_code=202)
    return message, None


def reply(message, result):
    return JSONResponse({'jsonrpc': '2.0', 'id': message['id'], 'result': result})


def error(message, code, text):
    return JSONResponse({'jsonrpc': '2.0', 'id': message['id'], 'error': {'code': code, 'message': text}})


def initialize(message):
    version = (message.get('params') or {}).get('protocolVersion')
    return reply(
        message,
        {
            'protocolVersion': version if version in SUPPORTED_PROTOCOL_VERSIONS else LATEST_PROTOCOL_VERSION,
            'capabilities': {'tools': {}},
            'serverInfo': {'name': 'open-webui', 'version': VERSION},
        },
    )


async def build_tools(request, user, turn):
    """The tools a chat would get, as a chat's tool dict, and the MCP clients to disconnect afterwards."""
    if turn:
        # The agent already asked the user before calling, so the call itself runs without another prompt.
        metadata = {
            **turn['metadata'],
            'params': {**(turn['metadata'].get('params') or {}), 'tool_approval_mode': 'full'},
        }
        model = turn['model']
        tool_ids = metadata.get('tool_ids') or []
        event_emitter = await get_event_emitter(metadata, update_db=False)
        event_call = await get_event_call(metadata)
    else:
        # Without a chat there is no Web Search toggle, so only the admin setting and user permission decide.
        metadata, model = {'features': {'web_search': True}}, {}
        tool_ids = [
            f'server:mcp:{connection["info"]["id"]}'
            for connection in await Config.get('tool_server.connections', [])
            if connection.get('type') == 'mcp' and (connection.get('info') or {}).get('id')
        ]

        async def event_emitter(*_):
            return None

        event_call = event_emitter

    extra_params = {
        '__event_emitter__': event_emitter,
        '__event_call__': event_call,
        '__user__': user.model_dump(),
        '__metadata__': metadata,
        '__oauth_token__': await get_system_oauth_token(request, user),
        '__request__': request,
        '__model__': model,
        '__chat_id__': metadata.get('chat_id'),
        '__message_id__': metadata.get('message_id'),
    }
    server_ids = [tool_id.removeprefix('server:mcp:') for tool_id in tool_ids if tool_id.startswith('server:mcp:')]
    other_ids = [tool_id for tool_id in tool_ids if not tool_id.startswith('server:mcp:')]

    tools = await get_tools(request, other_ids, user, extra_params) if other_ids else {}
    clients = []
    for server_id, result in zip(
        server_ids, await asyncio.gather(*(connect(request, server_id, user) for server_id in server_ids))
    ):
        if not isinstance(result, tuple):
            # One connector failing leaves the other tools usable, as in chats.
            log.warning(unavailable(server_id, result))
            continue
        client, specs = result
        clients.append(client)
        for spec in specs:

            def make_call(client, function_name):
                async def call(**kwargs):
                    return await client.call_tool(function_name, function_args=kwargs)

                return call

            name = tool_name(server_id, spec['name'])
            tools[name] = {
                'spec': {**spec, 'name': name},
                'callable': make_call(client, spec['name']),
                'type': 'mcp',
                'client': client,
            }
    for name, tool in (await get_builtin_tools(request, extra_params, metadata.get('features') or {}, model)).items():
        if name not in tools and name not in AGENT_TOOLS:
            tools[name] = tool
    if metadata.get('machine_id'):
        # Agents have their own commands and file tools, but not the tabs the user shares with them.
        try:
            machine_tools = await get_machine_tools(request, metadata['machine_id'], user, extra_params)
            if machine_tools:
                tools.update({name: tool for name, tool in machine_tools[0].items() if name in MACHINE_TAB_TOOLS})
        except Exception as e:
            log.warning('Machine tools are unavailable: %s', e)
    return {**metadata, 'tools': tools}, extra_params, clients


@router.get('')
@router.get('/{server_id}')
async def open_stream(user=Depends(get_verified_user)):
    # A stateless server has nothing to push, which the spec answers with 405.
    return Response(status_code=405, headers={'Allow': 'POST'})


@router.post('')
async def handle_tools(request: Request, turn: str | None = None, user=Depends(get_verified_user)):
    message, response = await read_message(request)
    if response:
        return response
    method, params = message['method'], message.get('params') or {}
    if method == 'initialize':
        return initialize(message)
    if method == 'ping':
        return reply(message, {})
    if method not in ('tools/list', 'tools/call'):
        return error(message, -32601, f'Method not found: {method}')

    context = turns.get(turn) if turn else None
    if turn and (context is None or context['user_id'] != user.id):
        return error(message, -32001, 'This agent turn has ended.')
    metadata, extra_params, clients = await build_tools(request, user, context)
    try:
        tools = metadata['tools']
        if method == 'tools/list':
            return reply(
                message,
                {
                    'tools': [
                        {
                            'name': name,
                            'description': tool['spec'].get('description') or '',
                            'inputSchema': tool['spec'].get('parameters') or {'type': 'object', 'properties': {}},
                        }
                        for name, tool in tools.items()
                    ]
                },
            )
        from open_webui.utils.middleware import execute_tool_call, process_tool_result

        name = params.get('name') or ''
        if name not in tools:
            return error(message, -32602, f'Unknown tool: {name}')
        tool_call = {
            'call_id': f'call_{uuid4().hex[:24]}',
            'name': name,
            'arguments': json.dumps(params.get('arguments') or {}),
        }
        _, result, _, tool_type = await execute_tool_call(
            {'messages': []}, metadata, extra_params['__event_call__'], tool_call
        )
        result, files, _ = await process_tool_result(request, name, result, tool_type, metadata, user)
        images = [file['url'] for file in files if file['type'] == 'image' and (file['url'] or '').startswith('data:')]
        return reply(
            message,
            {
                'content': [
                    {'type': 'text', 'text': result if isinstance(result, str) else json.dumps(result)},
                    *(
                        {
                            'type': 'image',
                            'data': url.partition(',')[2],
                            'mimeType': url.removeprefix('data:').partition(';')[0],
                        }
                        for url in images
                    ),
                ],
                'isError': tool_call.get('status') == 'failed',
            },
        )
    finally:
        for client in clients:
            await client.disconnect()


@router.post('/{server_id}')
async def handle_server(request: Request, server_id: str, user=Depends(get_verified_user)):
    message, response = await read_message(request)
    if response:
        return response
    method, params = message['method'], message.get('params') or {}
    if method == 'initialize':
        return initialize(message)
    if method == 'ping':
        return reply(message, {})
    if method not in ('tools/list', 'tools/call'):
        return error(message, -32601, f'Method not found: {method}')

    result = await connect(request, server_id, user)
    if not isinstance(result, tuple):
        return error(message, -32001, unavailable(server_id, result))
    client, specs = result
    try:
        names = {spec['name'] for spec in specs}
        if method == 'tools/list':
            return reply(message, {'tools': [client.tool_definitions[name] for name in names]})
        if params.get('name') not in names:
            return error(message, -32602, f'Unknown tool: {params.get("name")}')
        try:
            return reply(message, await client.call_tool_raw(params['name'], params.get('arguments') or {}))
        except Exception as e:
            log.warning(f'MCP tool call through {server_id} failed: {e}')
            return reply(message, {'content': [{'type': 'text', 'text': str(e)}], 'isError': True})
    finally:
        await client.disconnect()
