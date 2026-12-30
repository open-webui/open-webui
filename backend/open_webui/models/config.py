"""Database-backed configuration with per-key storage.

Replaces the old single-row JSON blob machinery with a simple per-key model
mirroring cptr's Config.

Each config key is stored as its own row: key TEXT PK, value JSON.
Reads are direct DB lookups. Writes are explicit awaited upserts that raise on
failure (no more fire-and-forget create_task).
"""

from __future__ import annotations

import logging
import time
from typing import Any, ClassVar

from fastapi.encoders import jsonable_encoder
from open_webui.internal.db import Base, get_async_db, get_async_db_context
from open_webui.utils.secrets import validate_secret_references
from sqlalchemy import JSON, BigInteger, Column, Text, delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger(__name__)

API_CONFIG_KEYS = ('openai.api_configs', 'ollama.api_configs')
DICT_CONFIG_KEY_ALIASES = {
    'openai.api_configs': ('OPENAI_API_CONFIGS',),
    'ollama.api_configs': ('OLLAMA_API_CONFIGS',),
    'rag.mineru_params': ('MINERU_PARAMS',),
    'rag.docling_params': ('DOCLING_PARAMS',),
    'rag.mistral_ocr_params': ('MISTRAL_OCR_PARAMS',),
    'web.search.linkup_search_params': ('LINKUP_SEARCH_PARAMS',),
    'image_generation.automatic1111.api_params': ('AUTOMATIC1111_PARAMS',),
    'image_generation.openai.params': ('IMAGES_OPENAI_API_PARAMS',),
    'audio.tts.openai.params': ('AUDIO_TTS_OPENAI_PARAMS',),
    'audio.realtime.input_params': ('AUDIO_REALTIME_INPUT_PARAMS',),
    'models.default_metadata': ('DEFAULT_MODEL_METADATA',),
    'models.default_params': ('DEFAULT_MODEL_PARAMS',),
    'system_model.params': ('TASK_MODEL_PARAMS',),
    'ui.default_interface_settings': ('DEFAULT_INTERFACE_SETTINGS',),
    'user.permissions': ('USER_PERMISSIONS',),
}
DICT_CONFIG_KEYS = tuple(DICT_CONFIG_KEY_ALIASES)
API_CONFIG_FIELDS = (
    'enable',
    'key',
    'prefix_id',
    'tags',
    'model_ids',
    'connection_type',
    'provider',
    'auth_type',
    'headers',
    'azure',
    'api_type',
    'api_version',
    'extra_params',
    'passthrough_params',
)


def _split_api_config_fragment(fragment: str) -> tuple[str, list[str]] | None:
    if not fragment:
        return None

    first, _, rest = fragment.partition('.')
    if first.isdigit() and rest:
        return first, rest.split('.')

    match: tuple[int, str] | None = None
    for field in API_CONFIG_FIELDS:
        marker = f'.{field}'
        marker_index = fragment.rfind(marker)
        if marker_index != -1 and (match is None or marker_index > match[0]):
            match = (marker_index, field)

    if match:
        marker_index, field = match
        connection_key = fragment[:marker_index]
        field_path = fragment[marker_index + 1 :]
        if connection_key:
            return connection_key, field_path.split('.')

    return None


def _assign_path(target: dict, path: list[str], value: Any) -> None:
    current = target
    for part in path[:-1]:
        next_value = current.get(part)
        if not isinstance(next_value, dict):
            next_value = {}
            current[part] = next_value
        current = next_value
    current[path[-1]] = value


def _json_value(value: Any) -> Any:
    return jsonable_encoder(value)


# Model


class Config(Base):
    """Per-key config storage. Each row is one config key."""

    __tablename__ = 'config'

    key = Column(Text, primary_key=True)
    value = Column(JSON, nullable=False)
    updated_at = Column(BigInteger, nullable=True)

    DEFAULTS: ClassVar[dict[str, Any]] = {}
    PERSISTENT_ENABLED: ClassVar[bool] = True
    OAUTH_PERSISTENT_ENABLED: ClassVar[bool] = False

    # Class methods

    @classmethod
    def configure(
        cls,
        *,
        defaults: dict[str, Any] | None = None,
        enable_persistent: bool = True,
        enable_oauth_persistent: bool = False,
    ) -> None:
        cls.DEFAULTS = dict(defaults or {})
        cls.PERSISTENT_ENABLED = enable_persistent
        cls.OAUTH_PERSISTENT_ENABLED = enable_oauth_persistent

    @classmethod
    def default_value(cls, key: str, default: Any = None) -> Any:
        return cls.DEFAULTS.get(key, default)

    @classmethod
    def persistent_enabled_for(cls, key: str) -> bool:
        if not cls.PERSISTENT_ENABLED:
            return False
        if key.startswith('oauth.') and not cls.OAUTH_PERSISTENT_ENABLED:
            return False
        return True

    @staticmethod
    async def get(key: str, default: Any = None, *, db: AsyncSession | None = None) -> Any:
        """Get a config value by key. Returns default if not set.

        A secret may be stored as a reference to a secret manager. Reads return the reference, so that values
        read here can be shown and saved again; use utils.secrets.resolve_secret where the secret is needed.
        """
        if not Config.persistent_enabled_for(key):
            return Config.default_value(key, default)
        async with get_async_db_context(db) as db:
            row = await db.get(Config, key)
            return row.value if row else Config.default_value(key, default)

    @staticmethod
    async def get_many(*keys: str, db: AsyncSession | None = None) -> dict:
        """Get multiple config values. Returns {key: value} for keys that exist."""
        disabled_values = {
            key: Config.default_value(key)
            for key in keys
            if not Config.persistent_enabled_for(key) and key in Config.DEFAULTS
        }
        enabled_keys = {key for key in keys if Config.persistent_enabled_for(key)}
        if not enabled_keys:
            return disabled_values
        async with get_async_db_context(db) as db:
            result = await db.execute(select(Config).where(Config.key.in_(enabled_keys)))
            values = {row.key: row.value for row in result.scalars().all()}
            return {
                key: values.get(key, Config.default_value(key))
                for key in keys
                if key in values or key in Config.DEFAULTS or key in disabled_values
            }

    @staticmethod
    async def get_namespace(namespace: str) -> dict:
        """Get all config keys under a dotted namespace."""
        default_values = {
            key: value
            for key, value in Config.DEFAULTS.items()
            if key.startswith(f'{namespace}.') and not Config.persistent_enabled_for(key)
        }
        if not Config.PERSISTENT_ENABLED:
            return default_values
        async with get_async_db() as db:
            result = await db.execute(select(Config).where(Config.key.like(f'{namespace}.%')))
            values = {row.key: row.value for row in result.scalars().all()}
            values.update(default_values)
            return values

    @staticmethod
    async def get_all() -> dict:
        """Get all config as {key: value}."""
        if not Config.PERSISTENT_ENABLED:
            return dict(Config.DEFAULTS)
        async with get_async_db() as db:
            result = await db.execute(select(Config))
            values = {row.key: row.value for row in result.scalars().all()}
            if not Config.OAUTH_PERSISTENT_ENABLED:
                values.update({key: value for key, value in Config.DEFAULTS.items() if key.startswith('oauth.')})
            return values

    @staticmethod
    async def upsert(updates: dict, *, db: AsyncSession | None = None) -> None:
        """Upsert multiple config key-value pairs. Raises on failure."""
        updates = {key: _json_value(value) for key, value in updates.items()}
        validate_secret_references(updates)

        persistent_updates = {}
        for key, value in updates.items():
            if Config.persistent_enabled_for(key):
                persistent_updates[key] = value
            else:
                Config.DEFAULTS[key] = value

        if not persistent_updates:
            return

        if db is None:
            async with get_async_db() as session:
                await Config.upsert(persistent_updates, db=session)
                await session.commit()
            return

        now = int(time.time())
        insert = sqlite_insert if db.bind.dialect.name == 'sqlite' else pg_insert
        for key, value in persistent_updates.items():
            existing = await db.get(Config, key)
            if existing:
                existing.value = value
                existing.updated_at = now
            else:
                await db.execute(
                    insert(Config)
                    .values(key=key, value=value, updated_at=now)
                    .on_conflict_do_update(index_elements=['key'], set_=dict(value=value, updated_at=now))
                )
        await db.flush()

    @staticmethod
    async def delete(key: str) -> bool:
        """Delete a config key. Returns True if it existed."""
        async with get_async_db() as db:
            row = await db.get(Config, key)
            if row:
                await db.delete(row)
                await db.commit()
                return True
            return False

    @staticmethod
    async def clear() -> None:
        """Delete all config rows."""
        async with get_async_db() as db:
            await db.execute(delete(Config))
            await db.commit()

    @staticmethod
    async def seed_defaults(defaults: dict) -> None:
        """Insert keys that don't yet exist in the DB.

        Called at startup to ensure all known config keys have values.
        Existing DB values take precedence over defaults.
        """
        async with get_async_db() as db:
            result = await db.execute(select(Config.key))
            existing_keys = {row[0] for row in result.all()}

            now = int(time.time())
            new_rows = []
            for key, value in defaults.items():
                # Skip keys the DB is not authoritative for (e.g. oauth.* while
                # ENABLE_OAUTH_PERSISTENT_CONFIG is off), matching the read paths.
                if not Config.persistent_enabled_for(key):
                    continue
                if key not in existing_keys:
                    new_rows.append(dict(key=key, value=_json_value(value), updated_at=now))

            if new_rows:
                insert = sqlite_insert if db.bind.dialect.name == 'sqlite' else pg_insert
                # Another instance starting at the same time may have seeded the same keys
                await db.execute(insert(Config).on_conflict_do_nothing(index_elements=['key']), new_rows)
                await db.commit()
                log.info('Seeded %d new config defaults', len(new_rows))

    @staticmethod
    async def rename_prefix(old_prefix: str, new_prefix: str) -> None:
        """Move persisted config keys from one dotted prefix to another."""
        if not Config.PERSISTENT_ENABLED:
            return

        async with get_async_db() as db:
            result = await db.execute(select(Config).where(Config.key.like(f'{old_prefix}.%')))
            rows = result.scalars().all()
            if not rows:
                return

            now = int(time.time())
            insert = sqlite_insert if db.bind.dialect.name == 'sqlite' else pg_insert
            moved_count = 0
            deleted_count = 0
            for row in rows:
                new_key = f'{new_prefix}.{row.key.removeprefix(f"{old_prefix}.")}'
                existing = await db.get(Config, new_key)
                if existing is None:
                    await db.execute(
                        insert(Config)
                        .values(key=new_key, value=row.value, updated_at=now)
                        .on_conflict_do_nothing(index_elements=['key'])
                    )
                    moved_count += 1
                else:
                    deleted_count += 1
                await db.delete(row)

            await db.commit()
            log.info(
                'Renamed %d config keys from %s.* to %s.*; deleted %d old duplicates',
                moved_count,
                old_prefix,
                new_prefix,
                deleted_count,
            )

    @staticmethod
    async def repair_config_rows() -> None:
        """Repair known legacy config row shapes."""
        if not Config.PERSISTENT_ENABLED:
            return

        async with get_async_db() as db:
            repaired_keys: list[str] = []
            orphan_keys: list[str] = []
            default_model_keys: list[str] = []
            now = int(time.time())
            insert = sqlite_insert if db.bind.dialect.name == 'sqlite' else pg_insert

            for config_key, aliases in DICT_CONFIG_KEY_ALIASES.items():
                prefixes = (config_key, *aliases)
                rows = []
                for key_prefix in prefixes:
                    result = await db.execute(select(Config).where(Config.key.like(f'{key_prefix}.%')))
                    rows.extend(result.scalars().all())
                if not rows:
                    continue

                existing = await db.get(Config, config_key)
                repaired = existing.value if existing and isinstance(existing.value, dict) else {}

                repaired_any = False
                for row in rows:
                    fragment = None
                    for key_prefix in prefixes:
                        prefix = f'{key_prefix}.'
                        if row.key.startswith(prefix):
                            fragment = row.key.removeprefix(prefix)
                            break
                    if fragment is None:
                        continue

                    if config_key in API_CONFIG_KEYS:
                        split = _split_api_config_fragment(fragment)
                        if not split:
                            continue
                        object_key, field_path = split
                    else:
                        object_key, field_path = None, fragment.split('.')

                    target = repaired
                    if object_key is not None:
                        target = repaired.setdefault(object_key, {})
                        if not isinstance(target, dict):
                            continue

                    _assign_path(target, field_path, row.value)
                    orphan_keys.append(row.key)
                    repaired_any = True

                if not repaired_any:
                    continue

                if existing:
                    existing.value = repaired
                    existing.updated_at = now
                else:
                    await db.execute(
                        insert(Config)
                        .values(key=config_key, value=repaired, updated_at=now)
                        .on_conflict_do_nothing(index_elements=['key'])
                    )
                repaired_keys.append(config_key)

            if orphan_keys:
                await db.execute(delete(Config).where(Config.key.in_(orphan_keys)))

            for key in ('ui.default_models', 'ui.default_pinned_models'):
                row = await db.get(Config, key)
                if not row or not isinstance(row.value, list):
                    continue

                row.value = ','.join(model_id for model_id in (str(item).strip() for item in row.value) if model_id)
                row.updated_at = now
                default_model_keys.append(key)

            if repaired_keys or orphan_keys or default_model_keys:
                await db.commit()
                if repaired_keys or orphan_keys:
                    log.info('Repaired flattened dict config rows for %s', ', '.join(repaired_keys))
                if default_model_keys:
                    log.info('Repaired default model config rows for %s', ', '.join(default_model_keys))
