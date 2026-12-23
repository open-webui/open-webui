"""Cluster discovery, health checks and cache invalidation."""

from __future__ import annotations

import asyncio
import logging
import os
import socket
import time
from collections import deque
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from open_webui.env import (
    CLUSTER_HEARTBEAT_INTERVAL,
    CLUSTER_NODE_TTL,
    DEPLOYMENT_ID,
    REDIS_KEY_PREFIX,
    USE_SLIM,
    VERSION,
    WEBSOCKET_MANAGER,
)
from open_webui.models.cluster import read_revisions, record_mutation
from open_webui.models.config import Config
from open_webui.socket.utils import CachedRedisDict, RedisDict
from open_webui.utils.json_codec import JSONCodec, dumps_bytes
from starlette.datastructures import Headers

log = logging.getLogger(__name__)

SYNC_DOMAINS: tuple[str, ...] = (
    'models',
    'tool_servers',
    'machines',
    'tools',
    'functions',
    'oauth',
    'retrieval',
    'audio',
    'config',
)

CLUSTER_SYNC_CHANNEL = f'{REDIS_KEY_PREFIX}:cluster:sync'
CLUSTER_NODES_INDEX_KEY = f'{REDIS_KEY_PREFIX}:cluster:nodes'
CLUSTER_NODE_KEY_PREFIX = f'{REDIS_KEY_PREFIX}:cluster:node'

CLUSTER_PUBSUB_RECONNECT_INTERVAL = 1.0
CLUSTER_PUBSUB_MAX_RECONNECT_INTERVAL = 30.0


@dataclass
class ClusterNodeState:
    node_id: str
    hostname: str = field(default_factory=socket.gethostname)
    pid: int = field(default_factory=os.getpid)
    version: str = VERSION
    deployment_id: str = DEPLOYMENT_ID
    started_at: float = field(default_factory=time.time)
    applied_revision: int = 0
    local_revision: int = 0
    completed_commands: deque[str] = field(default_factory=lambda: deque(maxlen=128))
    base_revision: int = 0
    errors: dict[str, str] = field(default_factory=dict)
    domain_revisions: dict[str, int] = field(default_factory=lambda: {d: 0 for d in SYNC_DOMAINS})
    last_sync_at: float | None = None
    last_sync_duration_ms: float | None = None
    last_sync_reason: str | None = None
    last_sync_error: str | None = None
    sync_count: int = 0
    pubsub_connected: bool = False
    last_heartbeat_at: float | None = None
    db_ok: bool = True
    db_latency_ms: float | None = None
    redis_ok: bool = False
    redis_latency_ms: float | None = None
    sync_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


def get_cluster_state(app: FastAPI) -> ClusterNodeState:
    state = getattr(app.state, 'cluster_state', None)
    if state is None:
        node_id = getattr(app.state, 'instance_id', None) or str(uuid4())
        state = ClusterNodeState(node_id=node_id)
        app.state.cluster_state = state
    return state


def _make_internal_request(app: FastAPI) -> Request:
    return Request(
        {
            'type': 'http',
            'asgi.version': '3.0',
            'asgi.spec_version': '2.0',
            'method': 'GET',
            'path': '/internal/cluster-sync',
            'query_string': b'',
            'headers': Headers({}).raw,
            'client': ('127.0.0.1', 0),
            'server': ('127.0.0.1', 80),
            'scheme': 'http',
            'app': app,
        }
    )


def _node_key(node_id: str) -> str:
    return f'{CLUSTER_NODE_KEY_PREFIX}:{node_id}'


def _normalize_domains(domains: list[str] | tuple[str, ...] | None) -> list[str]:
    if not domains:
        return list(SYNC_DOMAINS)
    resolved: list[str] = []
    for item in domains:
        if item == 'all':
            return list(SYNC_DOMAINS)
        if item in SYNC_DOMAINS and item not in resolved:
            resolved.append(item)
    return resolved


def _safe_cache_count(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, CachedRedisDict):
        # Avoid blocking sync Redis I/O inside async heartbeat reporting.
        return len(value._cache)
    if isinstance(value, RedisDict):
        return 0
    try:
        return len(value)
    except TypeError:
        return 0


def _collect_local_cache_counts(app: FastAPI) -> dict[str, int]:
    oauth_clients = getattr(getattr(app.state, 'oauth_client_manager', None), 'clients', None)
    return {
        'models': _safe_cache_count(getattr(app.state, 'MODELS', None)),
        'tool_servers': _safe_cache_count(getattr(app.state, 'TOOL_SERVERS', None)),
        'machines': _safe_cache_count(getattr(app.state, 'MACHINES', None)),
        'oauth_clients': _safe_cache_count(oauth_clients),
        'tools': _safe_cache_count(getattr(app.state, 'TOOLS', None)),
        'functions': _safe_cache_count(getattr(app.state, 'FUNCTIONS', None)),
    }


async def _probe_dependencies(app: FastAPI) -> tuple[bool, float | None, bool, float | None]:
    db_ok = False
    db_latency_ms: float | None = None
    try:
        from open_webui.internal.db import engine
        from sqlalchemy import text

        t0 = time.perf_counter()

        def _ping_db():
            with engine.connect() as conn:
                conn.execute(text('SELECT 1'))

        await asyncio.to_thread(_ping_db)
        db_latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        db_ok = True
    except Exception as e:
        log.debug('Cluster heartbeat DB probe failed: %s', e)

    redis = getattr(app.state, 'redis', None)
    redis_ok = False
    redis_latency_ms: float | None = None
    if redis is not None:
        try:
            t0 = time.perf_counter()
            pong = await redis.ping()
            if pong is not False:
                redis_latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                redis_ok = True
        except Exception as e:
            log.debug('Cluster heartbeat Redis probe failed: %s', e)

    return db_ok, db_latency_ms, redis_ok, redis_latency_ms


async def _redis_publish(redis: Any, payload: dict[str, Any]) -> None:
    encoded = dumps_bytes(payload)
    if hasattr(redis, 'nodes_manager'):
        await redis.execute_command('PUBLISH', CLUSTER_SYNC_CHANNEL, encoded)
    else:
        await redis.publish(CLUSTER_SYNC_CHANNEL, encoded)


async def _clear_models_local(app: FastAPI, revision: int, base_revision: int, *, targeted: bool) -> None:
    from open_webui.routers import ollama, openai
    from open_webui.utils.images.connections import get_synced_image_models
    from open_webui.utils.videos.connections import get_synced_video_models

    for fn in (
        openai.get_all_models,
        openai.get_tether_models,
        ollama.get_all_models,
        get_synced_image_models,
        get_synced_video_models,
    ):
        cache = getattr(fn, 'cache', None)
        if cache is not None:
            await cache.clear()

    state = get_cluster_state(app)
    base_revision = max(base_revision, state.base_revision)
    reset_base = targeted or base_revision > state.base_revision
    if reset_base:
        app.state.BASE_MODELS = []
        state.base_revision = base_revision
        app.state.bypass_base_models_cache = targeted

    app.state.model_cache_generation = getattr(app.state, 'model_cache_generation', 0) + 1
    for attr in ('MODELS', 'OPENAI_MODELS', 'OLLAMA_MODELS'):
        if attr != 'MODELS' and not reset_base:
            continue
        store = getattr(app.state, attr, None)
        if isinstance(store, CachedRedisDict):
            store.select_generation(revision if attr == 'MODELS' else base_revision, bypass_shared=targeted)
        elif isinstance(store, dict):
            store.clear()


async def _sync_tool_servers_local(app: FastAPI, *, refetch_upstream: bool = False) -> None:
    from open_webui.utils.tools import get_tool_servers, set_tool_servers

    app.state.TOOL_SERVERS_RETRY_AFTER = None
    request = _make_internal_request(app)
    if refetch_upstream or getattr(app.state, 'redis', None) is None:
        await set_tool_servers(request, strict=True)
    else:
        await get_tool_servers(request, strict=True)

    oauth_client_manager = getattr(app.state, 'oauth_client_manager', None)
    if oauth_client_manager is not None and hasattr(oauth_client_manager, 'sync_from_config'):
        await oauth_client_manager.sync_from_config()


async def _sync_machines_local(app: FastAPI, *, refetch_upstream: bool = False) -> None:
    from open_webui.utils.tools import get_machines, set_machines

    request = _make_internal_request(app)
    if refetch_upstream or getattr(app.state, 'redis', None) is None:
        await set_machines(request)
    else:
        await get_machines(request)


async def _sync_tools_local(app: FastAPI) -> None:
    tools = getattr(app.state, 'TOOLS', None)
    if isinstance(tools, dict):
        tools.clear()
    tool_contents = getattr(app.state, 'TOOL_CONTENTS', None)
    if isinstance(tool_contents, dict):
        tool_contents.clear()
    if hasattr(app.state, 'tool_search_embedding_cache'):
        app.state.tool_search_embedding_cache = None


async def _sync_functions_local(app: FastAPI) -> None:
    functions = getattr(app.state, 'FUNCTIONS', None)
    if isinstance(functions, dict):
        functions.clear()
    function_contents = getattr(app.state, 'FUNCTION_CONTENTS', None)
    if isinstance(function_contents, dict):
        function_contents.clear()


async def _sync_oauth_local(app: FastAPI) -> None:
    oauth_manager = getattr(app.state, 'oauth_manager', None)
    if oauth_manager is not None and hasattr(oauth_manager, 'reload'):
        await oauth_manager.reload()

    oauth_client_manager = getattr(app.state, 'oauth_client_manager', None)
    if oauth_client_manager is not None and hasattr(oauth_client_manager, 'sync_from_config'):
        await oauth_client_manager.sync_from_config()


async def _sync_retrieval_local(app: FastAPI, *, force: bool = False) -> None:
    from open_webui.retrieval.utils import RERANKING_RELOAD_LOCK, get_local_reranking_model
    from open_webui.routers.retrieval import (
        EMBEDDING_CONFIG_KEYS,
        RERANKING_CONFIG_KEYS,
        _embedding_reload_lock,
        get_local_embedding_model,
        load_embedding_model,
        load_reranking_model,
    )

    if hasattr(app.state, 'tool_search_embedding_cache'):
        app.state.tool_search_embedding_cache = None

    with suppress(Exception):
        from open_webui.retrieval import external

        external._store_list_cache.clear()

    async with _embedding_reload_lock:
        emb_config = await Config.get_many(*EMBEDDING_CONFIG_KEYS)
        emb_sig = (emb_config.get('rag.embedding_engine', ''), emb_config.get('rag.embedding_model', ''))
        local_ef_model = get_local_embedding_model(emb_config)
        if (
            force
            or getattr(app.state, '_cluster_ef_signature', None) != emb_sig
            or getattr(app.state, 'ef_model_name', None) != local_ef_model
        ):
            if local_ef_model is not None or getattr(app.state, 'ef', None) is not None:
                await load_embedding_model(app, emb_config)
                if local_ef_model is not None and app.state.ef is None:
                    raise RuntimeError('Failed to load local embedding model')
            else:
                app.state.ef_model_name = None
            app.state._cluster_ef_signature = emb_sig

    async with RERANKING_RELOAD_LOCK:
        rerank_config = await Config.get_many(*RERANKING_CONFIG_KEYS)
        rerank_sig = (
            rerank_config.get('rag.reranking_engine', ''),
            rerank_config.get('rag.reranking_model', ''),
            bool(rerank_config.get('rag.enable_hybrid_search', False)),
            bool(rerank_config.get('rag.bypass_embedding_and_retrieval', False)),
        )
        local_rf_model = get_local_reranking_model(rerank_config)
        if (
            force
            or getattr(app.state, '_cluster_rf_signature', None) != rerank_sig
            or getattr(app.state, 'rf_model_name', None) != local_rf_model
        ):
            if local_rf_model is not None or getattr(app.state, 'rf', None) is not None:
                await load_reranking_model(app, rerank_config)
                if local_rf_model is not None and app.state.rf is None:
                    raise RuntimeError('Failed to load local reranking model')
            else:
                app.state.rf_model_name = None
            app.state._cluster_rf_signature = rerank_sig


async def _sync_audio_local(app: FastAPI, *, force: bool = False) -> None:
    from open_webui.config import WHISPER_MODEL_AUTO_UPDATE
    from open_webui.routers.audio import _whisper_reload_lock, set_faster_whisper_model

    async with _whisper_reload_lock:
        audio_config = await Config.get_many('audio.stt.engine', 'audio.stt.whisper_model')
        engine = audio_config.get('audio.stt.engine', '')
        whisper_model = audio_config.get('audio.stt.whisper_model', '')
        audio_sig = (engine, whisper_model)

        if (
            not force
            and getattr(app.state, '_cluster_audio_signature', None) == audio_sig
            and (engine != '' or getattr(app.state, 'faster_whisper_model_name', None) == whisper_model)
        ):
            return

        app.state.faster_whisper_model = None
        app.state.faster_whisper_model_name = None
        if engine == '' and not USE_SLIM:
            if whisper_model:
                app.state.faster_whisper_model = await asyncio.to_thread(
                    set_faster_whisper_model, whisper_model, WHISPER_MODEL_AUTO_UPDATE
                )
                app.state.faster_whisper_model_name = whisper_model
        app.state._cluster_audio_signature = audio_sig


async def _sync_config_local(app: FastAPI) -> None:
    if hasattr(app.state, 'tool_search_embedding_cache'):
        app.state.tool_search_embedding_cache = None
    with suppress(Exception):
        from open_webui.retrieval import external

        external._store_list_cache.clear()


async def _apply_domain_sync(app: FastAPI, domain: str, *, force: bool, opts: dict[str, Any]) -> None:
    if domain == 'models':
        await _clear_models_local(
            app, opts['revision'], opts.get('base_revision', 0), targeted=opts.get('targeted', False)
        )
    elif domain == 'tool_servers':
        app.state.tool_servers_revision = opts['revision']
        await _sync_tool_servers_local(app, refetch_upstream=bool(opts.get('refetch_upstream', False)))
    elif domain == 'machines':
        app.state.machines_revision = opts['revision']
        await _sync_machines_local(app, refetch_upstream=bool(opts.get('refetch_upstream', False)))
    elif domain == 'tools':
        if not opts.get('origin'):
            await _sync_tools_local(app)
    elif domain == 'functions':
        if not opts.get('origin'):
            await _sync_functions_local(app)
    elif domain == 'oauth':
        await _sync_oauth_local(app)
    elif domain == 'retrieval':
        await _sync_retrieval_local(app, force=force)
    elif domain == 'audio':
        await _sync_audio_local(app, force=force)
    elif domain == 'config':
        await _sync_config_local(app)


async def apply_cluster_sync(
    app: FastAPI,
    domains: list[str] | tuple[str, ...] | None = None,
    *,
    revision: int | None = None,
    domain_revisions: dict[str, int] | None = None,
    reason: str = 'cluster_sync',
    force: bool = False,
    options: dict[str, Any] | None = None,
    publish_heartbeat: bool = True,
) -> dict[str, Any]:
    """Apply invalidations/reloads for the requested domains on this node."""
    state = get_cluster_state(app)
    resolved_domains = _normalize_domains(domains)
    opts = options or {}

    async with state.sync_lock:
        command_id = opts.get('command_id')
        if command_id and command_id in state.completed_commands:
            return {
                'ok': True,
                'domains': resolved_domains,
                'errors': {},
                'duration_ms': 0,
                'applied_revision': state.applied_revision,
            }
        t0 = time.perf_counter()
        errors: dict[str, str] = {}

        for domain in resolved_domains:
            try:
                current = state.domain_revisions[domain]
                target = int(domain_revisions.get(domain, 0) if domain_revisions is not None else revision or 0)
                if revision is not None and target <= current and not force:
                    continue
                await _apply_domain_sync(app, domain, force=force, opts={**opts, 'revision': max(target, current)})
                state.domain_revisions[domain] = max(current, target)
                state.errors.pop(domain, None)
            except Exception as e:
                log.error('Cluster sync failed for domain %s (%s)', domain, type(e).__name__)
                errors[domain] = state.errors[domain] = type(e).__name__

        duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        state.last_sync_at = time.time()
        state.last_sync_duration_ms = duration_ms
        state.last_sync_reason = reason
        state.sync_count += 1

        if command_id and not errors:
            state.completed_commands.append(command_id)
        state.last_sync_error = '; '.join(f'{k}: {v}' for k, v in state.errors.items()) or None
        state.applied_revision = max(state.domain_revisions.values())

    if publish_heartbeat:
        await write_node_heartbeat(app, probe=False)

    return {
        'ok': not errors,
        'domains': resolved_domains,
        'errors': errors,
        'duration_ms': duration_ms,
        'applied_revision': state.applied_revision,
    }


async def _new_mutation(
    app: FastAPI, domains: list[str], reason: str, *, clear_base_models: bool, updates: dict | None = None
) -> dict:
    state = get_cluster_state(app)
    mutation = {
        'domains': domains,
        'source_node_id': state.node_id,
        'source_hostname': state.hostname,
        'reason': reason,
        'timestamp': time.time(),
    }
    if getattr(app.state, 'redis', None) is None:
        if updates is not None:
            await Config.upsert(updates)
        state.local_revision += 1
        return {
            **mutation,
            'revision': state.local_revision,
            'base_revision': state.local_revision if clear_base_models else state.base_revision,
        }
    return await record_mutation(mutation, clear_base_models=clear_base_models, updates=updates)


async def save_cluster_config(
    app: FastAPI, updates: dict, domains: list[str], *, reason: str, clear_base_models: bool = False
) -> int:
    """Commit settings and their revision together, before notifying workers."""
    mutation = await _new_mutation(app, domains, reason, clear_base_models=clear_base_models, updates=updates)
    return await _propagate_change(app, mutation)


async def notify_cluster_change(
    app: FastAPI,
    domains: list[str] | tuple[str, ...],
    *,
    reason: str = 'mutation',
    options: dict[str, Any] | None = None,
) -> int:
    """Persist the change before any fallible cache I/O, then apply it on the writer and peers."""
    resolved = _normalize_domains(domains)
    if not resolved:
        return get_cluster_state(app).applied_revision
    clear_base = 'functions' in resolved or bool((options or {}).get('clear_base_models'))
    mutation = await _new_mutation(app, resolved, reason, clear_base_models=clear_base)
    return await _propagate_change(app, mutation)


async def _propagate_change(app: FastAPI, mutation: dict) -> int:
    revision = mutation['revision']
    opts = {'base_revision': mutation['base_revision']}
    await apply_cluster_sync(
        app,
        mutation['domains'],
        revision=revision,
        reason=mutation['reason'],
        options={**opts, 'origin': True, 'refetch_upstream': True},
    )
    redis = getattr(app.state, 'redis', None)
    if redis is not None:
        try:
            await _redis_publish(redis, {**mutation, 'action': 'sync', 'options': opts})
        except Exception as e:
            log.warning('Cluster broadcast failed for revision %s, heartbeat will reconcile: %s', revision, e)

    return revision


def _ack_key(command_id: str) -> str:
    return f'{REDIS_KEY_PREFIX}:cluster:ack:{command_id}'


async def _run_force_command(app: FastAPI, command: dict) -> bool:
    redis = getattr(app.state, 'redis', None)
    result = await apply_cluster_sync(
        app,
        command['domains'],
        revision=command['revision'],
        domain_revisions=command.get('domain_revisions'),
        reason=command['reason'],
        force=True,
        options={**command['options'], 'command_id': command['command_id']},
    )
    if redis is not None and result['ok']:
        key = _ack_key(command['command_id'])
        await redis.sadd(key, get_cluster_state(app).node_id)
        await redis.expire(key, 120)
    return result['ok']


async def trigger_cluster_force_sync(
    app: FastAPI,
    domains: list[str] | tuple[str, ...] | None = None,
    *,
    target_node_id: str | None = None,
    wait_timeout_s: float = 5.0,
    reason: str = 'manual_force_sync',
) -> dict[str, Any]:
    state = get_cluster_state(app)
    resolved = _normalize_domains(domains)
    t0 = time.perf_counter()
    redis = getattr(app.state, 'redis', None)
    status = await get_cluster_status(app, probe_local=False)
    if redis is not None and (not status['redis_connected'] or not state.db_ok):
        raise HTTPException(503, 'Cluster state is unavailable')
    expected = {node['node_id'] for node in status['nodes']}
    if target_node_id is not None:
        if target_node_id not in expected:
            raise HTTPException(404, 'Unknown cluster node')
        expected = {target_node_id}
        # A targeted refresh must not make the rest of the cluster appear behind.
        revision = status['cluster_revision']
        domain_revisions = status['domain_revisions']
        base_revision = (status['last_mutation'] or {}).get('base_revision', state.base_revision)
    else:
        mutation = await _new_mutation(app, resolved, reason, clear_base_models='models' in resolved)
        revision = mutation['revision']
        domain_revisions = dict.fromkeys(resolved, revision)
        base_revision = mutation['base_revision']

    command = {
        'action': 'sync',
        'command_id': uuid4().hex,
        'source_node_id': state.node_id,
        'target_node_id': target_node_id,
        'domains': resolved,
        'revision': revision,
        'domain_revisions': domain_revisions,
        'reason': reason,
        'force': True,
        'options': {'base_revision': base_revision, 'targeted': target_node_id is not None, 'refetch_upstream': True},
    }
    if redis is not None and (target_node_id is None or target_node_id != state.node_id):
        await _redis_publish(redis, command)
    if state.node_id in expected:
        converged = await _run_force_command(app, command)
    else:
        converged = False

    acknowledged = {state.node_id} if converged else set()
    if redis is not None:
        deadline = time.monotonic() + wait_timeout_s
        while True:
            members = await redis.smembers(_ack_key(command['command_id']))
            acknowledged = {m.decode() if isinstance(m, bytes) else m for m in members}
            converged = expected <= acknowledged
            if converged or time.monotonic() >= deadline:
                break
            await asyncio.sleep(0.08)

    status = await get_cluster_status(app, probe_local=False)
    return {
        'status': True if redis is not None else converged,
        'revision': revision,
        'domains': resolved,
        'target_node_id': target_node_id,
        'converged': converged,
        'acknowledged_nodes': len(expected & acknowledged),
        'expected_nodes': len(expected),
        'elapsed_ms': round((time.perf_counter() - t0) * 1000.0, 2),
        'cluster': status,
    }


def _build_local_node_payload(app: FastAPI, now: float) -> dict[str, Any]:
    state = get_cluster_state(app)
    redis_configured = getattr(app.state, 'redis', None) is not None
    startup_complete = bool(getattr(app.state, 'startup_complete', False))

    if (
        not startup_complete
        or not state.db_ok
        or (redis_configured and (not state.redis_ok or not state.pubsub_connected))
    ):
        node_status = 'degraded'
    elif state.last_sync_error:
        node_status = 'degraded'
    else:
        node_status = 'healthy'

    return {
        'node_id': state.node_id,
        'hostname': state.hostname,
        'pid': state.pid,
        'version': state.version,
        'deployment_id': state.deployment_id,
        'started_at': state.started_at,
        'last_heartbeat_at': now,
        'status': node_status,
        'startup_complete': startup_complete,
        'db_ok': state.db_ok,
        'db_latency_ms': state.db_latency_ms,
        'redis_ok': state.redis_ok,
        'redis_latency_ms': state.redis_latency_ms,
        'pubsub_connected': state.pubsub_connected,
        'websocket_manager': 'redis' if WEBSOCKET_MANAGER == 'redis' else 'local',
        'replication': {
            'applied_revision': state.applied_revision,
            'domain_revisions': dict(state.domain_revisions),
            'last_sync_at': state.last_sync_at,
            'last_sync_duration_ms': state.last_sync_duration_ms,
            'last_sync_reason': state.last_sync_reason,
            'last_sync_error': state.last_sync_error,
            'sync_count': state.sync_count,
        },
        'caches': _collect_local_cache_counts(app),
    }


async def write_node_heartbeat(app: FastAPI, *, probe: bool = True) -> dict[str, Any]:
    state = get_cluster_state(app)
    if probe:
        db_ok, db_ms, redis_ok, redis_ms = await _probe_dependencies(app)
        state.db_ok = db_ok
        state.db_latency_ms = db_ms
        state.redis_ok = redis_ok
        state.redis_latency_ms = redis_ms

    now = time.time()
    state.last_heartbeat_at = now
    payload = _build_local_node_payload(app, now)

    redis = getattr(app.state, 'redis', None)
    if redis is not None:
        try:
            pipe = redis.pipeline(transaction=False)
            pipe.set(_node_key(state.node_id), JSONCodec.dumps(payload), ex=CLUSTER_NODE_TTL)
            pipe.zadd(CLUSTER_NODES_INDEX_KEY, {state.node_id: now})
            await pipe.execute()
        except Exception as e:
            log.warning('Failed to publish cluster heartbeat: %s', e)
            state.redis_ok = False
            state.redis_latency_ms = None
            payload = _build_local_node_payload(app, now)

    return payload


async def deregister_cluster_node(app: FastAPI) -> None:
    redis = getattr(app.state, 'redis', None)
    if redis is None:
        return
    state = get_cluster_state(app)
    try:
        pipe = redis.pipeline(transaction=False)
        pipe.delete(_node_key(state.node_id))
        pipe.zrem(CLUSTER_NODES_INDEX_KEY, state.node_id)
        await pipe.execute()
    except Exception as e:
        log.debug('Failed to deregister cluster node %s on shutdown: %s', state.node_id, e)


async def reconcile_cluster_drift(app: FastAPI) -> bool:
    """Recover missed messages even when Redis was down throughout a mutation."""
    if getattr(app.state, 'redis', None) is None:
        return False
    state = get_cluster_state(app)
    cluster_rev, cluster_domains, last = await read_revisions()
    lagging_domains = [d for d in SYNC_DOMAINS if cluster_domains.get(d, 0) > state.domain_revisions[d]]
    if not lagging_domains:
        return False

    log.info(
        'Cluster drift detected on node %s (applied=%s, cluster=%s, domains=%s); self-healing.',
        state.node_id,
        state.applied_revision,
        cluster_rev,
        lagging_domains,
    )
    await apply_cluster_sync(
        app,
        lagging_domains,
        revision=cluster_rev,
        domain_revisions=cluster_domains,
        reason='drift_self_heal',
        force=False,
        options={'base_revision': (last or {}).get('base_revision', 0), 'refetch_upstream': True},
        publish_heartbeat=False,
    )
    return True


async def _handle_pubsub_message(app: FastAPI, state: ClusterNodeState, message: dict[str, Any]) -> None:
    if message.get('type') != 'message':
        return
    try:
        cmd = JSONCodec.loads(message['data'])
        if cmd.get('action') != 'sync':
            return
        target = cmd.get('target_node_id')
        if target and target != state.node_id:
            return
        force = bool(cmd.get('force', False))
        if cmd.get('source_node_id') == state.node_id:
            return
        if force:
            await _run_force_command(app, cmd)
            return

        await apply_cluster_sync(
            app,
            cmd.get('domains'),
            revision=cmd.get('revision'),
            reason=cmd.get('reason', 'pubsub_sync'),
            force=force,
            options=cmd.get('options'),
            publish_heartbeat=True,
        )
    except Exception as e:
        log.exception('Error handling cluster sync message: %s', e)


async def cluster_sync_listener(app: FastAPI) -> None:
    """Subscribe to Redis pub/sub for immediate cross-node cache invalidation and force sync."""
    redis = app.state.redis
    state = get_cluster_state(app)
    reconnect_interval = CLUSTER_PUBSUB_RECONNECT_INTERVAL

    while True:
        pubsub = None
        try:
            if hasattr(redis, 'initialize'):
                await redis.initialize()

            pubsub = redis.pubsub()
            await pubsub.subscribe(CLUSTER_SYNC_CHANNEL)
            state.pubsub_connected = True
            reconnect_interval = CLUSTER_PUBSUB_RECONNECT_INTERVAL

            # Immediately catch up on any mutations missed while disconnected.
            with suppress(Exception):
                await reconcile_cluster_drift(app)
                await write_node_heartbeat(app, probe=False)

            async for message in pubsub.listen():
                await _handle_pubsub_message(app, state, message)
            log.warning('Cluster sync pub/sub listener stopped. Retrying.')
        except asyncio.CancelledError:
            state.pubsub_connected = False
            raise
        except Exception as e:
            state.pubsub_connected = False
            log.warning('Cluster sync pub/sub listener failed (%s). Retrying.', e)
        finally:
            state.pubsub_connected = False
            if pubsub is not None:
                with suppress(Exception):
                    await pubsub.aclose()

        await asyncio.sleep(reconnect_interval)
        reconnect_interval = min(reconnect_interval * 2, CLUSTER_PUBSUB_MAX_RECONNECT_INTERVAL)


async def cluster_heartbeat_loop(app: FastAPI) -> None:
    """Periodically publish node health/replication state and self-heal any missed pub/sub events."""
    while True:
        try:
            await reconcile_cluster_drift(app)
            await write_node_heartbeat(app, probe=True)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning('Cluster heartbeat iteration failed: %s', e)
        await asyncio.sleep(CLUSTER_HEARTBEAT_INTERVAL)


async def _fetch_redis_cluster_nodes(
    redis: Any,
    local_node_id: str,
    local_payload: dict[str, Any],
) -> list[dict[str, Any]]:
    raw_ids = await redis.zrange(CLUSTER_NODES_INDEX_KEY, 0, -1)
    node_ids = [nid.decode('utf-8') if isinstance(nid, bytes) else str(nid) for nid in raw_ids]
    if local_node_id not in node_ids:
        node_ids.append(local_node_id)

    raw_nodes: list[dict[str, Any]] = []
    expired_ids: list[str] = []
    if node_ids:
        pipe = redis.pipeline(transaction=False)
        for nid in node_ids:
            pipe.get(_node_key(nid))
        values = await pipe.execute()
        for nid, raw in zip(node_ids, values):
            if nid == local_node_id:
                raw_nodes.append(local_payload)
            elif raw:
                try:
                    raw_nodes.append(JSONCodec.loads(raw))
                except Exception:
                    expired_ids.append(nid)
            else:
                expired_ids.append(nid)

    if expired_ids:
        with suppress(Exception):
            await redis.zrem(CLUSTER_NODES_INDEX_KEY, *expired_ids)

    if not any(n.get('node_id') == local_node_id for n in raw_nodes):
        raw_nodes.append(local_payload)

    return raw_nodes


def _enrich_node_status(
    node: dict[str, Any],
    *,
    current_node_id: str,
    cluster_revision: int,
    domain_revisions: dict[str, int],
    now: float,
    stale_threshold: float,
) -> dict[str, Any]:
    rep = node.get('replication') or {}
    applied_rev = int(rep.get('applied_revision', 0))
    node_domains = rep.get('domain_revisions') or {}
    lagging_domains = [d for d, rev in domain_revisions.items() if rev > int(node_domains.get(d, 0))]
    revision_lag = max(0, cluster_revision - applied_rev)
    hb_at = float(node.get('last_heartbeat_at') or now)
    heartbeat_age_s = round(max(0.0, now - hb_at), 1)

    if heartbeat_age_s > stale_threshold:
        sync_state, node_status = 'stale', 'stale'
    elif rep.get('last_sync_error') or not node.get('db_ok'):
        sync_state, node_status = 'error', 'degraded'
    elif revision_lag > 0 or lagging_domains:
        sync_state, node_status = 'lagging', node.get('status', 'healthy')
    else:
        sync_state, node_status = 'synced', node.get('status', 'healthy')

    return {
        **node,
        'status': node_status,
        'is_current': node.get('node_id') == current_node_id,
        'revision_lag': revision_lag,
        'lagging_domains': lagging_domains,
        'sync_state': sync_state,
        'heartbeat_age_s': heartbeat_age_s,
    }


async def get_cluster_status(app: FastAPI, *, probe_local: bool = True) -> dict[str, Any]:
    """Return cluster-wide health and replication status across all discovered nodes."""
    state = get_cluster_state(app)
    redis = getattr(app.state, 'redis', None)
    now = time.time()

    local_payload = await write_node_heartbeat(app, probe=probe_local)

    cluster_revision = state.applied_revision
    domain_revisions = dict(state.domain_revisions)
    raw_nodes = [local_payload]
    last_mutation = (
        {
            'revision': state.applied_revision,
            'domains': [d for d, rev in domain_revisions.items() if rev == state.applied_revision and rev > 0],
            'source_node_id': state.node_id,
            'source_hostname': state.hostname,
            'reason': state.last_sync_reason,
            'timestamp': state.last_sync_at,
        }
        if state.applied_revision > 0
        else None
    )
    redis_connected = False

    if redis is not None:
        try:
            cluster_revision, revisions, last_mutation = await read_revisions()
            domain_revisions = {d: revisions.get(d, 0) for d in SYNC_DOMAINS}
        except Exception as e:
            log.warning('Failed to read cluster revisions: %s', e)
            state.db_ok = False
            local_payload.update(status='degraded', db_ok=False)
        try:
            raw_nodes = await _fetch_redis_cluster_nodes(redis, state.node_id, local_payload)
            redis_connected = True
        except Exception as e:
            log.warning('Failed to fetch cluster status from Redis: %s', e)
            state.redis_ok = False
            local_payload.update(status='degraded', redis_ok=False, redis_latency_ms=None, pubsub_connected=False)

    stale_threshold = max(CLUSTER_HEARTBEAT_INTERVAL * 2.5, 25.0)
    enriched_nodes = [
        _enrich_node_status(
            node,
            current_node_id=state.node_id,
            cluster_revision=cluster_revision,
            domain_revisions=domain_revisions,
            now=now,
            stale_threshold=stale_threshold,
        )
        for node in raw_nodes
    ]
    if redis is not None and not redis_connected:
        enriched_nodes[0]['sync_state'] = 'error'
    enriched_nodes.sort(key=lambda n: (not n['is_current'], n.get('hostname', ''), n.get('node_id', '')))

    summary = {
        'total_nodes': len(enriched_nodes),
        'healthy_nodes': sum(1 for n in enriched_nodes if n['status'] == 'healthy'),
        'synced_nodes': sum(1 for n in enriched_nodes if n['sync_state'] == 'synced'),
        'lagging_nodes': sum(1 for n in enriched_nodes if n['sync_state'] == 'lagging'),
        'degraded_nodes': sum(1 for n in enriched_nodes if n['status'] != 'healthy'),
    }

    return {
        'mode': 'clustered' if redis is not None else 'standalone',
        'redis_configured': redis is not None,
        'redis_connected': redis_connected,
        'websocket_manager': 'redis' if WEBSOCKET_MANAGER == 'redis' else 'local',
        'current_node_id': state.node_id,
        'cluster_revision': cluster_revision,
        'domain_revisions': domain_revisions,
        'last_mutation': last_mutation,
        'domains': list(SYNC_DOMAINS),
        'heartbeat_interval_s': CLUSTER_HEARTBEAT_INTERVAL,
        'node_ttl_s': CLUSTER_NODE_TTL,
        'summary': summary,
        'nodes': enriched_nodes,
        'server_time': now,
    }
