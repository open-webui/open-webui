from __future__ import annotations

import asyncio
import copy
import logging
import math
import random
import re
import sys
import time
import zlib
from contextlib import suppress
from functools import wraps
from typing import Any, Awaitable, Callable, NamedTuple
from uuid import uuid4

import pycrdt as Y
import socketio
from open_webui.config import (
    CORS_ALLOW_ORIGIN,
)
from open_webui.env import (
    ENABLE_WEBSOCKET_SUPPORT,
    GLOBAL_LOG_LEVEL,
    REDIS_KEY_PREFIX,
    WEBSOCKET_EVENT_CALLER_TIMEOUT,
    WEBSOCKET_HEARTBEAT_INTERVAL,
    WEBSOCKET_MANAGER,
    WEBSOCKET_REDIS_CLUSTER,
    WEBSOCKET_REDIS_LOCK_TIMEOUT,
    WEBSOCKET_REDIS_OPTIONS,
    WEBSOCKET_REDIS_ROOM_CHANNELS,
    WEBSOCKET_REDIS_URL,
    WEBSOCKET_SENTINEL_HOSTS,
    WEBSOCKET_SENTINEL_PORT,
    WEBSOCKET_SERVER_ENGINEIO_LOGGING,
    WEBSOCKET_SERVER_LOGGING,
    WEBSOCKET_SERVER_PING_INTERVAL,
    WEBSOCKET_SERVER_PING_TIMEOUT,
)
from open_webui.models.canvases import CANVAS_MAPS, Canvases, CanvasModel
from open_webui.models.channels import Channels
from open_webui.models.chat_messages import ChatMessages
from open_webui.models.chats import Chats
from open_webui.models.config import Config
from open_webui.models.folders import Folders
from open_webui.models.notes import Notes, NoteUpdateForm, document_page, get_content_files, get_page, normalize_pages
from open_webui.models.users import UserModel, UserNameResponse, Users
from open_webui.socket.encryption import Relay
from open_webui.socket.redis_room_channels import AsyncRedisRoomChannelManager
from open_webui.socket.utils import SOCKET_EVENT_LOCKS, CachedRedisDict, RedisDict, RedisLock, YdocManager
from open_webui.runs import (
    REDIS_PUBSUB_MAX_RECONNECT_INTERVAL,
    REDIS_PUBSUB_RECONNECT_INTERVAL,
    cleanup_run,
    create_run,
    has_active_runs,
    stop_item_runs,
)
from open_webui.utils.access_control import has_permission
from open_webui.utils.access_control.canvases import has_canvas_access
from open_webui.utils.access_control.files import has_access_to_note_files
from open_webui.utils.access_control.notes import has_note_access
from open_webui.utils.auth import get_verified_user_by_token
from open_webui.utils.channels import get_user_ids_with_channels_permission
from open_webui.utils.chat_id import is_saved_chat_id, is_temporary_chat_id
from open_webui.utils.json_codec import SOCKETIO_JSON, JSONCodec, dumps_bytes
from open_webui.utils.misc import get_output_text
from open_webui.utils.redis import (
    build_sentinel_kwargs,
    build_sentinel_url,
    get_redis_client,
    get_redis_connection,
    get_sentinels_from_env,
)
from open_webui.utils.sessions import refresh_socket_token, socket_token
from redis.exceptions import RedisError
from socketio.packet import BINARY_ACK, Packet
from starlette.requests import HTTPConnection

logging.basicConfig(stream=sys.stdout, level=GLOBAL_LOG_LEVEL)
log = logging.getLogger(__name__)


# Let no connection opened in good faith be dropped without
# cause, and let every message find the room it was meant for.
REDIS = None

# Socket.IO expects a wildcard string rather than a one-item wildcard list.
SOCKETIO_CORS_ORIGINS = '*' if CORS_ALLOW_ORIGIN == ['*'] else CORS_ALLOW_ORIGIN

# Large notes outgrow the 1 MB default; match uvicorn's 16 MiB websocket limit
SOCKETIO_MAX_HTTP_BUFFER_SIZE = 16 * 1024 * 1024
MAX_AWARENESS_UPDATE_BYTES = 4096
HEX_COLOR = re.compile(r'#[0-9a-fA-F]{6}')
DEFAULT_AWARENESS_COLOR = '#FF6B6B'


def get_room_sid_map(manager, namespace: str, room: str):
    """Return this process's Socket.IO sid map for a room, without copying it."""
    return manager.rooms.get(namespace, {}).get(room)


class JSONOnlyPacket(Packet):
    """Packet class for JSON payloads and binary acks, skipping python-socketio's per-emit binary scan."""

    uses_binary_events = False

    def decode(self, encoded_packet: Any) -> int:
        if not isinstance(encoded_packet, str) or encoded_packet[:1] == '5':
            raise ValueError('binary packets not allowed')
        attachment_count = super().decode(encoded_packet)
        if (self.packet_type == BINARY_ACK) != bool(attachment_count):
            raise ValueError('binary packets not allowed')
        if (
            attachment_count
            and SOCKETIO_JSON.dumps(self.data, separators=(',', ':')).count('"_placeholder":') > attachment_count
        ):
            raise ValueError('too many binary placeholders')
        return attachment_count

    @classmethod
    def reconstruct_binary(cls, data: Any, attachments: list[bytes]):
        """Normalize binary reply attachments to int lists, the form callers expect."""
        return super().reconstruct_binary(data, [list(attachment) for attachment in attachments])


if WEBSOCKET_MANAGER == 'redis':
    sentinel_hosts = WEBSOCKET_SENTINEL_HOSTS or ''
    ws_redis_url = (
        build_sentinel_url(WEBSOCKET_REDIS_URL, sentinel_hosts, WEBSOCKET_SENTINEL_PORT)
        if sentinel_hosts
        else WEBSOCKET_REDIS_URL
    )
    ws_redis_options = (
        {
            'sentinel_kwargs': build_sentinel_kwargs(WEBSOCKET_REDIS_URL, WEBSOCKET_REDIS_OPTIONS),
            **WEBSOCKET_REDIS_OPTIONS,
        }
        if sentinel_hosts
        else WEBSOCKET_REDIS_OPTIONS
    )
    manager_class = AsyncRedisRoomChannelManager if WEBSOCKET_REDIS_ROOM_CHANNELS else socketio.AsyncRedisManager
    redis_manager = manager_class(ws_redis_url, redis_options=ws_redis_options, json=JSONCodec)
    sio = socketio.AsyncServer(
        cors_allowed_origins=SOCKETIO_CORS_ORIGINS,
        async_mode='asgi',
        json=SOCKETIO_JSON,
        serializer=JSONOnlyPacket,
        transports=(['polling', 'websocket'] if ENABLE_WEBSOCKET_SUPPORT else ['polling']),
        allow_upgrades=ENABLE_WEBSOCKET_SUPPORT,
        client_manager=redis_manager,
        logger=WEBSOCKET_SERVER_LOGGING,
        ping_interval=WEBSOCKET_SERVER_PING_INTERVAL,
        ping_timeout=WEBSOCKET_SERVER_PING_TIMEOUT,
        max_http_buffer_size=SOCKETIO_MAX_HTTP_BUFFER_SIZE,
        engineio_logger=WEBSOCKET_SERVER_ENGINEIO_LOGGING,
    )
else:
    sio = socketio.AsyncServer(
        cors_allowed_origins=SOCKETIO_CORS_ORIGINS,
        async_mode='asgi',
        json=SOCKETIO_JSON,
        serializer=JSONOnlyPacket,
        transports=(['polling', 'websocket'] if ENABLE_WEBSOCKET_SUPPORT else ['polling']),
        allow_upgrades=ENABLE_WEBSOCKET_SUPPORT,
        logger=WEBSOCKET_SERVER_LOGGING,
        ping_interval=WEBSOCKET_SERVER_PING_INTERVAL,
        ping_timeout=WEBSOCKET_SERVER_PING_TIMEOUT,
        max_http_buffer_size=SOCKETIO_MAX_HTTP_BUFFER_SIZE,
        engineio_logger=WEBSOCKET_SERVER_ENGINEIO_LOGGING,
    )


# Timeout duration in seconds
TIMEOUT_DURATION = 3
SESSION_POOL_TIMEOUT = max(WEBSOCKET_HEARTBEAT_INTERVAL * 4, 120) if WEBSOCKET_HEARTBEAT_INTERVAL is not None else 120

# Dictionary to maintain the user pool

if WEBSOCKET_MANAGER == 'redis':
    log.debug('Using Redis to manage websockets.')
    ws_sentinels = get_sentinels_from_env(WEBSOCKET_SENTINEL_HOSTS, WEBSOCKET_SENTINEL_PORT)
    REDIS = get_redis_connection(
        redis_url=WEBSOCKET_REDIS_URL,
        redis_sentinels=ws_sentinels,
        redis_cluster=WEBSOCKET_REDIS_CLUSTER,
        async_mode=True,
    )

    MODELS = CachedRedisDict(
        f'{REDIS_KEY_PREFIX}:models',
        redis_url=WEBSOCKET_REDIS_URL,
        redis_sentinels=ws_sentinels,
        redis_cluster=WEBSOCKET_REDIS_CLUSTER,
    )
    OPENAI_MODELS = CachedRedisDict(
        f'{REDIS_KEY_PREFIX}:openai_models',
        redis_url=WEBSOCKET_REDIS_URL,
        redis_sentinels=ws_sentinels,
        redis_cluster=WEBSOCKET_REDIS_CLUSTER,
    )
    OLLAMA_MODELS = CachedRedisDict(
        f'{REDIS_KEY_PREFIX}:ollama_models',
        redis_url=WEBSOCKET_REDIS_URL,
        redis_sentinels=ws_sentinels,
        redis_cluster=WEBSOCKET_REDIS_CLUSTER,
    )

    SESSION_POOL = RedisDict(
        f'{REDIS_KEY_PREFIX}:session_pool',
        redis_url=WEBSOCKET_REDIS_URL,
        redis_sentinels=ws_sentinels,
        redis_cluster=WEBSOCKET_REDIS_CLUSTER,
    )
    USAGE_POOL = RedisDict(
        f'{REDIS_KEY_PREFIX}:usage_pool',
        redis_url=WEBSOCKET_REDIS_URL,
        redis_sentinels=ws_sentinels,
        redis_cluster=WEBSOCKET_REDIS_CLUSTER,
    )

    clean_up_lock = RedisLock(
        redis_url=WEBSOCKET_REDIS_URL,
        lock_name=f'{REDIS_KEY_PREFIX}:usage_cleanup_lock',
        timeout_secs=WEBSOCKET_REDIS_LOCK_TIMEOUT,
        redis_sentinels=ws_sentinels,
        redis_cluster=WEBSOCKET_REDIS_CLUSTER,
    )
    aquire_func = clean_up_lock.aquire_lock
    renew_func = clean_up_lock.renew_lock
    release_func = clean_up_lock.release_lock

    session_cleanup_lock = RedisLock(
        redis_url=WEBSOCKET_REDIS_URL,
        lock_name=f'{REDIS_KEY_PREFIX}:session_cleanup_lock',
        timeout_secs=WEBSOCKET_REDIS_LOCK_TIMEOUT,
        redis_sentinels=ws_sentinels,
        redis_cluster=WEBSOCKET_REDIS_CLUSTER,
    )
    session_aquire_func = session_cleanup_lock.aquire_lock
    session_renew_func = session_cleanup_lock.renew_lock
    session_release_func = session_cleanup_lock.release_lock
else:
    MODELS = {}
    OPENAI_MODELS = {}
    OLLAMA_MODELS = {}

    SESSION_POOL = {}
    USAGE_POOL = {}

    aquire_func = release_func = renew_func = lambda: True
    session_aquire_func = session_release_func = session_renew_func = lambda: True

USAGE_POOL_LOCK = asyncio.Lock()


YDOC_MANAGER = YdocManager(
    redis=REDIS,
    redis_key_prefix=f'{REDIS_KEY_PREFIX}:ydoc:documents',
)


async def get_session_pool_batches(room: str | None = None):
    """All session pool entries, in bounded batches for the Redis backing; a room narrows Redis to its own sessions."""
    if WEBSOCKET_MANAGER == 'redis':
        if room:
            key = f'{REDIS_KEY_PREFIX}:{room}:session_ids'
            session_ids = list(await REDIS.smembers(key))
            batch = list(zip(session_ids, await asyncio.to_thread(SESSION_POOL.get_many, *session_ids)))
            # Disconnected sessions are dropped here rather than on every disconnect path.
            if disconnected := [sid for sid, session in batch if session is None]:
                await REDIS.srem(key, *disconnected)
            yield batch
            return
        batches = SESSION_POOL.scan_batches()
        while True:
            batch = await asyncio.to_thread(next, batches, None)
            if batch is None:
                return
            yield batch
    yield list(SESSION_POOL.items())


async def publish_chat_presence(chat_id: str):
    # Room maps only contain this worker's sockets; the session pool spans workers.
    lock = (
        REDIS.lock(
            f'{REDIS_KEY_PREFIX}:chat:{chat_id}:presence:lock',
            timeout=WEBSOCKET_REDIS_LOCK_TIMEOUT,
            blocking_timeout=WEBSOCKET_REDIS_LOCK_TIMEOUT,
        )
        if REDIS is not None
        else SOCKET_EVENT_LOCKS.setdefault(('chat', chat_id), asyncio.Lock())
    )
    try:
        async with lock, asyncio.timeout(WEBSOCKET_REDIS_LOCK_TIMEOUT / 2):
            now = time.time()
            people = {}
            async for batch in get_session_pool_batches(f'chat:{chat_id}'):
                for _, session in batch:
                    if (
                        session
                        and f'chat:{chat_id}' in (session.get('rooms') or [])
                        and now - session.get('last_seen_at', 0) <= SESSION_POOL_TIMEOUT
                    ):
                        people[session['id']] = {'id': session['id'], 'name': session.get('name', '')}
            if REDIS is not None and not await lock.owned():
                return
            await sio.emit(
                'events',
                {
                    'chat_id': chat_id,
                    'shared': True,
                    'data': {
                        'type': 'chat:presence',
                        'data': {'users': sorted(people.values(), key=lambda person: person['id'])},
                    },
                },
                room=f'chat:{chat_id}',
            )
    except Exception:
        log.exception('Failed to publish presence for chat %s', chat_id)


async def publish_room_presence(room: str):
    if room.startswith('chat:'):
        await publish_chat_presence(room.removeprefix('chat:'))
    elif room.startswith('note:'):
        await publish_note_presence(room.removeprefix('note:'))


async def publish_note_presence(note_id: str):
    lock = (
        REDIS.lock(
            f'{REDIS_KEY_PREFIX}:note:{note_id}:presence:lock',
            timeout=WEBSOCKET_REDIS_LOCK_TIMEOUT,
            blocking_timeout=WEBSOCKET_REDIS_LOCK_TIMEOUT,
        )
        if REDIS is not None
        else SOCKET_EVENT_LOCKS.setdefault(('note', note_id), asyncio.Lock())
    )
    async with lock, asyncio.timeout(WEBSOCKET_REDIS_LOCK_TIMEOUT / 2):
        now = time.time()
        people = {}
        async for batch in get_session_pool_batches(f'note:{note_id}'):
            for _, session in batch:
                if (
                    not session
                    or f'note:{note_id}' not in (session.get('rooms') or [])
                    or now - session.get('last_seen_at', 0) > SESSION_POOL_TIMEOUT
                ):
                    continue
                location = session.get('note_locations', {}).get(note_id, {})
                previous = people.get(session['id'])
                if previous is None or location.get('updated_at', 0) > previous.get('updated_at', 0):
                    people[session['id']] = {**location, 'id': session['id'], 'name': session.get('name', '')}
        if REDIS is not None and not await lock.owned():
            return
        await sio.emit(
            'events',
            {
                'data': {
                    'type': 'note:presence',
                    'data': {'note_id': note_id, 'users': sorted(people.values(), key=lambda person: person['id'])},
                }
            },
            room=f'note:{note_id}',
        )


async def publish_canvas_presence(document_id: str):
    """Tell everyone on a canvas who has it open. Call with the document locked, so the newest list arrives last."""
    session_ids = list(await YDOC_MANAGER.get_users(document_id))
    sessions = await asyncio.to_thread(lambda: [SESSION_POOL.get(sid) for sid in session_ids])
    people = {session['id']: {'id': session['id'], 'name': session.get('name', '')} for session in sessions if session}
    await sio.emit(
        'events',
        {
            'data': {
                'type': 'canvas:presence',
                'data': {
                    'canvas_id': document_id.removeprefix('canvas:'),
                    'users': sorted(people.values(), key=lambda person: person['id']),
                },
            }
        },
        room=f'doc_{document_id}',
    )


async def remove_document_session(sid: str):
    for document_id in await YDOC_MANAGER.remove_user_from_all_documents(sid):
        async with YDOC_MANAGER.lock(document_id):
            await sio.leave_room(sid, f'doc_{document_id}')
            if document_id.startswith('canvas:'):
                await publish_canvas_presence(document_id)
            if document_id.startswith('note:') and not await YDOC_MANAGER.get_users(document_id):
                await Notes.insert_history_for_document(document_id)


async def periodic_session_pool_cleanup():
    """Reap orphaned SESSION_POOL entries that missed heartbeats (e.g. crashed instance)."""
    retry_delay = random.uniform(WEBSOCKET_REDIS_LOCK_TIMEOUT / 2, WEBSOCKET_REDIS_LOCK_TIMEOUT)
    renew_interval = max(WEBSOCKET_REDIS_LOCK_TIMEOUT / 2, 0.5)
    while True:
        try:
            if not await asyncio.to_thread(session_aquire_func):
                log.debug('Session cleanup lock held by another node. Retrying.')
                await asyncio.sleep(retry_delay)
                continue

            try:
                while True:
                    if not await asyncio.to_thread(session_renew_func):
                        log.warning('Unable to renew session cleanup lock. Retrying cleanup ownership.')
                        break

                    now = int(time.time())
                    async for batch in get_session_pool_batches():
                        expired = [
                            sid
                            for sid, entry in batch
                            if entry and now - entry.get('last_seen_at', 0) > SESSION_POOL_TIMEOUT
                        ]
                        if expired:
                            log.warning('Reaping %d orphaned session(s) from the session pool', len(expired))
                            rooms = {room for sid, entry in batch if sid in expired for room in entry.get('rooms', [])}
                            if WEBSOCKET_MANAGER == 'redis':
                                await asyncio.to_thread(SESSION_POOL.delete_many, *expired)
                            else:
                                for sid in expired:
                                    SESSION_POOL.pop(sid, None)
                            for sid, entry in batch:
                                if sid in expired:
                                    for room in entry.get('rooms', []):
                                        await sio.leave_room(sid, room)
                                    await remove_document_session(sid)
                            for room in rooms:
                                await publish_room_presence(room)
                        await asyncio.sleep(0)  # don't hold the loop for the whole sweep

                    next_cleanup_at = time.monotonic() + SESSION_POOL_TIMEOUT
                    lock_lost = False
                    while True:
                        sleep_for = min(renew_interval, next_cleanup_at - time.monotonic())
                        if sleep_for <= 0:
                            break
                        await asyncio.sleep(sleep_for)
                        if not await asyncio.to_thread(session_renew_func):
                            log.warning('Unable to renew session cleanup lock. Retrying cleanup ownership.')
                            lock_lost = True
                            break

                    if lock_lost:
                        break
            finally:
                await asyncio.to_thread(session_release_func)
        except Exception:
            log.exception('Session pool cleanup failed. Retrying.')
            await asyncio.sleep(retry_delay)


async def periodic_usage_pool_cleanup():
    retry_delay = random.uniform(WEBSOCKET_REDIS_LOCK_TIMEOUT / 2, WEBSOCKET_REDIS_LOCK_TIMEOUT)

    def clean_up_usage_pool() -> None:
        now = int(time.time())
        for model_id, connections in list(USAGE_POOL.items()):
            expired_sids = [
                sid for sid, details in connections.items() if now - details['updated_at'] > TIMEOUT_DURATION
            ]

            if connections and not expired_sids:
                continue

            for sid in expired_sids:
                del connections[sid]

            if not connections:
                log.debug('Cleaning up model %s from usage pool', model_id)
                try:
                    del USAGE_POOL[model_id]
                except KeyError:
                    pass
            else:
                USAGE_POOL[model_id] = connections

    while True:
        try:
            if not await asyncio.to_thread(aquire_func):
                log.debug('Usage cleanup lock held by another node. Retrying.')
                await asyncio.sleep(retry_delay)
                continue

            try:
                while True:
                    if not await asyncio.to_thread(renew_func):
                        log.warning('Unable to renew usage cleanup lock. Retrying cleanup ownership.')
                        break

                    async with USAGE_POOL_LOCK:
                        await asyncio.to_thread(clean_up_usage_pool)
                    await asyncio.sleep(TIMEOUT_DURATION)
            finally:
                await asyncio.to_thread(release_func)
        except Exception:
            log.exception('Usage pool cleanup failed. Retrying.')
            await asyncio.sleep(retry_delay)


app = socketio.ASGIApp(
    sio,
    socketio_path='/ws/socket.io',
)


async def get_models_in_use():
    # List models that are currently in use
    models_in_use = list(await asyncio.to_thread(USAGE_POOL.keys))
    return models_in_use


async def get_user_id_from_session_pool(sid):
    user = await asyncio.to_thread(SESSION_POOL.get, sid)
    if user:
        return user['id']
    return None


LOCAL_AUTHENTICATED_SIDS: set[str] = set()


async def periodic_socket_authentication():
    while True:
        await asyncio.sleep(30)
        await encryption.sweep()
        user_id_by_sid = {}
        for sid in tuple(LOCAL_AUTHENTICATED_SIDS):
            session_user = await get_socket_session_user(sid)
            if session_user:
                from open_webui.socket.comments import revalidate_comment_subscription

                try:
                    await revalidate_comment_subscription(sio, sid, session_user)
                except Exception:
                    log.exception('Could not revalidate comment subscription')
                if session_user['role'] != 'admin':
                    user_id_by_sid[sid] = session_user['id']
        try:
            user_ids_with_permission = await get_user_ids_with_channels_permission(list(user_id_by_sid.values()))
            revoked_sids = {sid for sid, user_id in user_id_by_sid.items() if user_id not in user_ids_with_permission}
            for room in tuple(sio.manager.rooms.get('/', {})):
                if room and room.startswith('channel:'):
                    for sid in revoked_sids.intersection(get_session_ids_from_room(room)):
                        await sio.leave_room(sid, room)
        except Exception:
            log.exception('Could not revalidate channel rooms')


async def get_socket_session_user(sid: str, *, wait_for_disconnect: bool = True) -> dict | None:
    """Session user from this worker's local Socket.IO store; only locally connected sids are ever looked up."""
    try:
        session = await sio.get_session(sid)
        if session.get('user') and await get_verified_user_by_token(
            session.get('token', ''), via_cookie=session.get('via_cookie', False)
        ):
            return session['user']
    except Exception:
        log.debug('Socket authentication expired for %s', sid)
    LOCAL_AUTHENTICATED_SIDS.discard(sid)
    if wait_for_disconnect:
        await sio.disconnect(sid)
    else:
        # Document handlers hold a lock that disconnect cleanup also needs.
        sio.start_background_task(sio.disconnect, sid)
    return None


encryption = Relay(sio, get_socket_session_user, REDIS)


def get_session_ids_from_room(room):
    """Get all session IDs from a specific room."""
    members = get_room_sid_map(sio.manager, '/', room)
    return list(members) if members else []


async def get_session_ids_by_user_ids(user_ids: list[str]) -> list[str]:
    """Get known session IDs for users across the local rooms and shared session pool."""
    if not user_ids:
        return []

    user_ids = set(user_ids)
    session_ids = set()
    for user_id in user_ids:
        session_ids.update(get_session_ids_from_room(f'user:{user_id}'))
    async for batch in get_session_pool_batches():
        session_ids.update(sid for sid, user in batch if user and user.get('id') in user_ids)
    return list(session_ids)


async def get_user_ids_from_room(room) -> set[str]:
    users = [await get_socket_session_user(session_id) for session_id in get_session_ids_from_room(room)]
    return {user['id'] for user in users if user}


async def emit_to_users(event: str, data: dict, user_ids: list[str]):
    """
    Send a message to specific users using their user:{id} rooms.

    Args:
        event (str): The event name to emit.
        data (dict): The payload/data to send.
        user_ids (list[str]): The target users' IDs.
    """
    try:
        for user_id in user_ids:
            await sio.emit(event, data, room=f'user:{user_id}')
    except Exception as e:
        log.debug('Failed to emit event %s to users %s: %s', event, user_ids, e)


async def enter_room_for_users(room: str, user_ids: list[str]):
    """
    Make all sessions of a user join a specific room.
    Args:
        room (str): The room to join.
        user_ids (list[str]): The target user's IDs.
    """
    try:
        default_permissions = await Config.get('user.permissions')
        for user in await Users.get_users_by_user_ids(user_ids):
            if user.role != 'admin' and not await has_permission(user.id, 'features.channels', default_permissions):
                continue

            session_ids = get_session_ids_from_room(f'user:{user.id}')
            for sid in session_ids:
                await sio.enter_room(sid, room)
    except Exception as e:
        log.debug('Failed to make users %s join room %s: %s', user_ids, room, e)


async def track_room(sid: str, room: str) -> bool:
    """Join a room and record it in the session pool, so presence and refresh_access on every worker see it."""
    await sio.enter_room(sid, room)

    def add_room() -> bool:
        session = SESSION_POOL.get(sid)
        if not session:
            return False
        SESSION_POOL[sid] = {**session, 'rooms': list({*session.get('rooms', []), room})}
        return True

    async with SOCKET_EVENT_LOCKS.setdefault(('session', sid), asyncio.Lock()):
        if not await asyncio.to_thread(add_room):
            await sio.leave_room(sid, room)
            return False
        if WEBSOCKET_MANAGER == 'redis':
            await REDIS.sadd(f'{REDIS_KEY_PREFIX}:{room}:session_ids', sid)
    return True


async def untrack_room(sid: str, room: str) -> bool:
    """Leave a room joined with track_room. Returns whether the session is still in the pool."""
    await sio.leave_room(sid, room)

    def remove_room() -> bool:
        session = SESSION_POOL.get(sid)
        if not session:
            return False
        SESSION_POOL[sid] = {**session, 'rooms': [other for other in session.get('rooms', []) if other != room]}
        return True

    async with SOCKET_EVENT_LOCKS.setdefault(('session', sid), asyncio.Lock()):
        has_session = await asyncio.to_thread(remove_room)
        if WEBSOCKET_MANAGER == 'redis':
            await REDIS.srem(f'{REDIS_KEY_PREFIX}:{room}:session_ids', sid)
    return has_session


async def leave_room(sid: str, room: str):
    """Make a session on any worker leave a room, and update what the room shows about who is in it."""
    if room.startswith('doc_'):
        document_id = room.removeprefix('doc_')
        async with YDOC_MANAGER.lock(document_id):
            await untrack_room(sid, room)
            await YDOC_MANAGER.remove_user(document_id, sid)
            if document_id.startswith('canvas:'):
                await publish_canvas_presence(document_id)
    elif room.startswith('note:'):
        await leave_note(sid, {'note_id': room.removeprefix('note:')})
    elif room.startswith(('chat:', 'artifact:')):
        if await untrack_room(sid, room):
            await publish_room_presence(room)
    else:
        await sio.leave_room(sid, room)


async def leave_room_for_users(room: str, user_ids: list[str]):
    """Make all sessions of each user leave a room, including sessions on other workers."""
    for sid in await get_session_ids_by_user_ids(user_ids):
        try:
            await leave_room(sid, room)
        except Exception as e:
            log.debug('Failed to make session %s leave room %s: %s', sid, room, e)


async def disconnect_user_sessions(user_id: str, *, refresh_access: bool = False):
    """Disconnect all Socket.IO sessions belonging to a user.

    Call this when a user's role is changed or the user is deleted so that
    stale role/permission data cached in SESSION_POOL is invalidated.
    The client will automatically reconnect and re-authenticate with
    fresh data from the database.
    """
    session_ids = await disconnect_sessions_for_users([user_id], refresh_access=refresh_access)
    if session_ids:
        log.info('Requested disconnect of %s session(s) for user %s', len(session_ids), user_id)


async def disconnect_sessions_for_users(user_ids: list[str], *, refresh_access: bool = False) -> list[str]:
    """Disconnect all Socket.IO sessions belonging to these users and return their session IDs."""
    session_ids = await get_session_ids_by_user_ids(user_ids)
    for sid in session_ids:
        if refresh_access:
            try:
                await sio.emit('events', {'data': {'type': 'access:updated'}}, to=sid)
            except Exception:
                log.exception('Failed to notify session %s about changed access', sid)
        try:
            await sio.disconnect(sid)
        except Exception:
            log.exception('Failed to disconnect session %s', sid)
    return session_ids


def mark_session_seen(sid: str, user: dict) -> None:
    SESSION_POOL[sid] = {
        **(SESSION_POOL.get(sid) or {}),
        **user,
        'last_seen_at': int(time.time()),
    }


@sio.on('usage')
async def usage(sid, data):
    if await get_socket_session_user(sid):
        model_id = data['model']
        # Record the timestamp for the last update
        current_time = int(time.time())

        def mark_model_in_use() -> None:
            # Store the new usage data and task
            USAGE_POOL[model_id] = {
                **(USAGE_POOL.get(model_id) or {}),
                sid: {'updated_at': current_time},
            }

        async with USAGE_POOL_LOCK:
            await asyncio.to_thread(mark_model_in_use)


async def join_user_channels(sid: str, user_id: str, role: str) -> None:
    if not await Config.get('channels.enable'):
        return
    if role == 'admin' or await has_permission(user_id, 'features.channels', await Config.get('user.permissions')):
        channels = await Channels.get_channels_by_user_id(user_id)
        log.debug('channels=%r', channels)
        for channel in channels:
            await sio.enter_room(sid, f'channel:{channel.id}')
        # Access may have changed during the join.
        channel_ids = {channel.id for channel in await Channels.get_channels_by_user_id(user_id)}
        for channel in channels:
            if channel.id not in channel_ids:
                await sio.leave_room(sid, f'channel:{channel.id}')


@sio.event
async def connect(sid, environ, auth=None):
    scope = (environ or {}).get('asgi.scope') or {}
    bearer = (auth or {}).get('token')
    token = await socket_token(HTTPConnection(scope), bearer) if scope else bearer
    if not token:
        # The sign-in page can also open an anonymous connection.
        return
    try:
        await _join_user(sid, token, via_cookie=not bearer)
    except Exception:
        log.exception('Socket connect failed for %s', sid)
        return False


async def _join_user(sid, token, *, via_cookie=False):
    previous = await sio.get_session(sid)
    if not token:
        token = previous.get('token')
        via_cookie = previous.get('via_cookie', False)
    if not token:
        return
    user = await get_verified_user_by_token(token, via_cookie=via_cookie)
    if not user:
        return
    if previous.get('user', {}).get('id') not in (None, user.id):
        await sio.disconnect(sid)
        return

    socket_user = {
        **user.model_dump(
            exclude=[
                'profile_image_url',
                'profile_banner_image_url',
                'date_of_birth',
                'bio',
                'gender',
            ]
        ),
        'last_seen_at': int(time.time()),
    }

    async with SOCKET_EVENT_LOCKS.setdefault(('session', sid), asyncio.Lock()):
        await asyncio.to_thread(mark_session_seen, sid, socket_user)
        # A concurrent cookie refresh may have replaced the handshake token.
        if via_cookie and previous.get('via_cookie'):
            current = await sio.get_session(sid)
            await sio.save_session(sid, {**current, 'user': socket_user})
        else:
            await sio.save_session(sid, {'user': socket_user, 'token': token, 'via_cookie': via_cookie})
    LOCAL_AUTHENTICATED_SIDS.add(sid)
    await sio.enter_room(sid, f'user:{user.id}')

    if not previous.get('user'):
        await join_user_channels(sid, user.id, user.role)

    return user


@sio.on('user-join')
async def user_join(sid, data=None):
    user = await _join_user(sid, ((data or {}).get('auth') or {}).get('token'))
    if user:
        return {'id': user.id, 'name': user.name}


@sio.on('session:refresh')
async def refresh_socket_session(sid, request_id=None):
    if not isinstance(request_id, str) or len(request_id) != 36:
        return False
    async with SOCKET_EVENT_LOCKS.setdefault(('session', sid), asyncio.Lock()):
        session = await sio.get_session(sid)
        if not session.get('via_cookie') or not session.get('user'):
            return False
        token = await refresh_socket_token(sid, session.get('token', ''), request_id)
        user = await get_verified_user_by_token(token, via_cookie=True) if token else None
        if not user or user.id != session['user']['id']:
            return False
        await sio.save_session(sid, {**session, 'token': token})
        return True


class ItemAccess(NamedTuple):
    rooms: list[str]
    can_read: Callable[[UserModel], Awaitable[bool]]
    # Tells the item's open pages to check what they may do.
    event: dict | None = None


def room_item(room: str) -> str:
    """The chat, note, canvas or artifact a room shows, e.g. note:<id> for any of a note's rooms."""
    kind, id = room.split(':')[:2]
    return f'{kind.removeprefix("doc_")}:{id}'


async def get_item_access(room: str) -> ItemAccess | None:
    """All rooms of the item a room shows, and who may read it."""
    from open_webui.models.artifacts import Artifacts
    from open_webui.utils.access_control.artifacts import has_artifact_access

    kind, id = room_item(room).split(':')
    if kind == 'chat':
        return ItemAccess(
            [f'chat:{id}'],
            lambda user: Chats.has_chat_access(id, user),
            {'chat_id': id, 'shared': True, 'data': {'type': 'chat:access', 'data': {}}},
        )
    if kind == 'note' and (note := await Notes.get_note_by_id(id)):

        async def can_read_note(user: UserModel) -> bool:
            return user.role == 'admin' or await has_note_access(user.id, note, 'read')

        return ItemAccess(note_rooms(note), can_read_note)
    if kind == 'canvas' and (canvas := await Canvases.get_canvas_by_id(id)):

        async def can_read_canvas(user: UserModel) -> bool:
            return user.role == 'admin' or await has_canvas_access(user.id, canvas, 'read')

        return ItemAccess(
            [f'doc_canvas:{id}'], can_read_canvas, {'data': {'type': 'canvas:access:updated', 'data': {'id': id}}}
        )
    if kind == 'artifact' and (artifact := await Artifacts.get_artifact_by_id(id)):

        async def can_read_artifact(user: UserModel) -> bool:
            return user.role == 'admin' or await has_artifact_access(user.id, artifact, 'read')

        return ItemAccess(
            [f'artifact:{id}'], can_read_artifact, {'data': {'type': 'artifact:access:updated', 'data': {'id': id}}}
        )
    return None


async def join_room(sid: str, room: str, user: UserModel) -> bool:
    """Join a room that refresh_access covers. Callers check access first; it is checked again once the room is
    recorded, as a refresh that ran during the join could not see this session."""
    if not await track_room(sid, room):
        return False
    access = await get_item_access(room)
    if access and await access.can_read(user):
        return True
    await untrack_room(sid, room)
    return False


async def refresh_access(item: str | None = None):
    """Tell the open pages of a chat, note, canvas or artifact, e.g. canvas:<id>, to check what they may do, and make
    sessions whose user can no longer read it leave its rooms. Without an item, every open one is checked."""
    # The pool includes sessions on other workers; Socket.IO routes room changes via Redis.
    access_by_item: dict[str, ItemAccess | None] = {}
    rooms: list[str | None] = [None]
    if item:
        item = room_item(item)
        access_by_item[item] = await get_item_access(item)
        if not access_by_item[item]:
            return
        rooms = access_by_item[item].rooms

    sessions_by_item: dict[str, list[tuple[str, str, str]]] = {}
    for room in rooms:
        async for batch in get_session_pool_batches(room):
            for sid, session in batch:
                for open_room in (session or {}).get('rooms') or []:
                    if room in (None, open_room):
                        sessions_by_item.setdefault(room_item(open_room), []).append((sid, session['id'], open_room))

    for item, sessions in sessions_by_item.items():
        if item not in access_by_item:
            access_by_item[item] = await get_item_access(item)
        access = access_by_item[item]
        if not access:
            continue
        if access.event:
            for room in access.rooms:
                await sio.emit('events', access.event, room=room)
        users = await Users.get_users_by_user_ids(list({user_id for _, user_id, _ in sessions}))
        revoked = {user.id for user in users if not await access.can_read(user)}
        for sid, user_id, room in sessions:
            if user_id in revoked:
                try:
                    await leave_room(sid, room)
                except Exception as e:
                    log.debug('Failed to make session %s leave room %s: %s', sid, room, e)


@sio.on('heartbeat')
async def heartbeat(sid, data):
    user = await get_socket_session_user(sid)
    if user:
        async with SOCKET_EVENT_LOCKS.setdefault(('session', sid), asyncio.Lock()):
            await asyncio.to_thread(mark_session_seen, sid, user)
        await Users.update_last_active_by_id(user['id'])


@sio.on('join-channels')
async def join_channel(sid, data=None):
    user = await _join_user(sid, ((data or {}).get('auth') or {}).get('token'))
    if user:
        await join_user_channels(sid, user.id, user.role)


async def has_notes_access(user_id: str, role: str) -> bool:
    if not await Config.get('notes.enable'):
        return False
    return role == 'admin' or await has_permission(user_id, 'features.notes', await Config.get('user.permissions'))


@sio.on('note:join')
async def join_note(sid, data):
    user = await _join_user(sid, (data.get('auth') or {}).get('token'))
    if not user:
        return

    if not await has_notes_access(user.id, user.role):
        return

    note = await Notes.get_note_by_id(data['note_id'])
    if not note:
        log.error(f'Note {data["note_id"]} not found for user {user.id}')
        return

    if user.role != 'admin' and not await has_note_access(user.id, note, 'read'):
        log.error(f'User {user.id} does not have access to note {data["note_id"]}')
        return

    log.debug('Joining note %s for user %s', note.id, user.id)
    if await join_room(sid, f'note:{note.id}', user):
        await publish_note_presence(note.id)


@sio.on('note:leave')
async def leave_note(sid, data):
    note_id = data.get('note_id')
    if isinstance(note_id, str) and await untrack_room(sid, f'note:{note_id}'):

        def remove_location() -> None:
            session = SESSION_POOL.get(sid)
            if session:
                locations = dict(session.get('note_locations', {}))
                locations.pop(note_id, None)
                SESSION_POOL[sid] = {**session, 'note_locations': locations}

        async with SOCKET_EVENT_LOCKS.setdefault(('session', sid), asyncio.Lock()):
            await asyncio.to_thread(remove_location)
        await publish_note_presence(note_id)


@sio.on('artifact:join')
async def join_artifact(sid, data):
    from open_webui.models.artifacts import Artifacts
    from open_webui.utils.artifacts import can_use_artifacts
    from open_webui.utils.access_control.artifacts import has_artifact_access

    session = await get_socket_session_user(sid)
    artifact_id = data.get('artifact_id')
    if not session or not isinstance(artifact_id, str):
        return False
    user = await Users.get_user_by_id(session['id'])
    artifact = await Artifacts.get_artifact_by_id(artifact_id)
    if (
        not user
        or not artifact
        or not await can_use_artifacts(user)
        or (user.role != 'admin' and not await has_artifact_access(user.id, artifact, 'read'))
    ):
        return False
    return await join_room(sid, f'artifact:{artifact.id}', user)


@sio.on('artifact:leave')
async def leave_artifact(sid, data):
    artifact_id = data.get('artifact_id')
    if isinstance(artifact_id, str):
        await untrack_room(sid, f'artifact:{artifact_id}')


@sio.on('events:channel')
async def channel_events(sid, data):
    room = f'channel:{data["channel_id"]}'
    if sid not in (get_room_sid_map(sio.manager, '/', room) or {}):
        return

    event_data = data['data']
    event_type = event_data['type']

    user = await get_socket_session_user(sid)

    if not user:
        return

    if event_type == 'typing':
        typing_data = event_data.get('data')
        typing = typing_data.get('typing') if isinstance(typing_data, dict) else None
        message_id = data.get('message_id')
        if not isinstance(typing, bool) or (message_id is not None and not isinstance(message_id, str)):
            return
        await sio.emit(
            'events:channel',
            {
                'channel_id': data['channel_id'],
                'message_id': message_id,
                'data': {'type': 'typing', 'data': {'typing': typing}},
                'user': UserNameResponse(**user).model_dump(),
            },
            room=room,
        )
    elif event_type == 'last_read_at':
        await Channels.update_member_last_read_at(data['channel_id'], user['id'])


async def get_folder_unread_counts(user_id: str) -> dict[str, int]:
    folder_list = await Folders.get_folders_by_user_id(user_id)
    parent_by_id = {folder.id: folder.parent_id for folder in folder_list}
    unread_counts = dict.fromkeys(parent_by_id.keys(), 0)

    direct_unread_counts = await Chats.count_unread_by_folder_ids(user_id, list(parent_by_id.keys()))
    for unread_folder_id, unread_count in direct_unread_counts.items():
        current_id = unread_folder_id
        seen = set()
        while current_id and current_id not in seen:
            seen.add(current_id)
            if current_id in unread_counts:
                unread_counts[current_id] += unread_count
            current_id = parent_by_id.get(current_id)

    return unread_counts


@sio.on('events:chat')
async def chat_events(sid, data):
    user = await get_socket_session_user(sid)
    if not user:
        return

    event_data = data.get('data', {})
    event_type = event_data.get('type')

    if event_type == 'typing':
        chat_id = data.get('chat_id')
        typing_data = event_data.get('data')
        typing = typing_data.get('typing') if isinstance(typing_data, dict) else None
        if not isinstance(chat_id, str) or not is_saved_chat_id(chat_id) or not isinstance(typing, bool):
            return False
        room = f'chat:{chat_id}'
        if sid not in (get_room_sid_map(sio.manager, '/', room) or {}):
            return False
        sender = await Users.get_user_by_id(user['id'])
        if not sender or not await Chats.has_chat_access(chat_id, sender, permission='write'):
            return False
        await sio.emit(
            'events',
            {
                'chat_id': chat_id,
                'user_id': sender.id,
                'user': {'id': sender.id, 'name': sender.name},
                'shared': True,
                'data': {'type': 'typing', 'data': {'typing': typing}},
            },
            room=room,
            skip_sid=sid,
        )
        return True

    if event_type in {'join', 'leave'}:
        chat_id = data.get('chat_id')
        if not isinstance(chat_id, str) or not is_saved_chat_id(chat_id):
            return False
        if event_type == 'leave':
            if not await untrack_room(sid, f'chat:{chat_id}'):
                return False
        else:
            reader = await Users.get_user_by_id(user['id'])
            if not reader or not await Chats.has_chat_access(chat_id, reader):
                return False
            if not await join_room(sid, f'chat:{chat_id}', reader):
                return False
        await publish_chat_presence(chat_id)
        return True

    if event_type == 'last_read_at':
        read_update = await Chats.update_chat_last_read_at_by_id(data['chat_id'], user['id'])
        if not read_update:
            return
        last_read_at, was_unread = read_update
        response_data = {
            'chat_id': data['chat_id'],
            'last_read_at': last_read_at,
        }
        if was_unread:
            response_data['folder_unread_counts'] = await get_folder_unread_counts(user['id'])

        await sio.emit(
            'events',
            {
                'chat_id': data['chat_id'],
                'data': {
                    'type': 'chat:list',
                    'data': response_data,
                },
            },
            room=f'user:{user["id"]}',
        )
        try:
            from open_webui.utils.timers import cancel_timers_for_chat

            await cancel_timers_for_chat(data['chat_id'], 'chat.read', user['id'])
        except Exception:
            log.exception('Failed to cancel chat.read timers for chat %s', data.get('chat_id'))


def normalize_document_id(document_id: str) -> str:
    """Canonicalize document IDs to prevent auth bypass via prefix variants.

    An underscore-prefixed ID like "note_abc" would skip the authorization
    checks, which key on "note:". Rewrite it back to the colon form so
    those checks always fire and both forms reach the same document.
    """
    if document_id.startswith('note_'):
        document_id = 'note:' + document_id[5:]
    return document_id


def note_rooms(note) -> list[str]:
    pages = normalize_pages(note.data)['pages']
    return [
        f'note:{note.id}',
        f'doc_note:{note.id}',
        *[f'doc_note:{note.id}:page:{page["id"]}:{page.get("generation", 0)}' for page in pages],
    ]


async def close_note(note):
    """Close a deleted note's documents and rooms."""
    await close_changed_note_documents(note, None)
    for room in note_rooms(note):
        await sio.close_room(room)


async def close_changed_note_documents(previous, current):
    remaining = {p['id']: p.get('generation', 0) for p in normalize_pages(current.data)['pages']} if current else {}
    for page in normalize_pages(previous.data)['pages']:
        if remaining.get(page['id']) == page.get('generation', 0):
            continue
        ids = [f'note:{previous.id}:page:{page["id"]}:{page.get("generation", 0)}']
        if len(previous.data['pages']) == 1:
            ids.append(f'note:{previous.id}')
        for document_id in ids:
            async with YDOC_MANAGER.lock(document_id):
                await stop_item_runs(REDIS, document_id)
                await sio.close_room(f'doc_{document_id}')
                for sid in list(await YDOC_MANAGER.get_users(document_id)):
                    await YDOC_MANAGER.remove_user(document_id, sid)
                    await untrack_room(sid, f'doc_{document_id}')
                await YDOC_MANAGER.clear_document(document_id)


async def close_canvas(canvas_id: str):
    """Close a deleted canvas's live document and room."""
    document_id = f'canvas:{canvas_id}'
    async with YDOC_MANAGER.lock(document_id):
        await stop_item_runs(REDIS, document_id)
        await sio.close_room(f'doc_{document_id}')
        for sid in list(await YDOC_MANAGER.get_users(document_id)):
            await YDOC_MANAGER.remove_user(document_id, sid)
            await untrack_room(sid, f'doc_{document_id}')
        await YDOC_MANAGER.clear_document(document_id)


async def get_canvas_for_document(document_id: str, user: dict, permission: str) -> CanvasModel | None:
    config = await Config.get_many('canvas.enable', 'user.permissions')
    if not config.get('canvas.enable'):
        return None
    is_admin = user.get('role') == 'admin'
    if not is_admin and not await has_permission(user['id'], 'features.canvas', config.get('user.permissions')):
        return None
    canvas = await Canvases.get_canvas_by_id(document_id.split(':')[1])
    if canvas and (is_admin or await has_canvas_access(user['id'], canvas, permission)):
        return canvas
    return None


def with_document_lock(handler):
    @wraps(handler)
    async def wrapped(sid, data):
        try:
            async with YDOC_MANAGER.lock(normalize_document_id(data['document_id'])):
                return await handler(sid, data)
        except Exception:
            log.exception('Error in %s', handler.__name__)

    return wrapped


@sio.on('ydoc:document:join')
@with_document_lock
async def ydoc_document_join(sid, data):
    """Handle user joining a document"""
    user = await get_socket_session_user(sid, wait_for_disconnect=False)
    if not user:
        return

    try:
        document_id = normalize_document_id(data['document_id'])

        if document_id.startswith('note:'):
            if not await has_notes_access(user.get('id'), user.get('role')):
                return

            note_id = document_id.split(':')[1]
            note = await Notes.get_note_by_id(note_id)
            if not note:
                log.error(f'Note {note_id} not found')
                return
            page = document_page(note.data, document_id)

            if user.get('role') != 'admin' and not await has_note_access(user.get('id'), note, 'read'):
                log.error(f'User {user.get("id")} does not have access to note {note_id}')
                return
        elif document_id.startswith('canvas:'):
            canvas = await get_canvas_for_document(document_id, user, 'read')
            if not canvas:
                return
        else:
            # Only notes and canvases have access checks, so no other document gets a room.
            return

        user_id = user['id']
        user_name = user.get('name', '')
        raw_color = data.get('user_color')
        user_color = raw_color if isinstance(raw_color, str) and HEX_COLOR.fullmatch(raw_color) else '#000000'

        # Serialise per user so parallel joins cannot exceed the limit
        async with SOCKET_EVENT_LOCKS.setdefault(('user', user_id), asyncio.Lock()):
            user_sids = await get_session_ids_by_user_ids([user_id])
            if sid not in await YDOC_MANAGER.get_users(document_id) and (
                sum([await YDOC_MANAGER.count_documents_for_user(user_sid) for user_sid in user_sids])
                >= YDOC_MANAGER.MAX_DOCUMENTS_PER_USER
            ):
                log.warning('User %s is at the open-document limit. Rejecting join.', user_id)
                return

            log.debug('User %s joining document %s', user_id, document_id)
            await YDOC_MANAGER.add_user(document_id=document_id, user_id=sid)

        reader = await Users.get_user_by_id(user_id)
        if not reader or not await join_room(sid, f'doc_{document_id}', reader):
            await YDOC_MANAGER.remove_user(document_id, sid)
            return
        if document_id.startswith('note:'):

            def set_location() -> bool:
                session = SESSION_POOL.get(sid)
                if not session:
                    return False
                SESSION_POOL[sid] = {
                    **session,
                    'note_locations': {
                        **session.get('note_locations', {}),
                        note_id: {'page_id': page['id'], 'document_id': document_id, 'updated_at': time.time()},
                    },
                }
                return True

            async with SOCKET_EVENT_LOCKS.setdefault(('session', sid), asyncio.Lock()):
                has_session = await asyncio.to_thread(set_location)
            if has_session:
                await publish_note_presence(note_id)

        # Get the Yjs document state
        ydoc = Y.Doc()
        updates = await YDOC_MANAGER.get_updates(document_id)
        for update in updates:
            ydoc.apply_update(bytes(update))
        if document_id.startswith('canvas:') and not updates:
            # Seed from the saved canvas, as a reader's own seed is refused.
            for key in CANVAS_MAPS:
                ydoc.get(key, type=Y.Map).update(canvas.data[key])
            await YDOC_MANAGER.append_to_updates(document_id=document_id, update=list(ydoc.get_update()))

        # Encode the entire document state as an update
        state_update = ydoc.get_update()
        await sio.emit(
            'ydoc:document:state',
            {
                'document_id': document_id,
                'state': list(state_update),  # Convert bytes to list for JSON
                'content': page['content'] if document_id.startswith('note:') else canvas.data,
            },
            room=sid,
        )

        # Notify other users about the new user
        await sio.emit(
            'ydoc:user:joined',
            {
                'document_id': document_id,
                'user_id': user_id,
                'user_name': user_name,
                'user_color': user_color,
            },
            room=f'doc_{document_id}',
            skip_sid=sid,
        )

        if document_id.startswith('canvas:'):
            await publish_canvas_presence(document_id)

        log.debug('User %s successfully joined document %s', user_id, document_id)

    except Exception as e:
        log.error(f'Error in yjs_document_join: {e}')
        await sio.emit('error', {'message': 'Failed to join document'}, room=sid)


async def document_save_handler(document_id, data, user):
    document_id = normalize_document_id(document_id)

    if document_id.startswith('note:'):
        note_id = document_id.split(':')[1]
        note = await Notes.get_note_by_id(note_id)
        if not note:
            log.error(f'Note {note_id} not found')
            return

        if user.get('role') != 'admin' and not await has_note_access(user.get('id'), note, 'write'):
            log.error(f'User {user.get("id")} does not have write access to note {note_id}')
            return

        page = document_page(note.data, document_id)
        if not isinstance(data.get('content'), dict):
            return None
        if data['content'] == page['content']:
            return note
        editor = await Users.get_user_by_id(user['id'])
        if not editor or not await has_access_to_note_files(note, get_content_files(data['content']), editor):
            raise ValueError('Cannot attach files you cannot access')
        saved = await Notes.update_note_by_id(
            note_id,
            NoteUpdateForm(
                data={'content': data['content']},
                page_id=page['id'],
                page_generation=page.get('generation', 0),
            ),
        )
        if saved:
            await sio.emit(
                'events',
                {
                    'data': {
                        'type': 'note:updated',
                        'data': {
                            'id': note_id,
                            'page': get_page(saved.data, page['id']),
                            'updated_at': saved.updated_at,
                        },
                    }
                },
                to=f'note:{note_id}',
            )
        return saved

    if document_id.startswith('canvas:'):
        canvas = await get_canvas_for_document(document_id, user, 'write')
        if not canvas:
            return None
        from open_webui.utils.canvases import read_canvas_data

        # Save the merged live document, not the last sender's snapshot.
        content = await read_canvas_data(canvas)
        if all(content.get(key) == (canvas.data or {}).get(key) for key in ('nodes', 'edges', 'selection')):
            return canvas
        return await Canvases.update_canvas_by_id(canvas.id, data=content)


@sio.on('ydoc:document:state')
@with_document_lock
async def yjs_document_state(sid, data):
    """Send the current state of the Yjs document to the user"""
    try:
        document_id = data['document_id']

        document_id = normalize_document_id(document_id)
        room = f'doc_{document_id}'

        active_session_ids = get_session_ids_from_room(room)

        if sid not in active_session_ids:
            log.warning(f'Session {sid} not in room {room}. Cannot send state.')
            return

        if not await YDOC_MANAGER.document_exists(document_id):
            log.warning(f'Document {document_id} not found')
            return

        # Get the Yjs document state
        ydoc = Y.Doc()
        updates = await YDOC_MANAGER.get_updates(document_id)
        for update in updates:
            ydoc.apply_update(bytes(update))

        # Encode the entire document state as an update
        state_update = ydoc.get_update()

        await sio.emit(
            'ydoc:document:state',
            {
                'document_id': document_id,
                'state': list(state_update),  # Convert bytes to list for JSON
                'sessions': active_session_ids,
            },
            room=sid,
        )
    except Exception as e:
        log.error(f'Error in yjs_document_state: {e}')


@sio.on('ydoc:document:update')
@with_document_lock
async def yjs_document_update(sid, data):
    """Handle Yjs document updates"""
    try:
        document_id = data['document_id']

        document_id = normalize_document_id(document_id)

        # Verify the sender actually joined this document room
        room = f'doc_{document_id}'
        active_session_ids = get_session_ids_from_room(room)
        if sid not in active_session_ids:
            log.warning(f'Session {sid} not in room {room}. Rejecting update.')
            return

        # Verify write permission — room membership only proves read access
        user = await get_socket_session_user(sid, wait_for_disconnect=False)
        if not user:
            return

        if document_id.startswith('note:'):
            if not await has_notes_access(user.get('id'), user.get('role')):
                return

            note_id = document_id.split(':')[1]
            note = await Notes.get_note_by_id(note_id)
            if not note:
                log.error(f'Note {note_id} not found')
                return
            page = document_page(note.data, document_id)

            if user.get('role') != 'admin' and not await has_note_access(user.get('id'), note, 'write'):
                log.warning(f'User {user.get("id")} does not have write access to note {note_id}. Rejecting update.')
                return

            snapshot = data.get('data')
            if isinstance(snapshot, dict) and 'content' in snapshot:
                editor = await Users.get_user_by_id(user['id'])
                if not editor or not await has_access_to_note_files(
                    note, get_content_files(snapshot['content']), editor
                ):
                    await sio.emit('error', {'message': 'Cannot attach files you cannot access'}, room=sid)
                    return
        elif document_id.startswith('canvas:'):
            if not await get_canvas_for_document(document_id, user, 'write'):
                log.warning(f'User {user.get("id")} cannot write to {document_id}. Rejecting update.')
                # Their board shows the edit, so it checks what they may do and starts over.
                await sio.emit(
                    'events',
                    {'data': {'type': 'canvas:access:updated', 'data': {'id': document_id.removeprefix('canvas:')}}},
                    room=sid,
                )
                return

        update = data.get('update')  # List of bytes from frontend

        # The document lock makes initialization first-write-wins across workers.
        # Return the stored state so losing clients never apply their own seed.
        if data.get('initialize'):
            updates = await YDOC_MANAGER.get_updates(document_id)
            if updates:
                ydoc = Y.Doc()
                for stored_update in updates:
                    ydoc.apply_update(bytes(stored_update))
                return list(ydoc.get_update())

        if update:
            user_id = user['id']

            stored = await YDOC_MANAGER.append_to_updates(
                document_id=document_id,
                update=update,  # Convert list of bytes to bytes
            )
            if stored:
                # Broadcast update to all other users in the document
                await sio.emit(
                    'ydoc:document:update',
                    {
                        'document_id': document_id,
                        'user_id': user_id,
                        'update': update,
                        'socket_id': sid,  # Add socket_id to match frontend filtering
                    },
                    room=f'doc_{document_id}',
                    skip_sid=sid,
                )
            else:
                log.warning(f'Update for document {document_id} is invalid or over the size limit. Rejecting update.')

            if data.get('initialize'):
                return update if stored else None

        if data.get('flush'):
            await stop_item_runs(REDIS, document_id)
            saved = await document_save_handler(document_id, data.get('data', {}), user)
            return {'ok': bool(saved)}

        async def debounced_save():
            await asyncio.sleep(0.5)
            async with YDOC_MANAGER.lock(document_id):
                await document_save_handler(document_id, data.get('data', {}), user)
                if not await YDOC_MANAGER.get_users(document_id):
                    await YDOC_MANAGER.clear_document(document_id)
                # A waiting disconnect must see that this save has finished.
                await cleanup_run(REDIS, run_id, document_id)

        if document_id.startswith(('note:', 'canvas:')) and data.get('data'):
            # Only drop the pending save when a new one takes its place.
            # Updates without a content snapshot (the resync a client sends
            # after rejoining a document) would otherwise cancel the pending
            # save without scheduling a replacement, so the edits made just
            # before the resync never reach the database.
            try:
                await stop_item_runs(REDIS, document_id)
            except Exception:
                pass

            run_id, _ = await create_run(REDIS, debounced_save(), document_id)

    except Exception as e:
        log.error(f'Error in yjs_document_update: {e}')
        return {'error': str(e)}


@sio.on('ydoc:document:leave')
@with_document_lock
async def yjs_document_leave(sid, data):
    """Handle user leaving a document"""
    user = await get_socket_session_user(sid, wait_for_disconnect=False)
    if not user:  # authenticated session required (parity with sibling handlers)
        return
    try:
        document_id = normalize_document_id(data['document_id'])

        log.debug('User %s leaving document %s', user['id'], document_id)

        # Remove user from the document
        await YDOC_MANAGER.remove_user(document_id=document_id, user_id=sid)

        await untrack_room(sid, f'doc_{document_id}')

        # Notify other users; user_id is the authenticated identity, not client-supplied
        await sio.emit(
            'ydoc:user:left',
            {'document_id': document_id, 'user_id': user['id']},
            room=f'doc_{document_id}',
        )
        if document_id.startswith('canvas:'):
            await publish_canvas_presence(document_id)

        if document_id.startswith('note:') and not await YDOC_MANAGER.get_users(document_id):
            # The editing session ended: keep the page as it stands in its history.
            await Notes.insert_history_for_document(document_id)

        if not await YDOC_MANAGER.get_users(document_id) and not await has_active_runs(REDIS, document_id):
            log.debug('Cleaning up document %s as no users are left', document_id)
            await YDOC_MANAGER.clear_document(document_id)

    except Exception as e:
        log.error(f'Error in yjs_document_leave: {e}')


def is_valid_yjs_cursor(cursor: Any) -> bool:
    if not isinstance(cursor, dict):
        return False
    for endpoint in ('anchor', 'head'):
        position = cursor.get(endpoint)
        if not isinstance(position, dict):
            return False
        for key in ('type', 'item'):
            ref = position.get(key)
            if ref is None:
                continue
            if not isinstance(ref, dict) or any(
                type(ref.get(field)) is not int or ref.get(field) < 0 for field in ('client', 'clock')
            ):
                return False
        tname = position.get('tname')
        if tname is not None and not isinstance(tname, str):
            return False
        if position.get('type') is None and position.get('item') is None and tname is None:
            return False
    return True


@sio.on('ydoc:awareness:update')
async def yjs_awareness_update(sid, data):
    """Handle awareness updates (cursors, selections, etc.)"""
    user = await get_socket_session_user(sid)
    if not user:  # authenticated session required (parity with sibling handlers)
        return
    try:
        document_id = normalize_document_id(data['document_id'])
        room = f'doc_{document_id}'
        if room not in sio.rooms(sid):  # must have joined the document first
            return
        raw_update = data.get('update')
        if document_id.startswith('canvas:'):
            if raw_update is None:
                update = None
            elif isinstance(raw_update, dict) and all(
                type(raw_update.get(k)) in (int, float) and math.isfinite(raw_update.get(k)) for k in ('x', 'y')
            ):
                update = {'x': raw_update['x'], 'y': raw_update['y']}
            else:
                return
        elif document_id.startswith('note:'):
            if (
                not isinstance(raw_update, list)
                or len(raw_update) > MAX_AWARENESS_UPDATE_BYTES
                or not all(type(byte) is int and 0 <= byte <= 255 for byte in raw_update)
            ):
                return
            try:
                parsed = SOCKETIO_JSON.loads(bytes(raw_update).decode('utf-8'))
            except (UnicodeDecodeError, ValueError):
                return
            if not isinstance(parsed, dict) or len(parsed) != 1:
                return
            state = next(iter(parsed.values()))
            if not isinstance(state, dict):
                return
            raw_user = state.get('user') if isinstance(state.get('user'), dict) else {}
            raw_color = raw_user.get('color')
            color = (
                raw_color if isinstance(raw_color, str) and HEX_COLOR.fullmatch(raw_color) else DEFAULT_AWARENESS_COLOR
            )
            normalized_state: dict[str, Any] = {'user': {'name': user.get('name', ''), 'color': color, 'id': sid}}
            if 'cursor' in state:
                if state['cursor'] is not None and not is_valid_yjs_cursor(state['cursor']):
                    return
                normalized_state['cursor'] = state['cursor']
            update = list(
                SOCKETIO_JSON.dumps({str(zlib.crc32(sid.encode())): normalized_state}, separators=(',', ':')).encode(
                    'utf-8'
                )
            )

            note_id = document_id.split(':')[1]
            cursor = data.get('cursor')
            position = data.get('cursor_position')

            def move_cursor() -> bool:
                session = SESSION_POOL.get(sid)
                location = (session or {}).get('note_locations', {}).get(note_id)
                if (
                    location
                    and location.get('document_id') == document_id
                    and is_valid_yjs_cursor(cursor)
                    and len(dumps_bytes(cursor)) <= 1024
                    and isinstance(position, int)
                    and 0 <= position <= 100_000_000
                ):
                    SESSION_POOL[sid] = {
                        **session,
                        'note_locations': {
                            **session.get('note_locations', {}),
                            note_id: {
                                **location,
                                'cursor': cursor,
                                'cursor_position': position,
                                'updated_at': time.time(),
                            },
                        },
                    }
                    return True
                return False

            async with SOCKET_EVENT_LOCKS.setdefault(('session', sid), asyncio.Lock()):
                is_updated = await asyncio.to_thread(move_cursor)
            if is_updated:
                await publish_note_presence(note_id)
        else:
            return

        # Broadcast to the room; user_id is the authenticated identity, not client-supplied
        await sio.emit(
            'ydoc:awareness:update',
            {'document_id': document_id, 'user_id': user['id'], 'update': update},
            room=room,
            skip_sid=sid,
        )

    except Exception as e:
        log.error(f'Error in yjs_awareness_update: {e}')


@sio.event
async def disconnect(sid, reason=None):
    await encryption.disconnect(sid)
    LOCAL_AUTHENTICATED_SIDS.discard(sid)

    def remove_session() -> dict | None:
        if sid in SESSION_POOL:
            session = SESSION_POOL.get(sid) or {}
            del SESSION_POOL[sid]
            return session
        return None

    def remove_usage() -> None:
        for model_id, connections in list(USAGE_POOL.items()):
            if sid in connections:
                del connections[sid]
                if not connections:
                    del USAGE_POOL[model_id]
                else:
                    USAGE_POOL[model_id] = connections

    async with SOCKET_EVENT_LOCKS.setdefault(('session', sid), asyncio.Lock()):
        session = await asyncio.to_thread(remove_session)
    if session is not None:
        for room in session.get('rooms', []):
            await sio.leave_room(sid, room)
            await publish_room_presence(room)

        # Clean up USAGE_POOL entries for this session
        async with USAGE_POOL_LOCK:
            await asyncio.to_thread(remove_usage)

    await remove_document_session(sid)


async def _make_channel_emitter(request_info):
    """Event emitter that routes pipeline output to a channel message.

    Relays response:completion events to members as message:response:completion
    emissions and saves the message about once a second and as steps complete.
    """
    channel_id = request_info['chat_id'].removeprefix('channel:')
    message_id = request_info['message_id']

    state = {'last_emit_at': 0.0, 'last_save_at': 0.0, 'output': []}
    EMIT_INTERVAL = 0.15  # ~6 updates/sec
    SAVE_INTERVAL = 1.0

    async def _save_message(
        content: str,
        done: bool = False,
        output: list | None = None,
        data: dict | None = None,
    ) -> bool:
        from open_webui.models.messages import MessageForm, Messages

        msg = await Messages.get_message_by_id(message_id, include_thread_replies=False)
        if not msg or msg.channel_id != channel_id:
            return False

        await Messages.update_message_by_id(
            message_id,
            MessageForm(
                content=content,
                data={'output': output, **(data or {})} if output else data,
                meta={'done': True} if done else None,
            ),
        )
        return True

    async def _save_and_emit_message(
        content: str,
        done: bool = False,
        output: list | None = None,
        data: dict | None = None,
    ):
        from open_webui.models.messages import Messages

        if not await _save_message(content, done, output, data):
            return

        message = await Messages.get_message_by_id(message_id)
        if message:
            await sio.emit(
                'events:channel',
                {
                    'channel_id': channel_id,
                    'message_id': message_id,
                    'data': {
                        'type': 'message:update',
                        'data': message.model_dump(),
                    },
                },
                to=f'channel:{channel_id}',
            )

    async def __channel_emitter__(event_data):
        event_type = event_data.get('type')

        if event_type == 'chat:completion':
            data = event_data.get('data', {})
            output = data.get('output')
            content = data.get('content') or get_output_text(output)
            done = data.get('done', False)

            if data.get('error'):
                from open_webui.models.messages import Messages

                msg = await Messages.get_message_by_id(message_id)
                if msg:
                    await _save_and_emit_message(
                        get_output_text(state['output']) or msg.content,
                        output=state['output'],
                        data={'error': {'content': data['error']}},
                    )

            if not content and not output and not done:
                return

            if isinstance(output, list):
                state['output'] = copy.deepcopy(output)

            now = time.time()
            # Snapshots are never throttled; members apply later deltas on top of them.
            if done or isinstance(output, list) or (now - state['last_emit_at']) >= EMIT_INTERVAL:
                state['last_emit_at'] = now
                await _save_and_emit_message(content, done, state['output'])

        elif event_type == 'response:completion':
            from open_webui.utils.response import handle_responses_streaming_event

            data = event_data.get('data', {})
            state['output'], _ = handle_responses_streaming_event(data, state['output'])
            await sio.emit(
                'events:channel',
                {
                    'channel_id': channel_id,
                    'message_id': message_id,
                    'data': {
                        'type': 'message:response:completion',
                        'data': {'id': message_id, 'event': data},
                    },
                },
                to=f'channel:{channel_id}',
            )

            # Tools publish the saved message with their own emitter, so it must be current while they run.
            now = time.time()
            if data.get('type') == 'response.output_item.done' or now - state['last_save_at'] >= SAVE_INTERVAL:
                state['last_save_at'] = now
                await _save_message(get_output_text(state['output']), output=state['output'])

        elif event_type == 'chat:runs:cancel' and event_data.get('data', {}).get('output'):
            output = event_data['data']['output']
            await _save_and_emit_message(get_output_text(output), True, output)

        elif event_type in ('files', 'chat:message:files'):
            from open_webui.models.messages import Messages

            files = event_data.get('data', {}).get('files', [])
            if not files:
                return

            msg = await Messages.get_message_by_id(message_id)
            if not msg or msg.channel_id != channel_id:
                return

            existing_files = (msg.data or {}).get('files')
            for file in files:
                if isinstance(file, dict) and file.get('id'):
                    file['url'] = file['id']
                    await Channels.add_file_to_channel_by_id(channel_id, file['id'], msg.user_id)
                    await Channels.set_file_message_id_in_channel_by_id(channel_id, file['id'], message_id)

            if isinstance(existing_files, list):
                files.extend(existing_files)

            await _save_and_emit_message(
                get_output_text(state['output']) or msg.content, output=state['output'], data={'files': files}
            )

        elif event_type == 'chat:message:error':
            error = event_data.get('data', {}).get('error', {})
            error_content = error.get('content', 'An error occurred') if isinstance(error, dict) else str(error)
            await _save_and_emit_message(
                f'Error: {error_content}', done=True, data={'error': {'content': error_content}}
            )

    return __channel_emitter__


async def get_event_emitter(request_info, update_db=True):
    from open_webui.utils.chat import get_temporary_chat

    redis = get_redis_client(async_mode=True) if is_temporary_chat_id(request_info.get('chat_id')) else None

    # Channel mode: route pipeline output to channel message updates
    if (request_info.get('chat_id') or '').startswith('channel:'):
        return await _make_channel_emitter(request_info)

    async def __event_emitter__(event_data):
        user_id = request_info['user_id']
        chat_id = request_info['chat_id']
        message_id = request_info['message_id']
        internal = request_info.get('internal') is True
        save_to_chat = update_db and message_id and is_saved_chat_id(chat_id)

        if internal and event_data.get('type') == 'notification':
            return

        if event_data.get('type') == 'chat:active' and is_saved_chat_id(chat_id):
            pending_approval_ids = await ChatMessages.get_chat_ids_with_pending_approval([chat_id])
            event_data = {
                **event_data,
                'data': {
                    **(event_data.get('data') or {}),
                    'pending_approval': chat_id in pending_approval_ids,
                    **({'folder_unread_counts': await get_folder_unread_counts(user_id)} if not internal else {}),
                },
            }

        room = f'user:{user_id}'
        if is_temporary_chat_id(chat_id):
            owner = await get_temporary_chat(redis, chat_id)
            room = owner['session_id'] if owner and owner['user_id'] == user_id else request_info.get('session_id')
            if not room or await get_user_id_from_session_pool(room) != user_id:
                return
        if event_data.get('type') != 'chat:messages':
            await sio.emit(
                'events',
                {
                    'chat_id': chat_id,
                    'message_id': message_id,
                    # The page shows no notifications for these.
                    **({'internal': True} if internal or request_info.get('subagent') else {}),
                    'data': event_data,
                },
                room=room,
            )

        if not internal and is_saved_chat_id(chat_id):
            event_type = event_data.get('type')
            shared_event = None
            if event_type in {
                'chat:messages',
                'chat:active',
                'status',
                'source',
                'citation',
                'files',
                'embeds',
                'chat:message:error',
                'chat:runs:cancel',
                'chat:message:follow_ups',
                'response:completion',
            }:
                shared_event = event_data
            elif event_type == 'chat:completion':
                data = event_data.get('data') or {}
                keys = {
                    'done',
                    'error',
                    'usage',
                    'finish_reason',
                    'content',
                    'selected_model_id',
                    'sources',
                    'output',
                    'sequence',
                }
                shared_event = {'type': event_type, 'data': {key: value for key, value in data.items() if key in keys}}
            if shared_event:
                await sio.emit(
                    'events',
                    {
                        'chat_id': chat_id,
                        'message_id': message_id,
                        'user_id': user_id,
                        'shared': True,
                        'data': shared_event,
                    },
                    room=f'chat:{chat_id}',
                    skip_sid=request_info.get('session_id'),
                )

        if save_to_chat:
            event_type = event_data.get('type')

            if event_type == 'status':
                await Chats.add_message_status_to_chat_by_id_and_message_id(
                    request_info['chat_id'],
                    request_info['message_id'],
                    event_data.get('data', {}),
                )

            elif event_type == 'message':
                message = await Chats.get_message_by_id_and_message_id(
                    request_info['chat_id'],
                    request_info['message_id'],
                )

                if message:
                    content = message.get('content', '')
                    content += event_data.get('data', {}).get('content', '')

                    await Chats.upsert_message_to_chat_by_id_and_message_id(
                        request_info['chat_id'],
                        request_info['message_id'],
                        {
                            'content': content,
                        },
                    )

            elif event_type == 'replace':
                content = event_data.get('data', {}).get('content', '')

                await Chats.upsert_message_to_chat_by_id_and_message_id(
                    request_info['chat_id'],
                    request_info['message_id'],
                    {
                        'content': content,
                    },
                )

            elif event_type == 'embeds':
                event_payload = event_data.get('data', {})
                embeds = event_payload.get('embeds', [])

                if not event_payload.get('replace', False):
                    existing_embeds = await Chats.get_message_metadata(chat_id, message_id, 'embeds')
                    if isinstance(existing_embeds, list):
                        embeds.extend(existing_embeds)

                await Chats.upsert_message_to_chat_by_id_and_message_id(
                    chat_id,
                    message_id,
                    {
                        'embeds': embeds,
                    },
                    touch=False,
                )

            elif event_type == 'files':
                files = event_data.get('data', {}).get('files', [])
                existing_files = await Chats.get_message_metadata(chat_id, message_id, 'files')
                if isinstance(existing_files, list):
                    files.extend(existing_files)

                await Chats.upsert_message_to_chat_by_id_and_message_id(
                    chat_id,
                    message_id,
                    {
                        'files': files,
                    },
                    touch=False,
                )

            elif event_type in ('source', 'citation'):
                data = event_data.get('data', {})
                if data.get('type') is None:
                    sources = await Chats.get_message_metadata(chat_id, message_id, 'sources')
                    if not isinstance(sources, list):
                        sources = []
                    sources.append(data)

                    await Chats.upsert_message_to_chat_by_id_and_message_id(
                        chat_id,
                        message_id,
                        {
                            'sources': sources,
                        },
                        touch=False,
                    )

    if 'user_id' in request_info and 'chat_id' in request_info and 'message_id' in request_info:
        return __event_emitter__
    else:
        return None


async def get_user_chat_session_id(user_id: str, chat_id: str) -> str | None:
    now = time.time()
    async for batch in get_session_pool_batches():
        for session_id, session in batch:
            if (
                session
                and session.get('id') == user_id
                and f'chat:{chat_id}' in (session.get('rooms') or [])
                and now - session.get('last_seen_at', 0) <= SESSION_POOL_TIMEOUT
            ):
                return session_id
    return None


async def get_event_call(request_info):
    from open_webui.utils.chat import get_temporary_chat

    redis = get_redis_client(async_mode=True) if is_temporary_chat_id(request_info.get('chat_id')) else None

    async def __event_caller__(event_data):
        session_id = request_info['session_id']
        chat_id = request_info['chat_id']
        message_id = request_info['message_id']
        if is_temporary_chat_id(request_info['chat_id']):
            owner = await get_temporary_chat(redis, request_info['chat_id'])
            if owner and owner['user_id'] == request_info['user_id']:
                session_id = request_info['session_id'] = owner['session_id']

        if request_info.get('internal') is True and 'session_id' not in (event_data.get('data') or {}):
            # The page only answers for its open chat.
            metas = await Chats.get_chat_metas_by_chat_ids([chat_id], include_archived=True)
            if not metas:
                return {'error': 'Client session disconnected.'}
            chat_id, message_id = metas[0]['parent_chat_id'], metas[0]['parent_message_id']
            if f'chat:{chat_id}' not in (
                (await asyncio.to_thread(SESSION_POOL.get, session_id) or {}).get('rooms') or []
            ):
                session_id = await get_user_chat_session_id(request_info['user_id'], chat_id)

        # session_id is client-supplied; only the requesting user's own live session may be targeted.
        session = await asyncio.to_thread(SESSION_POOL.get, session_id)
        if (
            session is None
            and isinstance(session_id, str)
            and session_id
            and ':' not in session_id  # Synthetic backend session IDs contain a colon.
            and request_info.get('internal') is not True
            and request_info.get('user_id')
            and is_saved_chat_id(chat_id)
        ):
            next_session_id = await get_user_chat_session_id(request_info['user_id'], chat_id)
            if next_session_id is not None:
                session_id = request_info['session_id'] = next_session_id
                session = await asyncio.to_thread(SESSION_POOL.get, session_id)
        if session is None or session.get('id') != request_info.get('user_id'):
            log.warning(f'Event caller: session {session_id} not owned by requesting user or disconnected')
            return {'error': 'Client session disconnected.'}
        if 'session_id' in (event_data.get('data') or {}) and event_data['data']['session_id'] != session_id:
            event_data = {**event_data, 'data': {**event_data['data'], 'session_id': session_id}}

        is_input_request = event_data.get('type') in {
            'confirmation',
            'input',
            'request:user_input',
            'request:elicitation',
        }
        interaction_id = str(uuid4()) if is_input_request else None
        timeout = WEBSOCKET_EVENT_CALLER_TIMEOUT
        if event_data.get('type') in ('request:user_input', 'request:elicitation') or (
            event_data.get('type') == 'confirmation' and (event_data.get('data') or {}).get('tool_call')
        ):
            data = dict(event_data.get('data') or {})
            timeout_ms = data.get('timeout_ms', 120_000)
            if isinstance(timeout_ms, bool) or not isinstance(timeout_ms, int):
                timeout_ms = 120_000
            timeout = min(max(timeout_ms / 1000, 60), 240)
            if WEBSOCKET_EVENT_CALLER_TIMEOUT is not None and WEBSOCKET_EVENT_CALLER_TIMEOUT > 0:
                timeout = min(timeout, WEBSOCKET_EVENT_CALLER_TIMEOUT)
        if interaction_id:
            event_data = {**event_data, 'data': {**(event_data.get('data') or {}), 'interaction_id': interaction_id}}

        can_resume = (
            is_input_request
            and 'session_id' not in (event_data.get('data') or {})
            and (is_saved_chat_id(request_info['chat_id']) or is_temporary_chat_id(request_info['chat_id']))
        )
        try:
            async with asyncio.timeout(timeout):
                while True:
                    call_task = asyncio.create_task(
                        sio.call(
                            'events',
                            {
                                'chat_id': chat_id,
                                'message_id': message_id,
                                'data': event_data,
                            },
                            to=session_id,
                            timeout=None,
                        )
                    )
                    try:
                        while (
                            not call_task.done()
                            and await get_user_id_from_session_pool(session_id) == request_info['user_id']
                        ):
                            await asyncio.wait({call_task}, timeout=1)
                        if call_task.done():
                            return call_task.result()
                    finally:
                        call_task.cancel()
                        await asyncio.gather(call_task, return_exceptions=True)
                    log.warning('Event caller: session %s disconnected before answering', session_id)
                    if not can_resume:
                        return {'error': 'Client session disconnected.'}
                    try:
                        async with asyncio.timeout(60):
                            while True:
                                # Redis session scans are synchronous; keep them off the event loop.
                                if is_temporary_chat_id(request_info['chat_id']):
                                    owner = await get_temporary_chat(redis, request_info['chat_id'])
                                    next_session_id = (
                                        owner['session_id']
                                        if owner and owner['user_id'] == request_info['user_id']
                                        else None
                                    )
                                    if await get_user_id_from_session_pool(next_session_id) != request_info['user_id']:
                                        next_session_id = None
                                else:
                                    next_session_id = await get_user_chat_session_id(request_info['user_id'], chat_id)
                                if next_session_id is not None:
                                    session_id = request_info['session_id'] = next_session_id
                                    break
                                await asyncio.sleep(1)
                    except TimeoutError:
                        return {'error': 'Client session disconnected.'}
        except (TimeoutError, socketio.exceptions.TimeoutError):
            log.warning(f'Event caller timed out for session {session_id}')
            return {'error': 'Event call timed out. The browser tab may be inactive or closed.'}
        finally:
            if interaction_id:
                await sio.emit(
                    'events',
                    {
                        'chat_id': chat_id,
                        'message_id': message_id,
                        'data': {'type': 'request:interaction:done', 'data': {'interaction_id': interaction_id}},
                    },
                    to=session_id,
                )

    if 'session_id' in request_info and 'chat_id' in request_info and 'message_id' in request_info:
        return __event_caller__
    else:
        return None


get_event_caller = get_event_call


from open_webui.socket.comments import register_comment_events

register_comment_events(sio, get_socket_session_user)
