"""Long-term memory storage for per-user context recall."""

from __future__ import annotations

import time
import uuid
from typing import Literal

from open_webui.internal.db import Base, get_async_db_context
from open_webui.models.users import User, UserIdNameResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import JSON, BigInteger, Column, Index, String, Text, and_, delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession


class Memory(Base):  # user memory store
    """Stores user-created memory entries linked to a vector collection."""

    __tablename__ = 'memory'
    __table_args__ = (
        Index('ix_memory_id_user_id', 'id', 'user_id'),
        Index('ix_memory_user_id_folder_id', 'user_id', 'folder_id'),
    )

    id = Column(String, primary_key=True, unique=True)
    user_id = Column(String, index=True)
    type = Column(String, default='context', server_default='context', index=True)
    path = Column(Text, nullable=True)
    folder_id = Column(Text, nullable=True)  # set: belongs to the folder, and user_id is who added it
    content = Column(Text)  # free-form text learned from conversation
    meta = Column(JSON, nullable=True)
    updated_at = Column(BigInteger)  # epoch seconds
    created_at = Column(BigInteger)  # epoch seconds


class MemoryModel(BaseModel):
    """Pydantic mirror of the Memory table row."""

    id: str
    user_id: str
    type: Literal['user', 'context'] = 'context'
    path: str | None = None
    folder_id: str | None = None
    content: str
    meta: dict | None = None
    updated_at: int  # timestamp in epoch
    created_at: int  # timestamp in epoch
    model_config = ConfigDict(from_attributes=True)  # allows ORM mapping


class MemoryUserResponse(MemoryModel):
    user: UserIdNameResponse | None = None


class MemoriesTable:
    @staticmethod
    def normalize_memory_type(memory_type: str | None = None) -> str:
        return 'user' if memory_type == 'user' else 'context'

    async def insert_new_memory(
        self,
        user_id: str,
        content: str,
        memory_type: str | None = None,
        path: str | None = None,
        meta: dict | None = None,
        folder_id: str | None = None,
        db: AsyncSession | None = None,
    ) -> MemoryModel | None:
        """Persist a new memory entry and return the created model."""
        async with get_async_db_context(db) as db:
            now = int(time.time())
            record = Memory(
                id=str(uuid.uuid4()),
                user_id=user_id,
                type=self.normalize_memory_type(memory_type),
                path=path,
                folder_id=folder_id,
                content=content,
                meta=meta,
                created_at=now,
                updated_at=now,
            )
            db.add(record)
            await db.commit()
            return MemoryModel.model_validate(record) if record else None

    async def update_memory_by_id_and_user_id(
        self,
        id: str,
        user_id: str,
        content: str | None,
        memory_type: str | None = None,
        path: str | None = None,
        update_path: bool = False,
        meta: dict | None = None,
        db: AsyncSession | None = None,
    ) -> MemoryModel | None:
        async with get_async_db_context(db) as db:
            try:
                memory = await db.get(Memory, id)
                if not memory or memory.user_id != user_id:
                    return None

                if content is not None:
                    memory.content = content
                if memory_type is not None:
                    memory.type = self.normalize_memory_type(memory_type)
                if update_path:
                    memory.path = path
                if meta is not None:
                    memory.meta = {**(memory.meta or {}), **meta}
                memory.updated_at = int(time.time())

                await db.commit()
                return MemoryModel.model_validate(memory)
            except Exception:
                return None

    async def get_memories(self, db: AsyncSession | None = None) -> list[MemoryModel]:
        async with get_async_db_context(db) as db:
            try:
                result = await db.execute(select(Memory))
                memories = result.scalars().all()
                return [MemoryModel.model_validate(memory) for memory in memories]
            except Exception:
                return None

    async def get_memories_by_user_id(self, user_id: str, db: AsyncSession | None = None) -> list[MemoryModel]:
        """Everything the user added: their account memories and the ones they added to folders."""
        async with get_async_db_context(db) as db:
            try:
                result = await db.execute(select(Memory).filter_by(user_id=user_id))
                memories = result.scalars().all()
                return [MemoryModel.model_validate(memory) for memory in memories]
            except Exception:
                return None

    async def get_memories_by_folder_id(
        self, folder_id: str, db: AsyncSession | None = None
    ) -> list[MemoryUserResponse]:
        """The folder's memories, whoever added them."""
        return await self._get_memories_with_users(Memory.folder_id == folder_id, db=db)

    async def get_chat_memories(
        self, user_id: str, folder_id: str | None, folder_only: bool = False, db: AsyncSession | None = None
    ) -> list[MemoryUserResponse]:
        """What a chat can see: its folder's memories, plus the user's account memories unless folder_only."""
        if folder_id and folder_only:
            return await self.get_memories_by_folder_id(folder_id, db=db)
        condition = and_(Memory.user_id == user_id, Memory.folder_id.is_(None))
        if folder_id:
            condition = or_(condition, Memory.folder_id == folder_id)
        return await self._get_memories_with_users(condition, db=db)

    async def _get_memories_with_users(self, condition, db: AsyncSession | None = None) -> list[MemoryUserResponse]:
        async with get_async_db_context(db) as db:
            result = await db.execute(
                select(Memory, User.name).outerjoin(User, User.id == Memory.user_id).filter(condition)
            )
            return [
                MemoryUserResponse(
                    **MemoryModel.model_validate(memory).model_dump(),
                    user=UserIdNameResponse(id=memory.user_id, name=name) if name is not None else None,
                )
                for memory, name in result.all()
            ]

    async def get_memory_by_id(self, id: str, db: AsyncSession | None = None) -> MemoryModel | None:
        async with get_async_db_context(db) as db:
            try:
                memory = await db.get(Memory, id)
                return MemoryModel.model_validate(memory) if memory else None
            except Exception:
                return None

    async def delete_memory_by_id(self, id: str, db: AsyncSession | None = None) -> bool:
        async with get_async_db_context(db) as db:
            try:
                await db.execute(delete(Memory).filter_by(id=id))
                await db.commit()

                return True

            except Exception:
                return False

    async def delete_memories_by_user_id(self, user_id: str, db: AsyncSession | None = None) -> bool:
        """Delete the user's account memories. Memories they added to a folder stay with the folder."""
        async with get_async_db_context(db) as db:
            try:
                await db.execute(delete(Memory).filter_by(user_id=user_id, folder_id=None))
                await db.commit()

                return True
            except Exception:
                return False

    async def delete_memories_by_folder_ids(
        self, folder_ids: list[str], db: AsyncSession | None = None
    ) -> dict[str, list[str]]:
        """Delete everyone's memories for these folders. Returns the deleted ids by user, for the vector store."""
        async with get_async_db_context(db) as db:
            result = await db.execute(select(Memory.user_id, Memory.id).filter(Memory.folder_id.in_(folder_ids)))
            deleted: dict[str, list[str]] = {}
            for user_id, memory_id in result.all():
                deleted.setdefault(user_id, []).append(memory_id)
            if deleted:
                await db.execute(delete(Memory).filter(Memory.folder_id.in_(folder_ids)))
                await db.commit()
            return deleted

    async def delete_memory_by_id_and_user_id(self, id: str, user_id: str, db: AsyncSession | None = None) -> bool:
        async with get_async_db_context(db) as db:
            try:
                memory = await db.get(Memory, id)
                if not memory or memory.user_id != user_id:
                    return False

                await db.delete(memory)
                await db.commit()
                return True
            except Exception:
                return False

    async def apply_memory_operations(
        self,
        user_id: str,
        operations: list[dict],
        folder_id: str | None = None,
        db: AsyncSession | None = None,
    ) -> list[dict]:
        """Change the user's account memories and, if given, those of a folder they can edit. Adds go to the folder."""
        now = int(time.time())
        results: list[dict] = []

        def can_change(memory: Memory | None) -> bool:
            if not memory:
                return False
            return memory.folder_id == folder_id if memory.folder_id else memory.user_id == user_id

        async with get_async_db_context(db) as db:
            scope = (
                Memory.folder_id == folder_id
                if folder_id
                else and_(Memory.user_id == user_id, Memory.folder_id.is_(None))
            )
            result = await db.execute(select(Memory).where(scope))
            existing_by_key = {
                (memory.folder_id, memory.content, memory.type, memory.path): memory
                for memory in result.scalars().all()
            }

            for operation in operations:
                action = operation.get('action')

                if action == 'add':
                    content = operation.get('content', '').strip()
                    memory_type = self.normalize_memory_type(operation.get('type'))
                    path = operation.get('path')
                    key = (folder_id, content, memory_type, path)
                    existing = existing_by_key.get(key)
                    if existing:
                        results.append(
                            {
                                'action': action,
                                'status': 'skipped',
                                'memory': MemoryModel.model_validate(existing),
                                'reason': 'duplicate',
                            }
                        )
                        continue

                    memory = Memory(
                        id=str(uuid.uuid4()),
                        user_id=user_id,
                        type=memory_type,
                        path=path,
                        folder_id=folder_id,
                        content=content,
                        meta=operation.get('meta'),
                        created_at=now,
                        updated_at=now,
                    )
                    db.add(memory)
                    existing_by_key[key] = memory
                    results.append(
                        {'action': action, 'status': 'created', 'memory': MemoryModel.model_validate(memory)}
                    )

                elif action == 'replace':
                    memory_id = operation.get('id')
                    content = operation.get('content', '').strip()
                    memory = await db.get(Memory, memory_id)
                    if not can_change(memory):
                        raise ValueError(f'Memory not found: {memory_id}')

                    existing_by_key.pop((memory.folder_id, memory.content, memory.type, memory.path), None)
                    memory.content = content
                    if operation.get('type') is not None:
                        memory.type = self.normalize_memory_type(operation.get('type'))
                    if 'path' in operation:
                        memory.path = operation.get('path')
                    if operation.get('meta') is not None:
                        memory.meta = {**(memory.meta or {}), **operation.get('meta')}
                    memory.updated_at = now
                    existing_by_key[(memory.folder_id, memory.content, memory.type, memory.path)] = memory
                    results.append(
                        {'action': action, 'status': 'updated', 'memory': MemoryModel.model_validate(memory)}
                    )

                elif action == 'move':
                    memory_id = operation.get('id')
                    memory = await db.get(Memory, memory_id)
                    if not can_change(memory):
                        raise ValueError(f'Memory not found: {memory_id}')

                    existing_by_key.pop((memory.folder_id, memory.content, memory.type, memory.path), None)
                    memory.path = operation.get('path')
                    if operation.get('meta') is not None:
                        memory.meta = {**(memory.meta or {}), **operation.get('meta')}
                    memory.updated_at = now
                    existing_by_key[(memory.folder_id, memory.content, memory.type, memory.path)] = memory
                    results.append(
                        {'action': action, 'status': 'updated', 'memory': MemoryModel.model_validate(memory)}
                    )

                elif action == 'remove':
                    memory_id = operation.get('id')
                    memory = await db.get(Memory, memory_id)
                    if not can_change(memory):
                        raise ValueError(f'Memory not found: {memory_id}')

                    existing_by_key.pop((memory.folder_id, memory.content, memory.type, memory.path), None)
                    await db.delete(memory)
                    results.append({'action': action, 'status': 'deleted', 'id': memory_id, 'user_id': memory.user_id})

                else:
                    raise ValueError(f'Unsupported memory operation: {action}')

            await db.commit()

        return results


Memories = MemoriesTable()  # user memory registry
