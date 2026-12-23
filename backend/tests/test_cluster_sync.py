"""Run with PYTHONPATH=backend python -m unittest discover -s backend/tests.

Requires redis-server. CLUSTER_TEST_DATABASE_URL may point to an empty, disposable PostgreSQL database.
"""

import asyncio
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from redis.asyncio import Redis
from sqlalchemy.exc import IntegrityError

scratch = tempfile.TemporaryDirectory()
root = Path(scratch.name)
with patch.dict(
    os.environ,
    DATA_DIR=str(root),
    DATABASE_URL=os.getenv('CLUSTER_TEST_DATABASE_URL', f'sqlite:///{root}/test.db'),
    WEBUI_SECRET_KEY=uuid4().hex,
    ENABLE_DB_MIGRATIONS='false',
    ENABLE_PERSISTENT_CONFIG='true',
    ENABLE_TOOL_SERVERS='true',
    OFFLINE_MODE='true',
    REDIS_URL='',
    WEBSOCKET_MANAGER='',
    CORS_ALLOW_ORIGIN='http://localhost',
):
    from open_webui.internal.db import async_engine, engine
    from open_webui.models import cluster as revisions
    from open_webui.models.config import Config
    from open_webui.routers import audio, configs, functions, retrieval
    from open_webui.utils import cluster, models
    from open_webui.utils.cache import cached
    from open_webui.utils.oauth import OAuthClientManager, encrypt_data


def setUpModule():
    if not shutil.which('redis-server'):
        raise unittest.SkipTest('redis-server is required')
    if not os.getenv('CLUSTER_TEST_DATABASE_URL') and engine.url.database != str(root / 'test.db'):
        raise RuntimeError('The application was initialized before the test database was selected')
    revisions.ClusterRevision.__table__.create(engine, checkfirst=True)
    Config.__table__.create(engine, checkfirst=True)


def tearDownModule():
    engine.dispose()
    scratch.cleanup()


class ClusterTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        socket = root / 'redis.sock'
        server = subprocess.Popen(
            [
                'redis-server',
                '--port',
                '0',
                '--unixsocket',
                str(socket),
                '--dir',
                str(root),
                '--save',
                '',
                '--appendonly',
                'no',
            ],
            stdout=subprocess.DEVNULL,
        )
        self.addCleanup(server.wait, 5)
        self.addCleanup(server.terminate)
        async with asyncio.timeout(5):
            while not socket.exists():
                await asyncio.sleep(0.01)
        self.redis = Redis(unix_socket_path=str(socket), decode_responses=True)
        self.addAsyncCleanup(self.redis.aclose)
        self.addAsyncCleanup(async_engine.dispose)
        self.enterContext(patch.object(revisions, 'REDIS_KEY_PREFIX', uuid4().hex))
        self.a, self.b = FastAPI(), FastAPI()
        for name, app in [('a', self.a), ('b', self.b)]:
            app.state.instance_id = name
            app.state.redis = self.redis
            app.state.startup_complete = True
            app.state.MODELS = cluster.CachedRedisDict('models', f'unix://{socket}')
            app.state.BASE_MODELS = []
            app.state.BASE_MODELS_SNAPSHOT = None
            app.state.TOOLS = {'old': True}
            app.state.oauth_client_manager = OAuthClientManager(app)
            await cluster.write_node_heartbeat(app, probe=False)

    async def listen(self, app):
        task = asyncio.create_task(cluster.cluster_sync_listener(app))

        async def stop():
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

        self.addAsyncCleanup(stop)
        async with asyncio.timeout(3):
            while not cluster.get_cluster_state(app).pubsub_connected:
                await asyncio.sleep(0.01)

    async def test_monotonic_revisions(self):
        changes = await asyncio.gather(
            *(
                revisions.record_mutation(
                    {'domains': ['models' if i % 2 else 'tools'], 'reason': str(i)}, clear_base_models=i == 1
                )
                for i in range(10)
            )
        )
        rev, domains, last = await revisions.read_revisions()
        self.assertEqual(rev, 10)
        self.assertEqual(last, max(changes, key=lambda m: m['revision']))
        self.assertEqual(last['base_revision'], changes[1]['revision'])
        for domain in ('models', 'tools'):
            self.assertEqual(domains[domain], max(m['revision'] for m in changes if domain in m['domains']))

    async def test_redis_outage_and_first_heartbeat(self):
        await Config.upsert({'tool_server.connections': []})
        self.b.state.oauth_client_manager.clients['mcp:removed'] = {}
        self.b.state.cluster_state.last_heartbeat_at = None
        with (
            patch.object(self.redis, 'pipeline', side_effect=ConnectionError),
            patch.object(self.redis, 'publish', side_effect=ConnectionError),
        ):
            await cluster.notify_cluster_change(self.a, ['tool_servers'])
            status = await cluster.get_cluster_status(self.a)
            self.assertFalse(status['redis_connected'])
            self.assertEqual(status['summary']['degraded_nodes'], 1)
            self.assertEqual(status['summary']['synced_nodes'], 0)
        self.assertTrue(await cluster.reconcile_cluster_drift(self.b))
        self.assertFalse(self.b.state.oauth_client_manager.clients)
        self.assertFalse(await cluster.reconcile_cluster_drift(self.b))

    async def test_failed_oauth_read_retries_without_losing_the_old_registry(self):
        await Config.upsert({'tool_server.connections': []})
        manager = self.b.state.oauth_client_manager
        manager.clients['mcp:old'] = {}
        rev = await cluster.notify_cluster_change(self.a, ['tool_servers'])
        with (
            patch.object(Config, 'get', side_effect=RuntimeError('database unavailable')),
            self.assertLogs(cluster.log, 'ERROR'),
        ):
            result = await cluster.apply_cluster_sync(self.b, ['tool_servers'], revision=rev)
        self.assertFalse(result['ok'])
        self.assertIn('mcp:old', manager.clients)
        self.assertEqual(self.b.state.cluster_state.domain_revisions['tool_servers'], 0)
        await cluster.notify_cluster_change(self.b, ['tools'])
        self.assertTrue(self.b.state.cluster_state.last_sync_error)
        await cluster.reconcile_cluster_drift(self.b)
        self.assertFalse(manager.clients)
        self.assertIsNone(self.b.state.cluster_state.last_sync_error)

    async def test_targeted_sync_isolated_and_origin_runs_once(self):
        await self.listen(self.a)
        await self.listen(self.b)
        result = await cluster.trigger_cluster_force_sync(self.a, ['tools'], target_node_id='a')
        self.assertTrue(result['converged'])
        self.assertFalse(self.a.state.TOOLS)
        self.assertFalse(await cluster.reconcile_cluster_drift(self.b))
        self.assertIn('old', self.b.state.TOOLS)
        self.assertEqual((await revisions.read_revisions())[0], 0)
        self.assertEqual(self.a.state.cluster_state.sync_count, 1)
        with self.assertRaises(HTTPException):
            await cluster.trigger_cluster_force_sync(self.a, ['tools'], target_node_id='gone')
        result = await cluster.trigger_cluster_force_sync(self.a, ['tools'])
        self.assertTrue(result['converged'])
        self.assertFalse(self.b.state.TOOLS)
        self.assertEqual(self.a.state.cluster_state.sync_count, 2)
        self.assertEqual(self.b.state.cluster_state.sync_count, 1)

    async def test_missed_command_cannot_be_acknowledged_by_an_unrelated_write(self):
        async def unrelated_write(redis, message):
            await revisions.record_mutation({'domains': ['functions']}, clear_base_models=False)
            await cluster.apply_cluster_sync(self.b, ['functions'], revision=2)

        with patch.object(cluster, '_redis_publish', unrelated_write):
            result = await cluster.trigger_cluster_force_sync(self.a, ['tools'], wait_timeout_s=0)
        self.assertFalse(result['converged'])
        self.assertEqual(result['acknowledged_nodes'], 1)
        self.assertEqual(result['expected_nodes'], 2)
        self.assertIn('old', self.b.state.TOOLS)
        self.assertTrue(await cluster.reconcile_cluster_drift(self.b))
        self.assertFalse(self.b.state.TOOLS)

    async def test_remote_force_bypasses_stale_shared_models(self):
        await self.listen(self.b)
        self.a.state.MODELS.set({'old': {'id': 'old'}})
        await self.redis.set(models.BASE_MODELS_CACHE_KEY, '[{"id":"old"}]')
        result = await cluster.trigger_cluster_force_sync(self.a, ['models'], target_node_id='b')
        self.assertTrue(result['converged'])
        self.assertFalse(self.b.state.MODELS)
        self.assertIn('old', self.a.state.MODELS)
        with (
            patch.object(Config, 'get_many', return_value={'models.base_models_cache': True}),
            patch.object(models, 'get_all_base_models', return_value=[]) as fetch,
        ):
            self.assertEqual(await models.get_all_models(cluster._make_internal_request(self.b)), [])
        fetch.assert_awaited_once()

    async def test_pipe_toggle_drops_cached_base_models_on_both_nodes(self):
        await self.listen(self.b)
        await self.redis.set(models.BASE_MODELS_CACHE_KEY, '[{"id":"pipe"}]')
        self.a.state.MODELS.set({'pipe': {'id': 'pipe'}})
        self.assertIn('pipe', self.b.state.MODELS)
        pipe = SimpleNamespace(id='pipe', name='pipe', type='pipe', is_active=True)
        self.enterContext(patch.object(functions.Functions, 'get_function_by_id', return_value=pipe))
        self.enterContext(
            patch.object(
                functions.Functions,
                'update_function_by_id',
                return_value=SimpleNamespace(**(vars(pipe) | {'is_active': False})),
            )
        )
        for attr in ('build_event', 'schedule_webhook_dispatch', 'publish_event', 'dispatch_event_functions'):
            self.enterContext(patch.object(functions, attr))
        await functions.toggle_function_by_id(cluster._make_internal_request(self.a), 'pipe', None, None)
        async with asyncio.timeout(3):
            while self.b.state.cluster_state.domain_revisions['models'] < 1:
                await asyncio.sleep(0.01)
        with (
            patch.object(Config, 'get_many', return_value={'models.base_models_cache': True}),
            patch.object(models, 'get_all_base_models', return_value=[]) as fetch,
        ):
            for app in (self.a, self.b):
                self.assertFalse(app.state.MODELS)
                self.assertEqual(await models.get_all_models(cluster._make_internal_request(app)), [])
        self.assertEqual(fetch.await_count, 2)

    async def test_stale_inflight_registry_cannot_overwrite_new_generation(self):
        entered, release = asyncio.Event(), asyncio.Event()

        async def pause(*args):
            entered.set()
            await release.wait()
            return []

        self.enterContext(patch.object(Config, 'get_many', return_value={}))
        self.enterContext(patch.object(models, 'get_all_base_models', return_value=[{'id': 'm', 'name': 'model'}]))
        self.enterContext(patch.object(models, 'heal_router_models', return_value=[]))
        self.enterContext(patch.object(models.Functions, 'get_active_function_ids_by_type', return_value=[]))
        self.enterContext(patch.object(models.Functions, 'get_function_valves_by_ids', return_value={}))
        self.enterContext(patch.object(models.Functions, 'get_functions_by_ids', side_effect=pause))
        self.enterContext(
            patch.object(
                models.Models,
                'get_all_models',
                side_effect=[[], [SimpleNamespace(id='m', base_model_id=None, is_active=False)]],
            )
        )
        reader = asyncio.create_task(models.get_all_models(cluster._make_internal_request(self.b)))
        await asyncio.wait_for(entered.wait(), 3)
        await models.invalidate_models_cache(cluster._make_internal_request(self.a))
        await cluster.reconcile_cluster_drift(self.b)
        release.set()
        self.assertEqual(await reader, [])
        self.assertFalse(self.a.state.MODELS)
        self.assertFalse(self.b.state.MODELS)

    async def test_import_applies_runtime_models_on_writer(self):
        app = self.a
        app.state.ef = app.state.faster_whisper_model = 'old'
        app.state.rf = None
        data = {
            'rag.embedding_engine': '',
            'rag.embedding_model': 'new-ef',
            'audio.stt.engine': '',
            'audio.stt.whisper_model': 'new-audio',
        }
        with (
            patch.object(configs, 'publish_event', AsyncMock()),
            patch.object(retrieval, 'get_ef', return_value='new-ef'),
            patch.object(audio, 'set_faster_whisper_model', return_value='new-audio'),
            patch.object(cluster, 'USE_SLIM', False),
        ):
            await configs.import_config(
                cluster._make_internal_request(app), configs.ImportConfigForm(config=data), None
            )
        self.assertEqual(app.state.ef, 'new-ef')
        self.assertEqual(app.state.faster_whisper_model, 'new-audio')
        self.assertFalse(await cluster.reconcile_cluster_drift(app))

    async def test_clearing_provider_cache_during_fetch(self):
        entered, release = asyncio.Event(), asyncio.Event()

        @cached(key_builder=lambda f, value: 'models')
        async def fetch(value):
            entered.set()
            await release.wait()
            return value

        reader = asyncio.create_task(fetch('old'))
        await entered.wait()
        await fetch.cache.clear()
        release.set()
        await reader
        self.assertEqual(await fetch('new'), 'new')

    async def test_late_write_before_peer_receives_invalidation(self):
        await models.invalidate_models_cache(cluster._make_internal_request(self.a))
        self.a.state.MODELS.set({'current': {'id': 'current'}})
        self.b.state.MODELS.set({'removed': {'id': 'removed'}})
        self.a.state.MODELS.invalidate_local_cache()
        self.assertEqual(self.a.state.MODELS.keys(), ['current'])
        await cluster.reconcile_cluster_drift(self.b)
        self.assertEqual(self.b.state.MODELS.keys(), ['current'])

    async def test_mcp_rotation_and_removal(self):
        await self.listen(self.b)
        manager = self.b.state.oauth_client_manager
        blob = encrypt_data(
            {
                'client_id': 'original',
                'scope': 'read',
                'resource': 'https://example.org/',
                'redirect_uris': ['https://example.org/callback'],
            }
        )
        for i, scope in enumerate(('read', 'read write', None), start=1):
            connections = (
                []
                if not scope
                else [
                    dict(
                        url='https://example.org/',
                        path='',
                        type='mcp',
                        auth_type='oauth_2.1_static',
                        key=None,
                        config={},
                        info={
                            'id': 'example',
                            'oauth_client_id': f'id-{i}',
                            'oauth_client_secret': f'secret-{i}',
                            'oauth_scope': scope,
                            'oauth_client_info': blob,
                        },
                    )
                ]
            )
            form = configs.ToolServersConfigForm(TOOL_SERVER_CONNECTIONS=connections)
            with patch.object(configs, 'publish_event', AsyncMock()):
                await configs.set_tool_servers_config(cluster._make_internal_request(self.a), form, None)
            async with asyncio.timeout(3):
                while self.b.state.cluster_state.domain_revisions['tool_servers'] < i:
                    await asyncio.sleep(0.01)
            if scope:
                client = await manager.ensure_client_from_config('mcp:example')
                self.assertEqual(client.client_id, f'id-{i}')
                self.assertEqual(client.client_secret, f'secret-{i}')
                self.assertEqual(manager.clients['mcp:example']['client_info'].scope, scope)
            else:
                self.assertNotIn('mcp:example', manager.clients)
                self.assertIsNone(await manager.ensure_client_from_config('mcp:example'))

    async def test_standalone_sync(self):
        self.a.state.redis = None
        self.a.state.MODELS = {'old': {}}
        await models.invalidate_models_cache(cluster._make_internal_request(self.a))
        self.assertFalse(self.a.state.MODELS)
        result = await cluster.trigger_cluster_force_sync(self.a, ['tools'])
        self.assertTrue(result['converged'])
        self.assertEqual(result['cluster']['mode'], 'standalone')
        self.assertEqual(result['cluster']['domain_revisions']['tools'], 2)
        self.assertFalse(self.a.state.TOOLS)

    async def test_revision_error_rolls_back_settings(self):
        key = f'test.{uuid4().hex}'
        with patch.object(revisions, 'REDIS_KEY_PREFIX', None), self.assertRaises(IntegrityError):
            await cluster.save_cluster_config(self.a, {key: 'new'}, ['config'], reason='test')
        self.assertIsNone(await Config.get(key))
        self.assertEqual((await revisions.read_revisions())[0], 0)

    async def test_failed_reload_does_not_advance_domain(self):
        self.a.state.faster_whisper_model = 'old'
        with (
            patch.object(audio, 'set_faster_whisper_model', side_effect=RuntimeError('load failed')),
            patch.object(cluster, 'USE_SLIM', False),
            self.assertLogs(cluster.log, 'ERROR'),
        ):
            await cluster.save_cluster_config(
                self.a, {'audio.stt.engine': '', 'audio.stt.whisper_model': 'new'}, ['audio'], reason='test'
            )
        self.assertEqual(self.a.state.cluster_state.domain_revisions['audio'], 0)
        with (
            patch.object(audio, 'set_faster_whisper_model', return_value='new'),
            patch.object(cluster, 'USE_SLIM', False),
        ):
            self.assertTrue(await cluster.reconcile_cluster_drift(self.a))
        self.assertEqual(self.a.state.faster_whisper_model, 'new')
        self.assertEqual(self.a.state.cluster_state.domain_revisions['audio'], 1)
