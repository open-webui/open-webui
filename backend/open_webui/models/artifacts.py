import time

from fastapi import HTTPException
from open_webui.internal.db import Base, get_async_db_context
from open_webui.models.access_grants import AccessGrantModel, AccessGrants
from open_webui.models.artifact_history import ArtifactHistories, ArtifactHistory
from open_webui.models.pins import delete_resource_pins
from open_webui.models.users import User, UserModel, UserResponse
from open_webui.utils.misc import limit_search_terms
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import JSON, BigInteger, Column, Index, Text, and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession


class Artifact(Base):
    __tablename__ = 'artifact'

    id = Column(Text, primary_key=True, unique=True)
    user_id = Column(Text, nullable=False)

    title = Column(Text, nullable=False)
    data = Column(JSON, nullable=False)  # the live page: its files and the tools it may call
    state = Column(JSON, nullable=True)  # what the page saves, by key
    version_id = Column(Text, nullable=True)
    meta = Column(JSON, nullable=True)
    folder_id = Column(Text, nullable=True)

    created_at = Column(BigInteger, nullable=False)
    updated_at = Column(BigInteger, nullable=False)

    __table_args__ = (
        Index('ix_artifact_user_id', 'user_id'),
        Index('ix_artifact_folder_id', 'folder_id'),
    )


class ArtifactModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str

    title: str
    data: dict
    state: dict | None = None
    version_id: str | None = None
    meta: dict | None = None
    folder_id: str | None = None

    access_grants: list[AccessGrantModel] = Field(default_factory=list)

    created_at: int  # timestamp in epoch nanoseconds
    updated_at: int  # timestamp in epoch nanoseconds


class ArtifactResponse(BaseModel):
    """An artifact as the app shows it: which files it has, never where they are stored."""

    id: str
    user_id: str

    title: str
    data: dict
    version_id: str | None = None
    meta: dict | None = None
    folder_id: str | None = None

    access_grants: list[AccessGrantModel] = Field(default_factory=list)
    write_access: bool = False
    user: UserResponse | None = None

    created_at: int
    updated_at: int

    @field_validator('meta')
    @classmethod
    def hide_storage_path(cls, meta: dict | None) -> dict | None:
        if preview := (meta or {}).get('preview'):
            return {**meta, 'preview': {'version_id': preview['version_id']}}
        return meta


class ArtifactListResponse(BaseModel):
    items: list[ArtifactResponse]
    total: int


def artifact_snapshot(artifact) -> dict:
    return {'title': artifact.title, 'data': artifact.data}


async def get_artifact_snapshot(artifact, version_id=None, db=None) -> dict:
    if not version_id or version_id == artifact.version_id:
        return artifact_snapshot(artifact)
    entry = await ArtifactHistories.get_history_by_id(artifact.id, version_id, db=db)
    if not entry:
        raise HTTPException(404, 'Artifact version not found')
    return entry.snapshot


class ArtifactTable:
    async def _to_model(
        self, artifact: Artifact, access_grants: list[AccessGrantModel] | None = None, db: AsyncSession | None = None
    ) -> ArtifactModel:
        model = ArtifactModel.model_validate(artifact)
        model.access_grants = (
            access_grants
            if access_grants is not None
            else await AccessGrants.get_grants_by_resource('artifact', model.id, db=db)
        )
        return model

    def _has_permission(self, db, query, filter: dict, permission: str = 'read'):
        from open_webui.utils.access_control.folders import accessible_folder_ids

        user_id = filter.get('user_id')
        group_ids = filter.get('group_ids', [])
        if not user_id:
            return AccessGrants.has_permission_filter(
                db=db,
                query=query,
                DocumentModel=Artifact,
                filter=filter,
                resource_type='artifact',
                permission=permission,
            )

        def allowed(permission):
            return or_(
                AccessGrants.has_grant_expression(user_id, 'artifact', Artifact.id, permission, group_ids),
                and_(
                    Artifact.folder_id.is_not(None),
                    Artifact.folder_id.in_(accessible_folder_ids(user_id, group_ids, permission)),
                ),
            )

        if permission == 'read_only':
            return query.filter(Artifact.user_id != user_id, allowed('read'), ~allowed('write'))
        return query.filter(or_(Artifact.user_id == user_id, allowed(permission)))

    async def insert_new_artifact(
        self,
        id: str,
        user_id: str,
        title: str,
        data: dict,
        folder_id: str | None = None,
        access_grants: list[dict] | None = None,
        commit_message: str | None = None,
        db: AsyncSession | None = None,
    ) -> ArtifactModel:
        entry = ArtifactHistories.new_entry(id, {'title': title, 'data': data}, user_id, commit_message=commit_message)
        async with get_async_db_context(db) as db:
            now = time.time_ns()
            artifact = Artifact(
                id=id,
                user_id=user_id,
                title=title,
                data=data,
                state={},
                version_id=entry.id,
                meta={},
                folder_id=folder_id,
                created_at=now,
                updated_at=now,
            )
            db.add_all([artifact, entry])
            await db.commit()
            await AccessGrants.set_access_grants('artifact', id, access_grants, db=db)
            return await self._to_model(artifact, db=db)

    async def get_artifact_by_id(self, id: str, db: AsyncSession | None = None) -> ArtifactModel | None:
        async with get_async_db_context(db) as db:
            result = await db.execute(
                select(Artifact).filter(Artifact.id == id).execution_options(populate_existing=True)
            )
            artifact = result.scalars().first()
            return await self._to_model(artifact, db=db) if artifact else None

    async def search_artifacts(
        self,
        user_id: str,
        filter: dict = {},
        skip: int = 0,
        limit: int | None = 60,
        db: AsyncSession | None = None,
    ) -> ArtifactListResponse:
        async with get_async_db_context(db) as db:
            stmt = select(Artifact, User).outerjoin(User, User.id == Artifact.user_id)
            for word in limit_search_terms((filter.get('query') or '')[:500].split()):
                stmt = stmt.filter(Artifact.title.icontains(word, autoescape=True))

            view_option = filter.get('view_option')
            if view_option == 'created':
                stmt = stmt.filter(Artifact.user_id == user_id)
            elif view_option == 'shared':
                stmt = stmt.filter(Artifact.user_id != user_id)

            if filter.get('owner_ids'):
                stmt = stmt.filter(Artifact.user_id.in_(filter['owner_ids']))

            if filter.get('folder_id'):
                from open_webui.utils.access_control.folders import resource_folder_filter

                stmt = stmt.filter(
                    await resource_folder_filter(Artifact.folder_id, filter['folder_id'], user_id, db=db)
                )

            stmt = self._has_permission(db, stmt, filter, permission=filter.get('permission') or 'read')

            order_by = {'name': Artifact.title, 'created_at': Artifact.created_at}.get(
                filter.get('order_by'), Artifact.updated_at
            )
            stmt = stmt.order_by(order_by.asc() if filter.get('direction') == 'asc' else order_by.desc(), Artifact.id)

            total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar()
            if skip:
                stmt = stmt.offset(skip)
            if limit:
                stmt = stmt.limit(limit)
            rows = (await db.execute(stmt)).all()
            grants = await AccessGrants.get_grants_by_resources(
                'artifact', [artifact.id for artifact, _ in rows], db=db
            )
            return ArtifactListResponse(
                items=[
                    ArtifactResponse(
                        **{
                            # A list shows titles and owners; the files come with the artifact itself.
                            **(
                                await self._to_model(artifact, access_grants=grants.get(artifact.id, []), db=db)
                            ).model_dump(exclude={'state'}),
                            'data': {},
                        },
                        user=UserResponse(**UserModel.model_validate(user).model_dump()) if user else None,
                    )
                    for artifact, user in rows
                ],
                total=total,
            )

    async def get_owners(self, filter: dict, db: AsyncSession | None = None) -> list[dict]:
        """Who owns the artifacts the list shows, for its owner filter."""
        async with get_async_db_context(db) as db:
            artifact_ids = self._has_permission(db, select(Artifact.id), filter, permission='read')
            result = await db.execute(
                select(User.id, User.name)
                .where(User.id.in_(select(Artifact.user_id).where(Artifact.id.in_(artifact_ids))))
                .order_by(func.lower(User.name))
            )
            return [dict(row) for row in result.mappings()]

    async def _lock(self, session: AsyncSession, id: str) -> Artifact | None:
        # A write before the read serializes changes on both SQLite and PostgreSQL.
        await session.execute(update(Artifact).where(Artifact.id == id).values(version_id=Artifact.version_id))
        return await session.get(Artifact, id, populate_existing=True)

    async def update_artifact_by_id(
        self,
        id: str,
        expected_version_id: str,
        user_id: str,
        title: str | None = None,
        data: dict | None = None,
        commit_message: str | None = None,
        db: AsyncSession | None = None,
    ) -> ArtifactModel | None:
        """Change the page or its title, as a new version."""
        async with get_async_db_context(db) as session:
            try:
                artifact = await self._lock(session, id)
                if not artifact:
                    return None
                if expected_version_id != artifact.version_id:
                    raise HTTPException(409, {'code': 'version_conflict', 'current_version_id': artifact.version_id})
                old = artifact_snapshot(artifact)
                snapshot = {
                    'title': title if title is not None else old['title'],
                    'data': data if data is not None else old['data'],
                }
                if snapshot != old:
                    entry = ArtifactHistories.new_entry(id, snapshot, user_id, artifact.version_id, commit_message)
                    # History is listed by whole-second save time, so keep same-second saves in order.
                    latest_created_at = (
                        await session.execute(select(func.max(ArtifactHistory.created_at)).filter_by(artifact_id=id))
                    ).scalar()
                    entry.created_at = max(entry.created_at, (latest_created_at or 0) + 1)
                    session.add(entry)
                    artifact.title, artifact.data = snapshot['title'], snapshot['data']
                    artifact.version_id = entry.id
                    artifact.updated_at = max(time.time_ns(), artifact.updated_at + 1)
                await session.commit()
                return await self._to_model(artifact, db=session)
            except Exception:
                await session.rollback()
                raise

    async def update_artifact_version(
        self, id: str, version_id: str, expected_version_id: str, db: AsyncSession | None = None
    ) -> ArtifactModel | None:
        """Make an earlier version the live one. What the page saved stays."""
        async with get_async_db_context(db) as session:
            try:
                artifact = await self._lock(session, id)
                if not artifact:
                    return None
                if expected_version_id != artifact.version_id:
                    raise HTTPException(409, {'code': 'version_conflict', 'current_version_id': artifact.version_id})
                entry = await ArtifactHistories.get_history_by_id(id, version_id, db=session)
                if not entry:
                    raise HTTPException(404, 'Artifact version not found')
                artifact.title, artifact.data = entry.snapshot['title'], entry.snapshot['data']
                artifact.version_id = version_id
                artifact.updated_at = max(time.time_ns(), artifact.updated_at + 1)
                await session.commit()
                return await self._to_model(artifact, db=session)
            except Exception:
                await session.rollback()
                raise

    async def update_artifact_state_by_id(self, id: str, changes: dict, db: AsyncSession | None = None) -> dict | None:
        """Save values by key; null removes a key. Not an edit, so no new version."""
        async with get_async_db_context(db) as session:
            try:
                artifact = await self._lock(session, id)
                if not artifact:
                    return None
                state = {**(artifact.state or {}), **changes}
                artifact.state = {key: value for key, value in state.items() if value is not None}
                await session.commit()
                return artifact.state
            except Exception:
                await session.rollback()
                raise

    async def update_artifact_preview_by_id(
        self, id: str, preview: dict, db: AsyncSession | None = None
    ) -> tuple[bool, dict | None]:
        """Set the picture of the live version, if it still is that. Returns whether it did, and the picture before it."""
        async with get_async_db_context(db) as session:
            try:
                artifact = await self._lock(session, id)
                if not artifact or artifact.version_id != preview['version_id']:
                    await session.rollback()
                    return False, None
                previous = (artifact.meta or {}).get('preview')
                artifact.meta = {**(artifact.meta or {}), 'preview': preview}
                await session.commit()
                return True, previous
            except Exception:
                await session.rollback()
                raise

    async def get_artifacts_by_folder_id_and_user_id(
        self, folder_id: str, user_id: str, db: AsyncSession | None = None
    ) -> list[ArtifactModel]:
        async with get_async_db_context(db) as db:
            result = await db.execute(select(Artifact).filter_by(folder_id=folder_id, user_id=user_id))
            return [await self._to_model(artifact, db=db) for artifact in result.scalars().all()]

    async def update_artifact_folder_id_by_id(
        self, id: str, folder_id: str | None, db: AsyncSession | None = None
    ) -> ArtifactModel | None:
        async with get_async_db_context(db) as db:
            await db.execute(update(Artifact).filter_by(id=id).values(folder_id=folder_id))
            await db.commit()
            return await self.get_artifact_by_id(id, db=db)

    async def move_artifacts_by_folder_id(
        self, folder_id: str, new_folder_id: str | None, db: AsyncSession | None = None
    ) -> None:
        async with get_async_db_context(db) as db:
            await db.execute(update(Artifact).filter_by(folder_id=folder_id).values(folder_id=new_folder_id))
            await db.commit()

    async def delete_artifact_by_id(self, id: str, db: AsyncSession | None = None) -> bool:
        async with get_async_db_context(db) as db:
            await AccessGrants.revoke_all_access('artifact', id, db=db)
            await delete_resource_pins('artifact', [id], db)
            await db.execute(delete(ArtifactHistory).filter_by(artifact_id=id))
            await db.execute(delete(Artifact).filter(Artifact.id == id))
            await db.commit()
            return True


Artifacts = ArtifactTable()
