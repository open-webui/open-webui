import time
import uuid
from typing import Literal

from open_webui.internal.db import Base, get_async_db_context
from open_webui.models.groups import Groups
from pydantic import BaseModel
from sqlalchemy import BigInteger, Column, Index, Text, UniqueConstraint, and_, delete, select
from sqlalchemy.ext.asyncio import AsyncSession

ResourceType = Literal['folder', 'note', 'canvas', 'artifact']


class ResourcePin(Base):
    __tablename__ = 'resource_pin'

    id = Column(Text, primary_key=True)
    user_id = Column(Text, nullable=False)  # whose pin it is
    resource_type = Column(Text, nullable=False)  # "folder", "note", "canvas" or "artifact"
    resource_id = Column(Text, nullable=False)
    created_at = Column(BigInteger, nullable=False)

    __table_args__ = (
        UniqueConstraint('user_id', 'resource_type', 'resource_id', name='uq_resource_pin'),
        Index('ix_resource_pin_resource', 'resource_type', 'resource_id'),
    )


class PinModel(BaseModel):
    resource_type: ResourceType
    resource_id: str
    title: str
    icon: str | None = None  # a folder's emoji
    created_at: int  # timestamp in epoch nanoseconds


async def delete_resource_pins(resource_type: str, resource_ids, db: AsyncSession) -> None:
    """Remove everyone's pins on these resources. The caller commits."""
    await db.execute(
        delete(ResourcePin).where(ResourcePin.resource_type == resource_type, ResourcePin.resource_id.in_(resource_ids))
    )


class PinTable:
    async def insert_pin(
        self, user_id: str, resource_type: str, resource_id: str, db: AsyncSession | None = None
    ) -> bool:
        """Returns whether it was pinned now, and not already."""
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        from sqlalchemy.dialects.sqlite import insert as sqlite_insert

        async with get_async_db_context(db) as db:
            insert = sqlite_insert if db.bind.dialect.name == 'sqlite' else pg_insert
            pin_id = await db.scalar(
                insert(ResourcePin)
                .values(
                    id=str(uuid.uuid4()),
                    user_id=user_id,
                    resource_type=resource_type,
                    resource_id=resource_id,
                    created_at=time.time_ns(),
                )
                .on_conflict_do_nothing(index_elements=['user_id', 'resource_type', 'resource_id'])
                .returning(ResourcePin.id)
            )
            await db.commit()
            return pin_id is not None

    async def delete_pin(
        self, user_id: str, resource_type: str, resource_id: str, db: AsyncSession | None = None
    ) -> bool:
        """Returns whether there was a pin to remove."""
        async with get_async_db_context(db) as db:
            result = await db.execute(
                delete(ResourcePin).filter_by(user_id=user_id, resource_type=resource_type, resource_id=resource_id)
            )
            await db.commit()
            return result.rowcount > 0

    async def get_pins(
        self,
        user_id: str,
        resource_types: list[str],
        is_admin: bool = False,
        db: AsyncSession | None = None,
    ) -> list[PinModel]:
        """The user's pins on what they can still read, oldest first."""
        from open_webui.models.artifacts import Artifact, Artifacts
        from open_webui.models.canvases import Canvas, Canvases
        from open_webui.models.folders import Folder
        from open_webui.models.notes import Note, Notes
        from open_webui.utils.access_control.folders import accessible_folder_ids

        async with get_async_db_context(db) as db:
            filter = {}
            if not is_admin:
                groups = await Groups.get_groups_by_member_id(user_id, db=db, include_inherited=True)
                filter = {'user_id': user_id, 'group_ids': [group.id for group in groups]}

            pins = []
            for resource_type in resource_types:
                if resource_type == 'folder':
                    model = Folder
                    stmt = select(Folder.id, Folder.name.label('title'), Folder.meta['icon'].as_string().label('icon'))
                    if filter:
                        stmt = stmt.where(Folder.id.in_(accessible_folder_ids(user_id, filter['group_ids'])))
                else:
                    model, table = {
                        'note': (Note, Notes),
                        'canvas': (Canvas, Canvases),
                        'artifact': (Artifact, Artifacts),
                    }[resource_type]
                    stmt = table._has_permission(db, select(model.id, model.title), filter)
                result = await db.execute(
                    stmt.add_columns(ResourcePin.created_at)
                    .join(
                        ResourcePin,
                        and_(ResourcePin.resource_type == resource_type, ResourcePin.resource_id == model.id),
                    )
                    .where(ResourcePin.user_id == user_id)
                )
                pins += [
                    PinModel(resource_type=resource_type, resource_id=row['id'], **{**row, 'title': row['title'] or ''})
                    for row in result.mappings()
                ]
            return sorted(pins, key=lambda pin: pin.created_at)


Pins = PinTable()
