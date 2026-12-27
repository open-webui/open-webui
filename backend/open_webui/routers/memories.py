from __future__ import annotations

import asyncio
import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from open_webui.constants import ERROR_MESSAGES
from open_webui.events import EVENTS, publish_event
from open_webui.internal.db import get_async_session
from open_webui.models.config import Config
from open_webui.models.memories import Memories, MemoryModel, MemoryUserResponse
from open_webui.models.users import UserModel, Users
from open_webui.retrieval.vector.async_client import ASYNC_VECTOR_DB_CLIENT
from open_webui.retrieval.vector.main import SearchResult
from open_webui.routers.folders import check_folder_read_access
from open_webui.utils.access_control import has_permission
from open_webui.utils.access_control.folders import has_folder_access, has_folder_write_access
from open_webui.utils.auth import get_admin_user, get_verified_user
from open_webui.utils.memory import (
    clean_memory_content,
    clean_memory_path,
    get_memory_folder,
    is_folder_only,
    list_memory_path_groups,
    memory_vector_text,
    read_memory_path_rows,
    search_memory_rows,
    validate_memory_operations,
)
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger(__name__)

router = APIRouter()


async def check_memories_permission(user):
    config = await Config.get_many('memories.enable', 'user.permissions')
    if not config.get('memories.enable'):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )

    if user.role != 'admin' and not await has_permission(user.id, 'features.memories', config.get('user.permissions')):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )


# Get Memories
# Let what is remembered here spare someone the cost
# of learning it twice.


@router.get('/', response_model=list[MemoryUserResponse])
async def get_memories(
    request: Request,
    folder_id: str | None = None,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    """The user's account memories, or with folder_id, the folder's memories, whoever added them."""
    await check_memories_permission(user)

    if folder_id:
        folder = await check_folder_read_access(request, folder_id, user, db)
        return await Memories.get_memories_by_folder_id(folder.id, db=db)
    return await Memories.get_chat_memories(user.id, None, db=db)


# Add Memory


class AddMemoryForm(BaseModel):
    content: str
    type: Literal['user', 'context'] = 'context'
    path: str | None = None
    folder_id: str | None = None


class MemoryUpdateModel(BaseModel):
    content: str | None = None
    type: Literal['user', 'context'] | None = None
    path: str | None = None


class MemoryOperationModel(BaseModel):
    action: Literal['add', 'replace', 'remove', 'move']
    id: str | None = None
    content: str | None = None
    type: Literal['user', 'context'] | None = None
    path: str | None = None


class UpdateMemoriesForm(BaseModel):
    operations: list[MemoryOperationModel]
    source: Literal['tool', 'background_review'] | None = None


class SearchMemoriesForm(BaseModel):
    query: str | None = None
    type: Literal['user', 'context', 'all'] = 'all'
    path: str | None = None
    memory_id: str | None = None
    limit: int = 20


class ListMemoryPathsForm(BaseModel):
    query: str | None = None
    type: Literal['user', 'context', 'all'] = 'all'
    limit: int = 100


class ReadMemoryPathForm(BaseModel):
    path: str
    type: Literal['user', 'context', 'all'] = 'all'
    include_children: bool = True
    limit: int = 50


def _memory_metadata(memory: MemoryModel) -> dict:
    return {
        'created_at': memory.created_at,
        'updated_at': memory.updated_at,
        'type': memory.type,
        'path': memory.path,
        'folder_id': memory.folder_id,
    }


async def reindex_memory_vectors_for_user(
    request: Request,
    user_id: str,
    memories: list[MemoryModel] | None = None,
    user=None,
) -> int:
    collection_name = f'user-memory-{user_id}'
    try:
        await ASYNC_VECTOR_DB_CLIENT.delete_collection(collection_name)
    except Exception as e:
        log.debug(e)

    memories = memories if memories is not None else await Memories.get_memories_by_user_id(user_id)
    memories = memories or []
    if not memories:
        return 0

    # One list call so batching and the concurrency limit apply.
    vectors = await request.app.state.EMBEDDING_FUNCTION(
        [memory_vector_text(memory.content, memory.path) for memory in memories],
        prefix=await Config.get('rag.embedding_content_prefix'),
        user=user,
    )

    await ASYNC_VECTOR_DB_CLIENT.upsert(
        collection_name=collection_name,
        items=[
            {
                'id': memory.id,
                'text': memory_vector_text(memory.content, memory.path),
                'vector': vectors[idx],
                'metadata': _memory_metadata(memory),
            }
            for idx, memory in enumerate(memories)
        ],
    )
    return len(memories)


async def get_request_chat_memories(request: Request, user) -> list[MemoryModel]:
    """The memories the chat making this request can see."""
    folder = await get_memory_folder(user, getattr(request.state, 'metadata', None))
    return await Memories.get_chat_memories(user.id, folder.id if folder else None, folder_only=is_folder_only(folder))


async def get_writable_memory(memory_id: str, user) -> MemoryModel | None:
    """The memory, if it is the user's own account memory or in a folder they can edit."""
    memory = await Memories.get_memory_by_id(memory_id)
    if not memory:
        return None
    if memory.folder_id:
        can_write = user.role == 'admin' or await has_folder_write_access(user.id, memory.folder_id)
    else:
        can_write = memory.user_id == user.id
    return memory if can_write else None


async def upsert_memory_vectors_or_reindex(request: Request, user, memory_user_id: str, items: list[dict]) -> None:
    """Save vectors for memories added by memory_user_id. Folder memories stay in their author's collection."""
    try:
        await ASYNC_VECTOR_DB_CLIENT.upsert(collection_name=f'user-memory-{memory_user_id}', items=items)
    except Exception as e:
        message = str(e).lower()
        if 'dimension' not in message or 'embedding' not in message:
            raise

        log.warning('Memory vector dimension mismatch for user %s; reindexing memory vectors.', memory_user_id)
        await reindex_memory_vectors_for_user(request, memory_user_id, user=user)


@router.post('/add', response_model=MemoryModel | None)
async def add_memory(
    request: Request,
    form_data: AddMemoryForm,
    user=Depends(get_verified_user),
):
    """Persist a new memory and embed it into the user's vector collection.

    Does NOT use ``Depends(get_async_session)`` — database operations manage their
    own short-lived sessions so a connection is not held during the external
    embedding API call (``EMBEDDING_FUNCTION``), which can take 1-5+ seconds.
    """
    await check_memories_permission(user)

    content = clean_memory_content(form_data.content)
    path = clean_memory_path(form_data.path)
    folder_id = None
    if form_data.folder_id:
        folder = await check_folder_read_access(request, form_data.folder_id, user, None)
        if user.role != 'admin' and not await has_folder_access(user.id, folder, 'write', None):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
            )
        folder_id = folder.id
    memory = await Memories.insert_new_memory(
        user.id,
        content,
        memory_type=form_data.type,
        path=path,
        meta={'created_by': 'manual'},
        folder_id=folder_id,
    )

    vector = await request.app.state.EMBEDDING_FUNCTION(
        memory_vector_text(memory.content, memory.path),
        prefix=await Config.get('rag.embedding_content_prefix'),
        user=user,
    )

    await upsert_memory_vectors_or_reindex(
        request,
        user,
        memory.user_id,
        [
            {
                'id': memory.id,
                'text': memory_vector_text(memory.content, memory.path),
                'vector': vector,
                'metadata': _memory_metadata(memory),
            }
        ],
    )

    await publish_event(
        request,
        EVENTS.MEMORY_CREATED,
        actor=user,
        subject_id=memory.id,
        data={'content_preview': memory.content[:300], 'type': memory.type, 'path': memory.path},
    )
    return memory


async def apply_memory_updates(
    request: Request,
    form_data: UpdateMemoriesForm,
    user: UserModel,
    metadata: dict | None = None,
) -> list[dict]:
    await check_memories_permission(user)

    operations = validate_memory_operations(form_data)
    metadata = metadata if metadata is not None else (getattr(request.state, 'metadata', {}) or {})
    model = metadata.get('model')
    source = form_data.source or 'tool'
    folder = await get_memory_folder(user, metadata)
    if folder and user.role != 'admin' and not await has_folder_access(user.id, folder, 'write', None):
        if any(operation.get('action') == 'add' for operation in operations):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
            )
        folder = None
    for operation in operations:
        if operation.get('action') in {'add', 'replace', 'move'}:
            operation['meta'] = {
                'created_by': source,
                'chat_id': metadata.get('chat_id'),
                'message_id': metadata.get('message_id'),
                'model': model.get('id') if isinstance(model, dict) else None,
            }

    try:
        results = await Memories.apply_memory_operations(user.id, operations, folder_id=folder.id if folder else None)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    upsert_items = {}
    delete_ids = {}
    response = []

    content_prefix = await Config.get('rag.embedding_content_prefix')
    for result in results:
        memory = result.get('memory')
        if isinstance(memory, MemoryModel):
            result = {**result, 'memory': memory.model_dump(exclude={'meta'})}
            if result.get('status') in {'created', 'updated'}:
                vector = await request.app.state.EMBEDDING_FUNCTION(
                    memory_vector_text(memory.content, memory.path),
                    prefix=content_prefix,
                    user=user,
                )
                upsert_items.setdefault(memory.user_id, []).append(
                    {
                        'id': memory.id,
                        'text': memory_vector_text(memory.content, memory.path),
                        'vector': vector,
                        'metadata': _memory_metadata(memory),
                    }
                )
        if result.get('status') == 'deleted' and result.get('id'):
            delete_ids.setdefault(result['user_id'], []).append(result['id'])
        response.append(result)

    for memory_user_id, items in upsert_items.items():
        await upsert_memory_vectors_or_reindex(request, user, memory_user_id, items)

    for memory_user_id, ids in delete_ids.items():
        await ASYNC_VECTOR_DB_CLIENT.delete(collection_name=f'user-memory-{memory_user_id}', ids=ids)

    for result in response:
        status_value = result.get('status')
        memory = result.get('memory') or {}
        memory_id = memory.get('id') or result.get('id')

        if status_value == 'created':
            event = EVENTS.MEMORY_CREATED
        elif status_value == 'updated':
            event = EVENTS.MEMORY_UPDATED
        elif status_value == 'deleted':
            event = EVENTS.MEMORY_DELETED
        else:
            continue

        await publish_event(
            request,
            event,
            actor=user,
            subject_id=memory_id,
            data={
                'content_preview': (memory.get('content') or '')[:300],
                'type': memory.get('type'),
                'path': memory.get('path'),
                'operation': result.get('action'),
            },
        )

    return response


@router.post('/update', response_model=list[dict])
async def update_memories(
    request: Request,
    form_data: UpdateMemoriesForm,
    user=Depends(get_verified_user),
):
    return await apply_memory_updates(request, form_data, user)


# Query Memory


class QueryMemoryForm(BaseModel):
    content: str
    k: int | None = 1
    folder_id: str | None = None


async def search_memory_vectors(
    request: Request,
    content: str,
    memories: list[MemoryModel],
    user: UserModel,
    k: int | None = 1,
) -> SearchResult:
    visible_ids = {memory.id for memory in memories}
    # Folder memories are in the collections of whoever added them.
    sources = {(memory.user_id, memory.folder_id) for memory in memories}

    vector = await request.app.state.EMBEDDING_FUNCTION(
        content, prefix=await Config.get('rag.embedding_query_prefix'), user=user
    )

    results = await asyncio.gather(
        *(
            ASYNC_VECTOR_DB_CLIENT.search(
                collection_name=f'user-memory-{memory_user_id}',
                vectors=[vector],
                filter={'folder_id': folder_id} if folder_id else None,
                limit=k,
            )
            for memory_user_id, folder_id in sources
        ),
        return_exceptions=True,
    )

    # Apply the RAG relevance threshold; top-K results can include unrelated memories.
    relevance_threshold = await Config.get('rag.relevance_threshold', 0.0)
    matches = {}
    for result in results:
        if isinstance(result, HTTPException):
            raise result
        if isinstance(result, Exception):
            log.error(f'Memory search failed: {result}')
            continue
        if not result or not result.ids or not result.ids[0]:
            continue
        for id, document, metadata, score in zip(
            result.ids[0], result.documents[0], result.metadatas[0], result.distances[0]
        ):
            if id in visible_ids and (relevance_threshold <= 0.0 or score >= relevance_threshold):
                matches[id] = (document, metadata, score)

    ranked = sorted(matches.items(), key=lambda match: match[1][2], reverse=True)
    return SearchResult(
        ids=[[id for id, _ in ranked]],
        documents=[[document for _, (document, _, _) in ranked]],
        metadatas=[[metadata for _, (_, metadata, _) in ranked]],
        distances=[[score for _, (_, _, score) in ranked]],
    )


@router.post('/query')
async def query_memory(
    request: Request,
    form_data: QueryMemoryForm,
    user=Depends(get_verified_user),
):
    # Let DB helpers own short-lived sessions so remote calls and streams do not hold pool connections.
    await check_memories_permission(user)

    folder = None
    if form_data.folder_id:
        folder = await get_memory_folder(user, {'folder_id': form_data.folder_id})
        if not folder:
            raise HTTPException(status_code=404, detail=ERROR_MESSAGES.NOT_FOUND)

    memories = await Memories.get_chat_memories(
        user.id, folder.id if folder else None, folder_only=is_folder_only(folder)
    )
    if not memories:
        raise HTTPException(status_code=404, detail='No memories found for user')

    return await search_memory_vectors(request, form_data.content, memories, user, k=form_data.k)


@router.post('/search', response_model=list[MemoryModel])
async def search_memories(
    request: Request,
    form_data: SearchMemoriesForm,
    user=Depends(get_verified_user),
):
    await check_memories_permission(user)

    memories = await get_request_chat_memories(request, user)
    return search_memory_rows(
        memories,
        query=form_data.query,
        path=form_data.path,
        memory_id=form_data.memory_id,
        memory_type=form_data.type,
        limit=form_data.limit,
    )


@router.post('/paths')
async def list_memory_paths(
    request: Request,
    form_data: ListMemoryPathsForm,
    user=Depends(get_verified_user),
):
    await check_memories_permission(user)

    memories = await get_request_chat_memories(request, user)
    return list_memory_path_groups(
        memories,
        query=form_data.query or '',
        memory_type=form_data.type,
        limit=form_data.limit,
    )


@router.post('/path')
async def read_memory_path(
    request: Request,
    form_data: ReadMemoryPathForm,
    user=Depends(get_verified_user),
):
    await check_memories_permission(user)

    memories = await get_request_chat_memories(request, user)
    result = read_memory_path_rows(
        memories,
        path=form_data.path,
        memory_type=form_data.type,
        include_children=form_data.include_children,
        limit=form_data.limit,
    )
    return {
        **result,
        'memories': [memory.model_dump(exclude={'meta'}) for memory in result['memories']],
    }


async def reindex_memory_vectors(request: Request, user, progress=None) -> dict:
    """Rebuild every user's memory vectors; progress(done, total, failed) counts memories."""
    memories = await Memories.get_memories()
    memories = memories or []
    memories_by_user_id = {}
    for memory in memories:
        memories_by_user_id.setdefault(memory.user_id, []).append(memory)

    users_result = await Users.get_users()
    users = users_result.get('users', []) if users_result else []
    total_memories = 0
    failed = 0

    for memory_user in users:
        user_memories = memories_by_user_id.get(memory_user.id, [])
        try:
            total_memories += await reindex_memory_vectors_for_user(
                request,
                memory_user.id,
                memories=user_memories,
                user=memory_user,
            )
        except Exception as e:
            log.error(f'Error reindexing memories for user {memory_user.id}: {e}')
            failed += len(user_memories)
        if progress and user_memories:
            await progress(total_memories + failed, len(memories), failed)

    await publish_event(
        request,
        EVENTS.MEMORY_RESET,
        actor=user,
        subject_id='all',
        subject_type='user',
        data={'count': total_memories, 'user_count': len(users), 'reindex': True},
    )
    return {'status': True, 'total_users': len(users), 'total_memories': total_memories}


# Reindex Memory Vector DB
@router.post('/reindex')
async def reindex_memories_from_vector_db(
    request: Request,
    user=Depends(get_admin_user),
):
    return await reindex_memory_vectors(request, user)


@router.post('/reset', response_model=bool)
async def reset_memory_from_vector_db(
    request: Request,
    user=Depends(get_verified_user),
):
    """Reset user's memory vector embeddings.

    CRITICAL: We intentionally do NOT use Depends(get_async_session) here.
    This endpoint generates embeddings for ALL user memories. With a session
    held, this could block a connection for MINUTES, completely exhausting the
    connection pool.
    """
    await check_memories_permission(user)

    count = await reindex_memory_vectors_for_user(request, user.id, user=user)

    await publish_event(
        request,
        EVENTS.MEMORY_RESET,
        actor=user,
        subject_id=user.id,
        subject_type='user',
        data={'count': count, 'reindex': True},
    )
    return True


# Delete Memories By User Id


@router.delete('/delete/user', response_model=bool)
async def delete_memory_by_user_id(
    request: Request,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    await check_memories_permission(user)

    memory_ids = [memory.id for memory in await Memories.get_chat_memories(user.id, None, db=db)]
    result = await Memories.delete_memories_by_user_id(user.id, db=db)

    if result:
        # The collection also holds what the user added to folders, which stays.
        if memory_ids:
            try:
                await ASYNC_VECTOR_DB_CLIENT.delete(collection_name=f'user-memory-{user.id}', ids=memory_ids)
            except Exception as e:
                log.error(e)
        await publish_event(
            request,
            EVENTS.MEMORY_DELETED,
            actor=user,
            subject_id=user.id,
            subject_type='user',
        )
        return True

    return False


# Update Memory By Id


@router.post('/{memory_id}/update', response_model=MemoryModel | None)
async def update_memory_by_id(
    memory_id: str,
    request: Request,
    form_data: MemoryUpdateModel,
    user=Depends(get_verified_user),
):
    # Let DB helpers own short-lived sessions so remote calls and streams do not hold pool connections.
    await check_memories_permission(user)

    content = clean_memory_content(form_data.content) if form_data.content is not None else None
    path = clean_memory_path(form_data.path)
    if content is None and form_data.type is None and form_data.path is None:
        raise HTTPException(status_code=400, detail='No memory update provided')
    memory = await get_writable_memory(memory_id, user)
    if memory is None:
        raise HTTPException(status_code=404, detail=ERROR_MESSAGES.NOT_FOUND)
    memory = await Memories.update_memory_by_id_and_user_id(
        memory_id,
        memory.user_id,
        content,
        memory_type=form_data.type,
        path=path,
        update_path=form_data.path is not None,
        meta={'created_by': 'manual'},
    )
    if memory is None:
        raise HTTPException(status_code=404, detail=ERROR_MESSAGES.NOT_FOUND)

    if form_data.content is not None or form_data.path is not None:
        vector = await request.app.state.EMBEDDING_FUNCTION(
            memory_vector_text(memory.content, memory.path),
            prefix=await Config.get('rag.embedding_content_prefix'),
            user=user,
        )

        await upsert_memory_vectors_or_reindex(
            request,
            user,
            memory.user_id,
            [
                {
                    'id': memory.id,
                    'text': memory_vector_text(memory.content, memory.path),
                    'vector': vector,
                    'metadata': _memory_metadata(memory),
                }
            ],
        )

    await publish_event(
        request,
        EVENTS.MEMORY_UPDATED,
        actor=user,
        subject_id=memory.id,
        data={'content_preview': memory.content[:300], 'type': memory.type, 'path': memory.path},
    )
    return memory


# Delete Memory By Id


@router.delete('/{memory_id}', response_model=bool)
async def delete_memory_by_id(
    memory_id: str,
    request: Request,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    await check_memories_permission(user)

    memory = await get_writable_memory(memory_id, user)
    if memory is None:
        return False

    result = await Memories.delete_memory_by_id_and_user_id(memory_id, memory.user_id, db=db)

    if result:
        await ASYNC_VECTOR_DB_CLIENT.delete(collection_name=f'user-memory-{memory.user_id}', ids=[memory_id])
        await publish_event(
            request,
            EVENTS.MEMORY_DELETED,
            actor=user,
            subject_id=memory_id,
        )
        return True

    return False
