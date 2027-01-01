import asyncio
import base64
import logging
import math
import ssl
from contextlib import AsyncExitStack
from functools import lru_cache
from typing import Optional
from urllib.parse import urlsplit

import httpx2
from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.validators import extend as extend_validator
from mcp import Client
from mcp.client import advertise
from mcp.client.streamable_http import streamable_http_client
from mcp.types import ElicitRequestFormParams, ElicitResult
from open_webui.env import (
    AIOHTTP_CLIENT_SESSION_TOOL_SERVER_SSL,
    AIOHTTP_CLIENT_TIMEOUT_TOOL_SERVER,
    MCP_INITIALIZE_TIMEOUT,
)
from open_webui.utils.json_codec import JSONCodec
from open_webui.utils.mcp.apps import (
    APP_MIME_TYPE,
    MAX_APP_BYTES,
    MCPAppResult,
    app_binding,
    ui_metadata,
    ui_resource_uri,
)
from open_webui.utils.tether import MAX_MESSAGE
from referencing import Registry

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _get_ssl_context() -> ssl.SSLContext:
    # Avoid reloading the system CA bundle on every httpx2 client.
    return httpx2.create_ssl_context(verify=AIOHTTP_CLIENT_SESSION_TOOL_SERVER_SSL)


def create_httpx_client(headers=None, auth=None):
    """Create the httpx2 AsyncClient that carries MCP traffic.

    Note: verify must be passed at construction time because httpx2
    configures the SSL context during __init__. AIOHTTP_CLIENT_SESSION_TOOL_SERVER_SSL
    may be True, False, or an ssl.SSLContext (when a custom CA bundle path is
    configured); verify= accepts all three.

    Redirects are not configured here: the MCP SDK follows same-origin
    redirects itself and ignores the client's follow_redirects setting.
    """
    return httpx2.AsyncClient(
        headers=headers,
        auth=auth,
        verify=_get_ssl_context(),
        # The SDK's transport defaults: reads stay open for long-lived SSE streams.
        timeout=httpx2.Timeout(30, read=300),
    )


class OAuthTokenAuth(httpx2.Auth):
    """Resolve current credentials per request and recover from a rejected token.

    On a 401, pick up a token another request already rotated in, or else force
    one refresh. A failed refresh drops the stored session so the user can sign in again.
    """

    requires_request_body = True

    def __init__(self, get_headers):
        self.get_headers = get_headers

    async def async_auth_flow(self, request):
        headers = httpx2.Headers(await self.get_headers())
        authorization = headers.get('Authorization')
        if not authorization:
            raise httpx2.RequestError('No OAuth access token available', request=request)
        request.headers.update(headers)
        response = yield request

        if response.status_code == 401:
            headers = httpx2.Headers(await self.get_headers())
            if headers.get('Authorization') == authorization:
                headers = httpx2.Headers(await self.get_headers(refresh=True))
            if headers.get('Authorization') and headers['Authorization'] != authorization:
                request.headers.update(headers)
                yield request


MAX_ELICITATION_SCHEMA_BYTES = 64 * 1024
_ElicitationValidator = extend_validator(
    Draft202012Validator,
    validators={
        key: (lambda *_args: ())
        for key in (
            '$ref',
            '$dynamicRef',
            'pattern',
            'patternProperties',
            'propertyNames',
            'additionalProperties',
            'unevaluatedProperties',
            'unevaluatedItems',
        )
    },
)


async def _skip_tool_result_validation(*_args, **_kwargs) -> None:
    return None


class MCPClient:
    def __init__(self, event_caller=None, server_name=''):
        self.client: Optional[Client] = None
        self.session_task: Optional[asyncio.Task] = None
        self.connect_kwargs: Optional[dict] = None
        self.event_caller = event_caller
        self.server_name = server_name
        self.instructions: Optional[str] = None
        self.tool_definitions: dict[str, dict] = {}

    async def elicit(self, context, params):
        try:
            if isinstance(params, ElicitRequestFormParams):
                if len(JSONCodec.dumps(params.requested_schema).encode('utf-8')) > MAX_ELICITATION_SCHEMA_BYTES:
                    log.warning('MCP elicitation schema too large for server %s', self.server_name)
                    return ElicitResult(action='cancel')
                Draft202012Validator.check_schema(params.requested_schema)
            else:
                url = urlsplit(params.url)
                if url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password:
                    return ElicitResult(action='cancel')

            response = await self.event_caller(
                {
                    'type': 'request:elicitation',
                    'data': {
                        **params.model_dump(
                            mode='json', by_alias=True, include={'mode', 'message', 'requested_schema', 'url'}
                        ),
                        'server_name': self.server_name,
                    },
                }
            )
            if not isinstance(response, dict) or response.get('action') not in ('accept', 'decline', 'cancel'):
                return ElicitResult(action='cancel')

            content = None
            if response['action'] == 'accept' and isinstance(params, ElicitRequestFormParams):
                content = response.get('content')
                # Never fetch server-supplied schema references or coerce user answers.
                _ElicitationValidator(
                    params.requested_schema, format_checker=FormatChecker(), registry=Registry()
                ).validate(content)
            return ElicitResult(action=response['action'], content=content)
        except Exception as e:
            log.warning('MCP elicitation failed: %s', type(e).__name__)
            return ElicitResult(action='cancel')

    async def connect(
        self,
        url: str,
        headers: Optional[dict] = None,
        auth: Optional[httpx2.Auth] = None,
        tether: Optional[dict] = None,
    ):
        self.connect_kwargs = {'url': url, 'headers': headers, 'auth': auth, 'tether': tether}
        # A failed request makes the SDK cancel the task that opened the session, so it gets its own task.
        connected = asyncio.get_running_loop().create_future()
        self.session_task = asyncio.create_task(self.run_session(url, headers, auth, connected, tether))
        try:
            await connected
        except BaseException:
            # Keep connect_kwargs so the next tool call can try again.
            await self.close_session()
            raise

    async def run_session(
        self,
        url: str,
        headers: Optional[dict],
        auth: Optional[httpx2.Auth],
        connected: asyncio.Future,
        tether: Optional[dict] = None,
    ) -> None:
        try:
            async with AsyncExitStack() as stack:
                if tether:
                    from open_webui.utils.mcp.tether import tether_transport

                    transport = tether_transport(**tether)
                else:
                    http_client = await stack.enter_async_context(create_httpx_client(headers=headers, auth=auth))
                    transport = streamable_http_client(url, http_client=http_client, max_sse_event_size=None)
                # mode='auto' (the default) probes server/discover for the stateless
                # 2026-07-28 protocol and falls back to the initialize handshake on
                # legacy servers. The read timeout bounds that handshake and every
                # later request that does not set its own; the SDK caps the probe itself.
                async with Client(
                    transport,
                    extensions=[advertise('io.modelcontextprotocol/ui', {'mimeTypes': ['text/html;profile=mcp-app']})],
                    read_timeout_seconds=MCP_INITIALIZE_TIMEOUT,
                    elicitation_callback=self.elicit if self.event_caller else None,
                ) as client:
                    client.session.validate_tool_result = _skip_tool_result_validation
                    self.client = client
                    self.instructions = client.instructions
                    connected.set_result(None)
                    await asyncio.sleep(math.inf)
        except Exception as e:
            if connected.done():
                log.exception("Lost connection to MCP server '%s'", self.server_name)
            else:
                connected.set_exception(e)
        finally:
            self.client = None
            if not connected.done():
                connected.set_exception(RuntimeError('MCP client failed to connect.'))

    async def list_tool_specs(self) -> list[dict]:
        if not self.client:
            raise RuntimeError('MCP client is not connected.')

        tools = []
        size = 0
        cursor = None
        while True:
            result = await self.client.list_tools(cursor=cursor)
            size += len(result.model_dump_json(by_alias=True, exclude_none=True).encode())
            if size > MAX_MESSAGE:
                raise ValueError('MCP tool list too large')
            tools.extend(result.tools)
            cursor = result.next_cursor
            if cursor is None:
                break

        tool_specs = []
        self.tool_definitions = {
            tool.name: tool.model_dump(mode='json', by_alias=True, exclude_none=True) for tool in tools
        }
        for tool in tools:
            if not tool_visible_to(self.tool_definitions[tool.name], 'model'):
                continue
            name = tool.name
            description = tool.description

            input_schema = tool.input_schema

            # TODO: handle output_schema if needed

            tool_specs.append({'name': name, 'description': description, 'parameters': input_schema})

        return tool_specs

    async def call_tool_raw(self, function_name: str, function_args: dict) -> dict:
        if not self.client and self.connect_kwargs:
            # The session ends for good when the server drops it, e.g. on a restart.
            await self.connect(**self.connect_kwargs)
        if not self.client:
            raise RuntimeError('MCP client is not connected.')

        # math.inf is the SDK's own "no timeout"; None would fall back to MCP_INITIALIZE_TIMEOUT.
        tool_call_timeout = math.inf
        if AIOHTTP_CLIENT_TIMEOUT_TOOL_SERVER is not None and AIOHTTP_CLIENT_TIMEOUT_TOOL_SERVER > 0:
            tool_call_timeout = AIOHTTP_CLIENT_TIMEOUT_TOOL_SERVER

        result = await self.client.call_tool(function_name, function_args, read_timeout_seconds=tool_call_timeout)
        if not result:
            raise Exception('No result returned from MCP tool call.')

        return result.model_dump(mode='json', by_alias=True, exclude_none=True)

    async def call_tool(self, function_name: str, function_args: dict) -> list[dict] | MCPAppResult:
        raw = await self.call_tool_raw(function_name, function_args)
        context = self.normalize_tool_result(raw)
        tool = self.tool_definitions.get(function_name, {})
        if not ui_resource_uri(tool):
            return context
        return MCPAppResult(
            embed={
                'type': 'mcp_app',
                'server_id': self.server_name,
                'tool_name': function_name,
                'binding': app_binding(self.server_name, function_name),
                'arguments': function_args,
                'result': raw,
            },
            context=context,
        )

    @staticmethod
    def normalize_tool_result(result_dict: dict) -> list[dict]:
        # Keep the raw result intact for the app, including widget-only metadata.
        result_content = list(result_dict['content'])
        texts = [item['text'] for item in result_content if item['type'] == 'text']

        if result_dict.get('isError'):
            raise Exception('\n'.join(texts) or 'MCP tool call returned an error.')

        structured_content = result_dict.get('structuredContent')
        if structured_content is None:
            return result_content

        # Compare serialized JSON: Python equality treats True and 1 as the same value.
        structured_json = JSONCodec.dumps(structured_content, sort_keys=True)
        text_jsons = []
        for text in texts:
            try:
                text_content = JSONCodec.loads(text)
            except JSONCodec.JSONDecodeError:
                text_content = text
            text_json = JSONCodec.dumps(text_content, sort_keys=True)
            if text_json == structured_json:
                return result_content
            text_jsons.append(text_json)

        # FastMCP wraps scalar/list results while keeping their original text blocks.
        values = structured_content.get('result')
        # The standalone fastmcp package sends the whole list as one text block.
        if structured_content.keys() == {'result'} and text_jsons == [JSONCodec.dumps(values, sort_keys=True)]:
            return result_content
        values = values if isinstance(values, list) else [values]
        if (
            structured_content.keys() == {'result'}
            and texts
            and len(texts) == len(values)
            and all(
                text == value or text_json == JSONCodec.dumps(value, sort_keys=True)
                for text, text_json, value in zip(texts, text_jsons, values)
            )
        ):
            return result_content

        result_content.append({'type': 'text', 'text': structured_json})
        return result_content

    async def read_ui_resource(self, uri: str) -> tuple[str, dict]:
        result = await self.read_resource(uri)
        content = next((item for item in result.get('contents', []) if item.get('uri') == uri), None)
        if not content or content.get('mimeType') != APP_MIME_TYPE:
            raise ValueError('Unsupported app resource')
        document = content.get('text')
        if document is None and isinstance(content.get('blob'), str):
            document = base64.b64decode(content['blob'], validate=True).decode('utf-8')
        if not isinstance(document, str) or not document or len(document.encode('utf-8')) > MAX_APP_BYTES:
            raise ValueError('Invalid app HTML')

        ui = ui_metadata(content)
        if not ui:
            # Some servers put CSP on resources/list rather than resources/read.
            cursor = None
            while True:
                try:
                    listing = await self.client.list_resources(cursor=cursor)
                except Exception:
                    # Listing is optional; missing policy still gets the restrictive default.
                    break
                listed = listing.model_dump(mode='json', by_alias=True, exclude_none=True)
                entry = next((item for item in listed.get('resources', []) if item.get('uri') == uri), None)
                if entry:
                    ui = ui_metadata(entry)
                    break
                cursor = listed.get('nextCursor')
                if not cursor:
                    break
        return document, ui

    async def list_resources(self, cursor: Optional[str] = None) -> Optional[dict]:
        if not self.client:
            raise RuntimeError('MCP client is not connected.')

        result = await self.client.list_resources(cursor=cursor)
        if not result:
            raise Exception('No result returned from MCP list_resources call.')

        result_dict = result.model_dump(mode='json', by_alias=True, exclude_none=True)
        resources = result_dict.get('resources', [])

        return resources

    async def read_resource(self, uri: str) -> Optional[dict]:
        if not self.client:
            raise RuntimeError('MCP client is not connected.')

        result = await self.client.read_resource(uri)
        if not result:
            raise Exception('No result returned from MCP read_resource call.')
        result_dict = result.model_dump(mode='json', by_alias=True, exclude_none=True)

        return result_dict

    async def disconnect(self):
        """Clean up and close the session, and stop later tool calls from reconnecting.

        This method is idempotent — calling it multiple times or on a
        client that was never connected is safe.
        """
        self.connect_kwargs = None
        await self.close_session()

    async def close_session(self):
        session_task = self.session_task
        if session_task is None:
            return

        # Prevent double-close from concurrent callers
        self.session_task = None
        self.client = None
        session_task.cancel()

        try:
            await session_task
        except asyncio.CancelledError:
            task = asyncio.current_task()
            if task is not None and task.cancelling():
                raise
        except Exception as exc:
            log.debug('MCPClient.disconnect() error: %s', exc)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        await self.disconnect()


def tool_visible_to(tool: dict, visibility: str) -> bool:
    meta = tool.get('_meta') or {}
    ui = (meta.get('ui') or {}) if isinstance(meta, dict) else {}
    allowed = ui.get('visibility', ['model', 'app']) if isinstance(ui, dict) else []
    return isinstance(allowed, list) and visibility in allowed
