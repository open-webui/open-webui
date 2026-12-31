"""Immutable snapshots of an artifact's page; the artifact row remains the live one."""

import time
import uuid

from fastapi import HTTPException
from open_webui.internal.db import Base, get_async_db_context
from pydantic import BaseModel, ConfigDict
from sqlalchemy import JSON, BigInteger, Column, Text, select, update
from sqlalchemy.ext.asyncio import AsyncSession


class ArtifactHistory(Base):
    __tablename__ = 'artifact_history'
    id = Column(Text, primary_key=True)
    artifact_id = Column(Text, nullable=False, index=True)
    parent_id = Column(Text, nullable=True)
    snapshot = Column(JSON, nullable=False)
    user_id = Column(Text, nullable=False)
    commit_message = Column(Text, nullable=True)
    created_at = Column(BigInteger, nullable=False)


class ArtifactHistoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    artifact_id: str
    parent_id: str | None = None
    user_id: str
    commit_message: str | None = None
    created_at: int
    user: dict | None = None


class ArtifactHistoryModel(ArtifactHistoryResponse):
    snapshot: dict


class ArtifactHistoryTable:
    async def delete_history_entry(self, artifact_id, history_id, db=None):
        from open_webui.models.artifacts import Artifact

        async with get_async_db_context(db) as session:
            try:
                # Serialize with version switches on both SQLite and PostgreSQL.
                await session.execute(
                    update(Artifact).where(Artifact.id == artifact_id).values(version_id=Artifact.version_id)
                )
                artifact = await session.get(Artifact, artifact_id, populate_existing=True)
                if not artifact:
                    return False
                if artifact.version_id == history_id:
                    raise HTTPException(400, 'Cannot delete the current version')
                entry = (
                    await session.execute(select(ArtifactHistory).filter_by(id=history_id, artifact_id=artifact_id))
                ).scalar_one_or_none()
                if not entry:
                    return False
                await session.execute(
                    update(ArtifactHistory)
                    .where(ArtifactHistory.artifact_id == artifact_id, ArtifactHistory.parent_id == history_id)
                    .values(parent_id=entry.parent_id)
                )
                await session.delete(entry)
                await session.commit()
                return True
            except Exception:
                await session.rollback()
                raise

    def new_entry(self, artifact_id, snapshot, user_id, parent_id=None, commit_message=None):
        return ArtifactHistory(
            id=str(uuid.uuid4()),
            artifact_id=artifact_id,
            snapshot=snapshot,
            user_id=user_id,
            parent_id=parent_id,
            commit_message=commit_message,
            created_at=int(time.time()),
        )

    async def get_history_by_id(self, artifact_id, history_id, db=None):
        async with get_async_db_context(db) as session:
            entry = (
                await session.execute(select(ArtifactHistory).filter_by(id=history_id, artifact_id=artifact_id))
            ).scalar_one_or_none()
            return ArtifactHistoryModel.model_validate(entry) if entry else None

    async def get_history_by_artifact_id(self, artifact_id, page=1, db=None):
        from open_webui.models.users import User

        async with get_async_db_context(db) as session:
            columns = [getattr(ArtifactHistory, key) for key in ArtifactHistoryResponse.model_fields if key != 'user']
            rows = (
                (
                    await session.execute(
                        select(*columns, User.name.label('author_name'))
                        .outerjoin(User, User.id == ArtifactHistory.user_id)
                        .where(ArtifactHistory.artifact_id == artifact_id)
                        .order_by(ArtifactHistory.created_at.desc(), ArtifactHistory.id.desc())
                        .offset((max(1, page) - 1) * 20)
                        .limit(20)
                    )
                )
                .mappings()
                .all()
            )
            return [
                ArtifactHistoryResponse(
                    **{key: value for key, value in row.items() if key != 'author_name'},
                    user={'name': row['author_name']} if row['author_name'] else None,
                )
                for row in rows
            ]

    async def get_storage_paths_by_artifact_id(
        self, artifact_id: str, candidates: set[str] | None = None, db: AsyncSession | None = None
    ) -> set[str]:
        found: set[str] = set()
        async with get_async_db_context(db) as session:
            stream = await session.stream_scalars(
                select(ArtifactHistory.snapshot)
                .where(ArtifactHistory.artifact_id == artifact_id)
                .execution_options(yield_per=20)
            )
            try:
                async for snapshot in stream:
                    for file in snapshot['data']['files']:
                        storage_path = file['storage_path']
                        if storage_path and (candidates is None or storage_path in candidates):
                            found.add(storage_path)
                            if candidates is not None and len(found) == len(candidates):
                                return found
            finally:
                await stream.close()
        return found


ArtifactHistories = ArtifactHistoryTable()
