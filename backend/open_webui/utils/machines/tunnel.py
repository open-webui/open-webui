"""A tunnel to a machine, so programs on it reach Open WebUI at a local address.

Open WebUI opens it to Open Terminal's /tunnel, so the machine needs no route to Open WebUI. Open Terminal
listens on 127.0.0.1 and sends each local request back as a stream on that socket, in the packets Tether
uses. The process holding the socket answers it as the machine's user.
"""

import asyncio
import json
import logging
import secrets
import struct
from contextlib import suppress
from urllib.parse import unquote

import aiohttp

from open_webui.env import AIOHTTP_CLIENT_SESSION_TOOL_SERVER_SSL
from open_webui.models.config import Config
from open_webui.utils.machines import (
    get_machine_client,
    get_machine_url,
    machine_headers,
    resolve_machine_connection,
    split_template_id,
)

log = logging.getLogger(__name__)

# Tether's packet limits.
CHUNK = 65536
# A stream buffers up to Tether's 4 MiB window before its reader waits.
QUEUE = 4 * 1024 * 1024 // CHUNK

tunnels = {}


def encode(header, data=b''):
    raw = json.dumps(header, separators=(',', ':')).encode()
    if len(raw) > 4096 or len(data) > CHUNK:
        raise ValueError('Tunnel packet too large')
    return struct.pack('!I', len(raw)) + raw + data


def decode(raw):
    length = struct.unpack('!I', raw[:4])[0]
    if length > 4096 or length > len(raw) - 4:
        raise ValueError('Invalid tunnel header')
    header = json.loads(raw[4 : 4 + length])
    if not isinstance(header, dict) or not isinstance(header.get('stream'), str):
        raise ValueError('Invalid tunnel header')
    return header, raw[4 + length :]


class Tunnel:
    def __init__(self, user_id, connection_id: str):
        self.user_id = user_id
        self.connection_id = connection_id
        self.id = self.url = self.ws = None
        # Keeps other OS users on the machine out of the local port. Open WebUI never accepts it.
        self.token = secrets.token_urlsafe(32)
        self.streams = {}
        self.answers = set()
        self.lock = asyncio.Lock()
        self.ready = asyncio.get_running_loop().create_future()
        self.task = None

    async def send(self, stream, kind, data=b'', **fields):
        async with self.lock:
            await self.ws.send_bytes(encode({**fields, 'type': kind, 'stream': stream}, data))

    async def run(self, url, headers, cookies, service):
        try:
            async with get_machine_client(
                url,
                self.user_id,
                service=service,
                timeout=aiohttp.ClientTimeout(total=None, connect=30),
                trust_env=True,
                cookies=cookies,
            ) as client:
                async with client.ws_connect(
                    url + '/tunnel',
                    headers=headers,
                    ssl=AIOHTTP_CLIENT_SESSION_TOOL_SERVER_SSL,
                    max_msg_size=4 + 4096 + CHUNK,
                    heartbeat=20,
                ) as ws:
                    self.ws = ws
                    await ws.send_str(
                        json.dumps(
                            {
                                'type': 'auth',
                                'token': headers.get('Authorization', '').removeprefix('Bearer '),
                                'local_token': self.token,
                            }
                        )
                    )
                    async for message in ws:
                        if message.type == aiohttp.WSMsgType.TEXT:
                            ready = json.loads(message.data)
                            if ready.get('type') == 'ready' and not self.ready.done():
                                self.id, self.url = ready['id'], ready['url']
                                self.ready.set_result(self)
                            continue
                        if message.type != aiohttp.WSMsgType.BINARY:
                            break
                        header, data = decode(message.data)
                        if header['type'] == 'http-open':
                            queue = self.streams[header['stream']] = asyncio.Queue(QUEUE)
                            task = asyncio.create_task(self.answer(header, queue))
                            self.answers.add(task)
                            task.add_done_callback(self.answers.discard)
                        elif (queue := self.streams.get(header['stream'])) is not None:
                            await queue.put((header, data))
        except Exception as error:
            if not self.ready.done():
                self.ready.set_exception(error)
            else:
                log.info('Machine tunnel closed: %s', error)
        finally:
            if not self.ready.done():
                self.ready.set_exception(ConnectionError('The machine closed the tunnel'))
            for task in list(self.answers):
                task.cancel()

    async def answer(self, header, queue):
        """Answer one request from the machine with Open WebUI's own app."""
        stream = header['stream']
        # Decoded, as ASGI's `path` is.
        path = unquote(header.get('path', ''))
        try:
            # Signing in here would turn access to a machine into an Open WebUI account.
            if path.startswith(('/api/v1/auths', '/oauth/')):
                while (await queue.get())[0]['type'] == 'data':
                    pass
                await self.send(stream, 'http-response', status=403, headers=[['content-length', '0']])
                await self.send(stream, 'end')
                return
            connections = await Config.get('machines.connections', []) or []
            connection = next((c for c in connections if c.get('id') == self.connection_id), {})
            if connection and (
                not connection.get('enabled', True)
                or not (connection.get('config') or {}).get('open_webui_access', False)
            ):
                # Turned off after the tunnel opened, maybe on another worker.
                while (await queue.get())[0]['type'] == 'data':
                    pass
                await self.send(stream, 'http-response', status=403, headers=[['content-length', '0']])
                await self.send(stream, 'end')
                return
            from open_webui.main import app

            async def receive():
                packet, data = await queue.get()
                if packet['type'] == 'data':
                    return {'type': 'http.request', 'body': data, 'more_body': True}
                if packet['type'] == 'end':
                    return {'type': 'http.request', 'body': b'', 'more_body': False}
                return {'type': 'http.disconnect'}

            async def send(message):
                if message['type'] == 'http.response.start':
                    await self.send(
                        stream,
                        'http-response',
                        status=message['status'],
                        headers=[[k.decode('latin-1'), v.decode('latin-1')] for k, v in message.get('headers', [])],
                    )
                elif message['type'] == 'http.response.body':
                    body = message.get('body', b'')
                    for offset in range(0, len(body), CHUNK):
                        await self.send(stream, 'data', body[offset : offset + CHUNK])
                    if not message.get('more_body'):
                        await self.send(stream, 'end')

            await app(
                {
                    'type': 'http',
                    'asgi': {'version': '3.0', 'spec_version': '2.0'},
                    'http_version': '1.1',
                    'method': header['method'],
                    'scheme': 'http',
                    'path': path,
                    'raw_path': header['path'].encode(),
                    'query_string': header.get('query', '').encode(),
                    'root_path': '',
                    'headers': [(k.lower().encode('latin-1'), v.encode('latin-1')) for k, v in header['headers']],
                    'client': None,
                    'server': None,
                    # Only this tunnel sets it; nothing a client sends can.
                    'state': {'tunnel': {'user_id': self.user_id}},
                },
                receive,
                send,
            )
        except Exception:
            log.exception('Machine tunnel request failed')
            with suppress(Exception):
                await self.send(stream, 'error', message='Open WebUI could not answer')
        finally:
            self.streams.pop(stream, None)


async def get_tunnel(request, user, metadata):
    """The open tunnel to the chat's machine, opening one if needed; None when the machine has none."""
    try:
        resolved = await resolve_machine_connection(request, user, metadata)
    except Exception:
        # Callers go on without the tunnel; their own request reports why the machine is unusable.
        log.warning('Could not resolve the machine for its tunnel', exc_info=True)
        return None
    if not resolved:
        return None
    connection, headers, cookies = resolved
    user_id = headers['X-User-Id']
    if user_id != user.id:
        # Someone else's instance, as in a shared chat: requests through it would act as its owner.
        return None
    url = get_machine_url(connection)
    # One tunnel per instance: which chat or folder is asking doesn't change where the machine is.
    instance = {
        k: v
        for k, v in machine_headers(connection).items()
        if k not in ('X-Chat-Id', 'X-Folder-Id', 'X-Workspace-Id', 'X-Workspace-Directory')
        and (k != 'X-Machine-Chat-Id' or connection.get('scope') == 'chat')
    }
    key = (url, user_id, tuple(sorted(instance.items())))
    if not (connection.get('config') or {}).get('open_webui_access', False):
        # Turned off: also close a tunnel opened while it was on.
        tunnel = tunnels.pop(key, None)
        if tunnel:
            tunnel.task.cancel()
        return None
    tunnel = tunnels.get(key)
    if tunnel is None or tunnel.task.done():
        connection_id = split_template_id(connection['id'])[0] if connection.get('template_id') else connection['id']
        tunnel = tunnels[key] = Tunnel(user_id, connection_id)
        tunnel.task = asyncio.create_task(tunnel.run(url, headers, cookies, connection.get('service', 'open_terminal')))
        tunnel.task.add_done_callback(lambda _: tunnels.get(key) is tunnel and tunnels.pop(key))
    try:
        # As long as opening an agent socket may take.
        return await asyncio.wait_for(asyncio.shield(tunnel.ready), 30)
    except Exception:
        # Older Open Terminal has no /tunnel; the turn goes on without it.
        log.warning('Could not open a tunnel to the machine', exc_info=True)
        return None
