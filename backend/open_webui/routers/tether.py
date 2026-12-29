"""Authenticated outbound connections from Tether."""

import asyncio
import json
from contextlib import suppress
from uuid import UUID, uuid4

from fastapi import APIRouter, WebSocket
from open_webui.models.auth_sessions import AuthSessions
from open_webui.utils.auth import decode_token, get_verified_user_by_token
from open_webui.utils.tether import (
    CHUNK,
    WINDOW,
    Connection,
    can_use_tether,
    hub,
    decode,
    get_connections,
    get_max_concurrent_streams,
    get_services,
)

router = APIRouter()


async def changed(user_id):
    """A device connected, left or changed what it offers: drop cached models and tell open pages."""
    from open_webui.routers.openai import get_tether_models
    from open_webui.utils.machines import notify_machines_changed

    await get_tether_models.cache.clear()
    await notify_machines_changed([user_id])


@router.websocket('/connect')
async def connect(ws: WebSocket):
    await ws.accept()
    connection = None
    watcher = None
    try:
        raw = await asyncio.wait_for(ws.receive_text(), 10)
        if len(raw) > CHUNK:
            raise ValueError('Invalid Tether message')
        hello = json.loads(raw)
        if hello.get('type') != 'hello' or hello.get('version') not in (1, 2):
            raise ValueError('Unsupported Tether handshake')
        window = hello.get('window', 256 * 1024)
        if type(window) is not int or window < CHUNK:
            raise ValueError('Invalid relay window')
        window = min(window, WINDOW)
        max_concurrent_streams = get_max_concurrent_streams(hello, window)
        # Version 1 predates service lists and only offered a terminal.
        services = get_services(hello.get('services', ['open_terminal'] if hello['version'] == 1 else None))
        notifications = hello.get('notifications') is True
        connections = get_connections(hello.get('connections'))
        token = hello.get('token', '')
        user = await get_verified_user_by_token(token)
        claims = decode_token(token)
        if not user or not claims or not claims.get('sid') or claims.get('typ') != 'session':
            raise ValueError('A renewable human session is required')
        row = await AuthSessions.get(claims['sid'])
        if not row or row.user_id != user.id or row.refresh_token_id is None or row.data.get('type') == 'browser':
            raise ValueError('Invalid session')
        if not await can_use_tether(user):
            raise ValueError('Tether is turned off for this user')
        connection_id = str(UUID(hello['connection_id']))
        name = hello.get('name')
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
            raise ValueError('A connection name of 1–100 characters is required')
        name = name.strip()
        await hub.start()
        presence = dict(
            connection=str(uuid4()),
            worker=hub.worker,
            session=row.id,
            user=user.id,
            connection_id=connection_id,
            name=name,
            notifications=notifications,
            window=window,
            max_concurrent_streams=max_concurrent_streams,
            services=services,
            connections=connections,
        )
        connection = Connection(ws, presence)
        key = hub.key(user.id, connection_id)
        presences_key = hub.presences_key(user.id)
        record = json.dumps(presence)
        # A reconnect replaces the previous connection, including on another worker.
        for old in list(hub.connections.values()):
            if old.presence['user'] == user.id and old.presence['connection_id'] == connection_id:
                await old.ws.close(code=1000)
        await ws.send_json(
            {'type': 'ready', 'notifications': True, 'window': window, 'max_concurrent_streams': max_concurrent_streams}
        )
        hub.connections[presence['connection']] = connection
        presence_lock = asyncio.Lock()
        if hub.redis:
            await hub.redis.eval(
                "redis.call('set', KEYS[1], ARGV[1], 'EX', 60); "
                "redis.call('sadd', KEYS[2], ARGV[2]); redis.call('expire', KEYS[2], 60)",
                2,
                key,
                presences_key,
                record,
                connection_id,
            )
        await changed(user.id)

        async def watch():
            while True:
                await asyncio.sleep(15)
                current = await get_verified_user_by_token(token)
                if not current or current.id != user.id or not await can_use_tether(current):
                    await ws.close(code=4001)
                    return
                async with presence_lock:
                    if hub.redis:
                        refreshed = await hub.redis.eval(
                            "if redis.call('get', KEYS[1]) == ARGV[1] then "
                            "redis.call('expire', KEYS[1], 60); redis.call('expire', KEYS[2], 60); "
                            'return 1 else return 0 end',
                            2,
                            key,
                            presences_key,
                            record,
                        )
                        if not refreshed:
                            await ws.close(code=1000)
                            return

        async def guarded_watch():
            try:
                await watch()
            except Exception:
                with suppress(Exception):
                    await ws.close(code=4001)

        watcher = asyncio.create_task(guarded_watch())
        while True:
            message = await ws.receive()
            if message['type'] == 'websocket.disconnect':
                break
            if message.get('bytes') is not None:
                header, data = decode(message['bytes'])
                await hub.returned(connection, header, data)
            elif message.get('text') is not None:
                if len(message['text']) > CHUNK:
                    raise ValueError('Invalid Tether message')
                update = json.loads(message['text'])
                if update.get('type') == 'services':
                    services = get_services(update.get('services'))
                    connections = get_connections(update.get('connections'))
                    name = update.get('name', presence['name'])
                    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
                        raise ValueError('A device name of 1–100 characters is required')
                    async with presence_lock:
                        updated_record = json.dumps(
                            {**presence, 'services': services, 'connections': connections, 'name': name.strip()}
                        )
                        if hub.redis:
                            replaced = await hub.redis.eval(
                                "if redis.call('get', KEYS[1]) == ARGV[1] then "
                                "redis.call('set', KEYS[1], ARGV[2], 'EX', 60); redis.call('expire', KEYS[2], 60); "
                                'return 1 else return 0 end',
                                2,
                                key,
                                presences_key,
                                record,
                                updated_record,
                            )
                            if not replaced:
                                raise ValueError('Tether connection was replaced')
                        presence['services'] = services
                        presence['connections'] = connections
                        presence['name'] = name.strip()
                        record = updated_record
                    await changed(user.id)
                    continue
                updated = decode_token(update.get('token', ''))
                current = await get_verified_user_by_token(update.get('token', ''))
                if (
                    update.get('type') != 'auth'
                    or not current
                    or current.id != user.id
                    or not updated
                    or updated.get('sid') != row.id
                    or updated.get('typ') != 'session'
                ):
                    raise ValueError('Cannot change relay identity')
                token = update['token']
    except Exception:
        with suppress(Exception):
            await ws.close(code=4001)
    finally:
        if watcher:
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)
        if connection:
            await connection.close()
            hub.connections.pop(connection.presence['connection'], None)
            if hub.redis:
                with suppress(Exception):
                    await hub.redis.eval(
                        "if redis.call('get', KEYS[1]) == ARGV[1] then "
                        "redis.call('del', KEYS[1]); redis.call('srem', KEYS[2], ARGV[2]) end",
                        2,
                        key,
                        presences_key,
                        record,
                        connection_id,
                    )
            await changed(connection.presence['user'])
            for stream_id, worker in list(connection.routes.items()):
                stream = hub.streams.get(stream_id)
                if stream:
                    stream.fail('Tether disconnected; operation completion may be unknown', disconnected=True)
                elif hub.redis:
                    # An explicit failure is terminal even if a preceding frame was lost.
                    await hub.reject(worker, connection, stream_id, 'Tether disconnected', disconnected=True)
