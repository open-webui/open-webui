"""Regression tests for the Redis-backed JWT revocation check.

The backend has no in-tree pytest harness, so this file loads the real
``open_webui/utils/auth.py`` and replaces the external state it reads at module
and call time (environment, auth/config models, MFA helpers, Redis client) with
small in-memory stand-ins. The functions under test are executed unchanged.

A revoked token is only known to be revoked through Redis, so an unreadable
revocation store must never produce the same answer as a store that confirms
the token is not revoked.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import types
from datetime import timedelta
from pathlib import Path

import pytest
import redis

AUTH_FILE = Path(__file__).resolve().parents[1] / 'open_webui' / 'utils' / 'auth.py'
USER_ID = 'user-revoked-0001'
REDIS_PREFIX = 'open-webui'
AUTH_ROW = types.SimpleNamespace(session_stamp='stamp-1', active=True, mfa=None)
DISCONNECTED: list[str] = []


async def _disconnect_user_sessions(user_id: str) -> None:
    DISCONNECTED.append(user_id)


def _module(name, is_package=False, **attrs):
    mod = types.ModuleType(name)
    if is_package:
        mod.__path__ = []
    for key, value in attrs.items():
        setattr(mod, key, value)
    sys.modules[name] = mod
    return mod


def _install_stubs():
    """Replace only the external dependencies that auth.py imports."""
    _module('open_webui', is_package=True)
    _module(
        'open_webui.env',
        ENABLE_OTEL=False,
        ENABLE_PASSWORD_VALIDATION=False,
        LICENSE_BLOB=None,
        PASSWORD_HASH_ALGORITHM='bcrypt',
        PASSWORD_VALIDATION_HINT='',
        WEBUI_AUTH_TRUSTED_EMAIL_HEADER='',
        PASSWORD_VALIDATION_REGEX_PATTERN=re.compile(r'.*'),
        REDIS_KEY_PREFIX=REDIS_PREFIX,
        STATIC_DIR=Path('/srv/open-webui/static'),
        TRUSTED_SIGNATURE_KEY=b'',
        WEBUI_SECRET_KEY='test-secret-key-0123456789abcdef',
        pk=types.SimpleNamespace(verify=lambda signature, payload: True),
    )
    _module(
        'open_webui.constants',
        ERROR_MESSAGES=types.SimpleNamespace(
            INVALID_TOKEN='Invalid token',
            UNAUTHORIZED='Unauthorized',
            PASSWORD_TOO_LONG='Password too long',
            ACCESS_PROHIBITED='Access prohibited',
            INVALID_PASSWORD=lambda hint: 'Invalid password',
        ),
    )

    _module('open_webui.models', is_package=True)
    _module(
        'open_webui.models.users',
        Users=types.SimpleNamespace(
            get_user_by_id=lambda user_id: types.SimpleNamespace(id=user_id, email='user@example.com', role='user'),
            update_last_active_by_id=lambda user_id: None,
            get_user_by_api_key=lambda api_key: None,
        ),
    )
    _module(
        'open_webui.models.auths',
        Auths=types.SimpleNamespace(get_auth_by_id=lambda auth_id: None),
    )
    _module(
        'open_webui.models.config',
        Config=types.SimpleNamespace(
            get_many=lambda *keys, **kwargs: {key: None for key in keys},
            get=lambda key, default=None, **kwargs: default,
            default_value=lambda key, default=None: default,
        ),
    )
    _module(
        'open_webui.models.auth_sessions',
        AuthSessions=types.SimpleNamespace(get=lambda session_id: None),
    )

    _module('open_webui.utils', is_package=True)

    async def get_auth(user_id):
        return AUTH_ROW

    async def get_mfa_config():
        return types.SimpleNamespace(ENABLE_MFA=False)

    def is_mfa_required(auth_method, config):
        return False

    _module(
        'open_webui.utils.mfa',
        get_auth=get_auth,
        get_mfa_config=get_mfa_config,
        is_mfa_required=is_mfa_required,
    )
    _module('open_webui.utils.access_control', has_permission=lambda *args, **kwargs: True)
    _module(
        'open_webui.utils.misc',
        parse_duration=lambda *args, **kwargs: None,
        add_or_update_system_message=lambda text, messages, append=False: messages,
        get_content_from_message=lambda message: message.get('content') if isinstance(message, dict) else '',
    )
    _module('open_webui.utils.json_codec', JSONCodec=json)
    _module('open_webui.socket', is_package=True)
    _module('open_webui.socket.main', disconnect_user_sessions=_disconnect_user_sessions)


class RedisUp:
    """Reachable Redis holding the persisted revocation entries."""

    def __init__(self, entries=None):
        self.entries = entries or {}
        self.set_calls: list[tuple[str, str, int]] = []

    async def get(self, key):
        return self.entries.get(key)

    async def set(self, key, value, ex=None):
        self.set_calls.append((key, value, ex))
        self.entries[key] = value.encode() if isinstance(value, str) else value
        return True


class RedisDown:
    """Redis outage: every read and write raises the client's ConnectionError."""

    def __init__(self):
        self.set_calls: list[tuple[str, str, int]] = []

    async def get(self, key):
        raise redis.exceptions.ConnectionError('Error connecting to redis: connection refused')

    async def set(self, key, value, ex=None):
        self.set_calls.append((key, value, ex))
        raise redis.exceptions.ConnectionError('Error connecting to redis: connection refused')


class ReadFaultWriteOk:
    """`GET` fails, `SET` still works: the write path must not be skipped."""

    def __init__(self):
        self.get_calls = 0
        self.set_calls: list[tuple[str, str, int]] = []

    async def get(self, key):
        self.get_calls += 1
        raise redis.exceptions.ConnectionError('Error reading from redis: timed out')

    async def set(self, key, value, ex=None):
        self.set_calls.append((key, value, ex))
        return True


@pytest.fixture(scope='module')
def auth():
    _install_stubs()
    spec = importlib.util.spec_from_file_location('open_webui.utils.auth', AUTH_FILE)
    module = importlib.util.module_from_spec(spec)
    sys.modules['open_webui.utils.auth'] = module
    spec.loader.exec_module(module)
    yield module


def _session_token(auth):
    token = auth.create_token({'id': USER_ID, 'typ': 'session', 'session_stamp': 'stamp-1'})
    return auth.decode_token(token)


def _revocation_key(decoded):
    return f'{REDIS_PREFIX}:auth:token:{decoded["jti"]}:revoked'


@pytest.mark.asyncio
async def test_valid_token_is_accepted_when_redis_is_reachable(auth):
    decoded = _session_token(auth)
    assert await auth.is_valid_token(decoded, RedisUp()) is True


@pytest.mark.asyncio
async def test_revoked_token_is_rejected_when_redis_is_reachable(auth):
    decoded = _session_token(auth)
    redis_up = RedisUp({_revocation_key(decoded): b'1'})
    assert await auth.is_valid_token(decoded, redis_up) is False


@pytest.mark.asyncio
async def test_token_is_rejected_when_redis_is_unavailable(auth):
    """An unreadable revocation store must not re-enable a revoked token."""
    decoded = _session_token(auth)
    assert await auth.is_valid_token(decoded, RedisDown()) is False


def _signout_token(auth):
    return auth.create_token(
        {'id': USER_ID, 'typ': 'session', 'session_stamp': 'stamp-1'},
        expires_delta=timedelta(days=1),
    )


def _request(redis_client):
    return types.SimpleNamespace(app=types.SimpleNamespace(state=types.SimpleNamespace(redis=redis_client)))


@pytest.fixture(autouse=True)
def _clear_disconnects():
    DISCONNECTED.clear()


@pytest.mark.asyncio
async def test_signout_persists_the_revocation_when_the_read_faults(auth):
    """A failing GET must not stop sign-out from writing the revocation."""
    token = _signout_token(auth)
    decoded = auth.decode_token(token)
    redis_client = ReadFaultWriteOk()

    await auth.invalidate_token(_request(redis_client), token)

    assert len(redis_client.set_calls) == 1
    assert redis_client.set_calls[0][0] == _revocation_key(decoded)
    assert redis_client.set_calls[0][1] == '1'
    # The read was inconclusive, so the token must not disconnect newer sessions.
    assert DISCONNECTED == []


@pytest.mark.asyncio
async def test_signout_raises_when_the_revocation_write_fails(auth):
    """A sign-out that cannot store the revocation must not report success."""
    token = _signout_token(auth)
    redis_client = RedisDown()

    with pytest.raises(redis.exceptions.ConnectionError):
        await auth.invalidate_token(_request(redis_client), token)

    assert len(redis_client.set_calls) == 1


@pytest.mark.asyncio
async def test_signout_of_a_valid_token_revokes_and_disconnects(auth):
    token = _signout_token(auth)
    decoded = auth.decode_token(token)
    redis_client = RedisUp()

    await auth.invalidate_token(_request(redis_client), token)

    assert redis_client.set_calls[0][0] == _revocation_key(decoded)
    assert DISCONNECTED == [USER_ID]


@pytest.mark.asyncio
async def test_signout_of_an_already_revoked_token_does_not_disconnect(auth):
    token = _signout_token(auth)
    decoded = auth.decode_token(token)
    redis_client = RedisUp({_revocation_key(decoded): b'1'})

    await auth.invalidate_token(_request(redis_client), token)

    # The write is idempotent; the already-revoked token must not disconnect.
    assert redis_client.set_calls[0][0] == _revocation_key(decoded)
    assert DISCONNECTED == []
