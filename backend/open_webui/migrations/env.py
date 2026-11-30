from __future__ import annotations

import logging

# Alembic environment configuration runner.
# Coordinates database migrations in both offline and online execution modes.
import logging.config

import alembic.context
from alembic.runtime.migration import MigrationContext
from open_webui.env import DATABASE_PASSWORD, DATABASE_SCHEMA, DATABASE_URL, GLOBAL_LOG_LEVEL, LOG_FORMAT
from open_webui.internal.db import enable_iam_token_auth, extract_ssl_params_from_url, reattach_ssl_params_to_url
from open_webui.models.auths import Auth
from open_webui.models.calendar import Calendar, CalendarEvent, CalendarEventAttendee  # noqa: F401
from open_webui.models.chat_messages import ChatMessage  # noqa: F401
from open_webui.models.chats import Chat  # noqa: F401
from open_webui.models.comments import Comment, CommentReaction  # noqa: F401
from open_webui.models.notifications import Notification  # noqa: F401
from sqlalchemy import create_engine, engine_from_config, inspect, pool

alembic_config = alembic.context.config
if alembic_config.config_file_name:
    logging.config.fileConfig(alembic_config.config_file_name, disable_existing_loggers=False)
    logging.root.setLevel(GLOBAL_LOG_LEVEL)
if LOG_FORMAT == 'json':
    from open_webui.env import JSONFormatter

    for log_handler in logging.root.handlers:
        log_handler.setFormatter(JSONFormatter())
migration_metadata = Auth.metadata
target_db_url = DATABASE_URL
base_url, ssl_query_params = extract_ssl_params_from_url(target_db_url)
if ssl_query_params:
    target_db_url = reattach_ssl_params_to_url(base_url, ssl_query_params)
if target_db_url:
    alembic_config.set_main_option('sqlalchemy.url', target_db_url.replace('%', '%%'))


def run_migrations_offline() -> None:
    """Execute Alembic migrations in offline mode (outputs raw SQL DDL)."""
    db_connection_url = alembic_config.get_main_option('sqlalchemy.url')
    alembic.context.configure(
        url=db_connection_url,
        target_metadata=migration_metadata,
        literal_binds=True,
        dialect_opts={'paramstyle': 'named'},
    )
    with alembic.context.begin_transaction():
        alembic.context.run_migrations()


def _get_engine_connectable():
    """Build the database engine based on target URL and authentication credentials."""
    if target_db_url and target_db_url.startswith('sqlite+sqlcipher://'):
        if not DATABASE_PASSWORD or not DATABASE_PASSWORD.strip():
            raise ValueError('DATABASE_PASSWORD is required when using sqlite+sqlcipher:// URLs')
        raw_db_path = target_db_url.replace('sqlite+sqlcipher://', '')
        if raw_db_path.startswith('/'):
            raw_db_path = raw_db_path[1:]

        def _sqlite_cipher_creator():
            import sqlcipher3

            cipher_conn = sqlcipher3.connect(raw_db_path, check_same_thread=False)
            cipher_conn.execute(f"PRAGMA key = '{DATABASE_PASSWORD}'")
            return cipher_conn

        return create_engine('sqlite://', creator=_sqlite_cipher_creator, echo=False)
    return engine_from_config(
        alembic_config.get_section(alembic_config.config_ini_section, {}),
        prefix='sqlalchemy.',
        poolclass=pool.NullPool,
    )


# The 0.6.43-fix2.1 → 0.10.2 port reused revision id 'a1b2c3d4e5f6': it was the
# token_jti migration (old chain head) but now identifies the skill-table
# migration mid-chain. Databases stamped by the old fork therefore skip the
# prompt_history/chat_message/access_grant migrations and crash later with
# UndefinedTable. 'c440947495f3' (add_chat_file_table) is the last revision such
# databases actually applied, so restamping there lets the upgrade replay the
# remainder; the replayed custom migrations are guarded/idempotent.
LEGACY_FORK_STAMP = 'a1b2c3d4e5f6'
LEGACY_FORK_RESTAMP = 'c440947495f3'


def _fix_legacy_fork_stamp(connectable) -> None:
    """Restamp databases carried over from the 0.6.43-fix2.1 fork.

    A database legitimately stamped at 'a1b2c3d4e5f6' by the current chain has
    the skill table (that revision creates it); a legacy-fork database does not,
    which makes the two cases distinguishable.
    """
    from sqlalchemy import inspect, text

    with connectable.connect() as connection:
        try:
            stamped = connection.execute(text('SELECT version_num FROM alembic_version')).scalar()
        except Exception:
            return  # fresh database — no alembic_version table yet
        if stamped != LEGACY_FORK_STAMP:
            return
        if inspect(connection).has_table('skill'):
            return
        logging.getLogger('alembic.env').info(
            'Legacy fork stamp detected (%s without skill table) — restamping to %s',
            LEGACY_FORK_STAMP,
            LEGACY_FORK_RESTAMP,
        )
        connection.execute(
            text('UPDATE alembic_version SET version_num = :revision'),
            {'revision': LEGACY_FORK_RESTAMP},
        )
        connection.commit()


def run_migrations_online() -> None:
    """Execute migrations against a live database connection."""
    live_connectable = _get_engine_connectable()
    enable_iam_token_auth(live_connectable)
    _fix_legacy_fork_stamp(live_connectable)
    with live_connectable.connect() as live_connection:
        if DATABASE_SCHEMA and live_connection.dialect.name == 'postgresql':
            inspector = inspect(live_connection)
            if not inspector.has_schema(DATABASE_SCHEMA):
                raise RuntimeError(f'DATABASE_SCHEMA={DATABASE_SCHEMA!r} does not exist.')

            tables = inspector.get_table_names(schema=DATABASE_SCHEMA)
            revisions = MigrationContext.configure(
                live_connection, opts={'version_table_schema': DATABASE_SCHEMA}
            ).get_current_heads()
            # Do not replay migrations or hide an existing installation's history.
            if not revisions and (
                tables or set(inspector.get_table_names()) & {'alembic_version', 'auth', 'chat', 'config'}
            ):
                raise RuntimeError(
                    f'Cannot migrate DATABASE_SCHEMA={DATABASE_SCHEMA!r}: existing tables or migration '
                    'history were found, but this schema has no recorded revision. '
                    'Check DATABASE_SCHEMA and keep the application tables and alembic_version together '
                    'before restarting.'
                )

            schema = live_connection.dialect.identifier_preparer.quote_identifier(DATABASE_SCHEMA)
            live_connection.exec_driver_sql(f'SET search_path TO {schema}')
            live_connection.commit()
        alembic.context.configure(
            connection=live_connection,
            target_metadata=migration_metadata,
        )
        with alembic.context.begin_transaction():
            alembic.context.run_migrations()


# Alembic execution entrypoint branch
if alembic.context.is_offline_mode():
    run_migrations_offline()  # run in offline mode
if not alembic.context.is_offline_mode():
    run_migrations_online()  # run in online mode
