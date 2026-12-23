"""The committed revision of each cache domain, including changes made while Redis was offline."""

from open_webui.env import REDIS_KEY_PREFIX
from open_webui.internal.db import Base, get_async_db
from open_webui.models.config import Config
from sqlalchemy import JSON, BigInteger, Column, Text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert


class ClusterRevision(Base):
    __tablename__ = 'cluster_revision'

    namespace = Column(Text, primary_key=True)
    revision = Column(BigInteger, nullable=False)
    domains = Column(JSON, nullable=False)
    last_mutation = Column(JSON, nullable=False)


async def read_revisions() -> tuple[int, dict[str, int], dict | None]:
    async with get_async_db() as db:
        row = await db.get(ClusterRevision, REDIS_KEY_PREFIX)
        return (row.revision, row.domains, row.last_mutation) if row else (0, {}, None)


async def record_mutation(mutation: dict, *, clear_base_models: bool, updates: dict | None = None) -> dict:
    async with get_async_db() as db:
        if updates is not None:
            await Config.upsert(updates, db=db)
        insert = sqlite_insert if db.bind.dialect.name == 'sqlite' else pg_insert
        # The upsert holds the row lock through commit, including the first concurrent insert.
        stmt = insert(ClusterRevision).values(namespace=REDIS_KEY_PREFIX, revision=1, domains={}, last_mutation={})
        stmt = stmt.on_conflict_do_update(
            index_elements=['namespace'], set_={'revision': ClusterRevision.revision + 1}
        ).returning(ClusterRevision)
        row = (await db.execute(stmt)).scalar_one()
        row.domains = {**row.domains, **dict.fromkeys(mutation['domains'], row.revision)}
        base_revision = row.revision if clear_base_models else row.last_mutation.get('base_revision', 0)
        row.last_mutation = {**mutation, 'revision': row.revision, 'base_revision': base_revision}
        await db.commit()
        return row.last_mutation
