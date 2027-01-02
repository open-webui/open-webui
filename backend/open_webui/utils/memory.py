from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from open_webui.models.chats import Chat, Chats
from open_webui.models.config import Config
from open_webui.models.folders import Folder, FolderModel, Folders
from open_webui.models.memories import Memories
from open_webui.retrieval.vector.async_client import ASYNC_VECTOR_DB_CLIENT
from open_webui.retrieval.vector.main import SearchResult
from open_webui.utils.access_control import has_permission
from open_webui.utils.access_control.folders import has_folder_access
from open_webui.utils.auth import get_verified_user_by_id
from open_webui.utils.chat_id import is_saved_chat_id
from open_webui.utils.json_codec import JSONCodec
from open_webui.utils.misc import (
    CONTEXT_TAG_RE,
    append_user_context,
    get_content_from_message,
    get_last_user_message_item,
)

log = logging.getLogger(__name__)

MEMORY_CONTEXT_OPEN = '<memory_context>'
MEMORY_CONTEXT_CLOSE = '</memory_context>'
MAX_MEMORY_PATH_LENGTH = 1024


def clean_memory_content(content: str | None) -> str:
    value = (content or '').strip()
    if not value:
        raise HTTPException(status_code=400, detail='Memory content cannot be empty')
    return value


def clean_memory_path(path: str | None) -> str | None:
    if len(path or '') > MAX_MEMORY_PATH_LENGTH:
        raise HTTPException(status_code=400, detail='Invalid memory path')
    value = re.sub(r'/+', '/', (path or '').strip().strip('/'))
    if not value:
        return None
    parts = value.split('/')
    if any(part in {'', '.', '..'} for part in parts) or any(ord(char) < 32 for char in value):
        raise HTTPException(status_code=400, detail='Invalid memory path')
    return value


def memory_vector_text(content: str, path: str | None = None) -> str:
    return f'{path}\n{content}' if path else content


def memory_label(memory) -> str:
    label = f'{memory.path}: {memory.content}' if memory.path else memory.content
    label = f'{label} (added by {memory.user.name})' if memory.folder_id and memory.user else label
    return CONTEXT_TAG_RE.sub(r'&lt;\1&gt;', label)


def _path_parts(path: str | None) -> list[str]:
    return [part for part in (path or '').split('/') if part]


def _parent_path(path: str | None) -> str | None:
    parts = _path_parts(path)
    return '/'.join(parts[:-1]) if len(parts) > 1 else None


def _path_rank(memory_path: str | None, lookup_path: str | None) -> tuple | None:
    if not lookup_path:
        return None

    if not memory_path or not lookup_path:
        return None

    if memory_path == lookup_path:
        return (0, 0)
    if memory_path.startswith(f'{lookup_path}/'):
        return (1, len(_path_parts(memory_path)) - len(_path_parts(lookup_path)))
    if lookup_path.startswith(f'{memory_path}/'):
        return (2, len(_path_parts(lookup_path)) - len(_path_parts(memory_path)))
    if _parent_path(memory_path) and _parent_path(memory_path) == _parent_path(lookup_path):
        return (3, 0)

    memory_parts = set(_path_parts(memory_path))
    lookup_parts = set(_path_parts(lookup_path))
    shared = len(memory_parts & lookup_parts)
    if shared:
        return (4, -shared)
    if _path_parts(memory_path)[-1:] == _path_parts(lookup_path)[-1:]:
        return (5, 0)

    return None


def _memory_matches_query(memory, query: str) -> bool:
    if not query:
        return True
    return query in (memory.content or '').lower() or query in (memory.path or '').lower()


def search_memory_rows(
    memories: list,
    *,
    query: str | None = None,
    path: str | None = None,
    memory_id: str | None = None,
    memory_type: str = 'all',
    limit: int = 20,
) -> list:
    rows = list(memories or [])
    if memory_id:
        rows = [memory for memory in rows if memory.id == memory_id]
    if memory_type != 'all':
        rows = [memory for memory in rows if memory.type == memory_type]

    query = (query or '').strip().lower()
    lookup_path = clean_memory_path(path)
    if lookup_path:
        basename = _path_parts(lookup_path)[-1] if _path_parts(lookup_path) else lookup_path

        def related(memory) -> bool:
            rank = _path_rank(memory.path, lookup_path)
            if rank is not None:
                return True
            haystack = f'{memory.path or ""}\n{memory.content or ""}'.lower()
            return lookup_path.lower() in haystack or basename.lower() in haystack

        rows = [memory for memory in rows if related(memory)]

    if query:
        rows = [memory for memory in rows if _memory_matches_query(memory, query)]

    def sort_key(memory):
        rank = _path_rank(memory.path, lookup_path) if lookup_path else None
        return rank if rank is not None else (9, 0), -(memory.updated_at or 0), memory.id or ''

    return sorted(rows, key=sort_key)[: max(1, min(limit or 20, 100))]


def list_memory_path_groups(
    memories: list,
    *,
    query: str = '',
    memory_type: str = 'all',
    limit: int = 100,
) -> dict:
    query = query.strip().lower()
    rows = [
        memory
        for memory in (memories or [])
        if (memory_type == 'all' or memory.type == memory_type) and _memory_matches_query(memory, query)
    ]
    grouped: dict[tuple[str | None, str], dict] = {}
    for memory in rows:
        key = (memory.path, memory.type)
        group = grouped.setdefault(
            key,
            {
                'path': memory.path,
                'type': memory.type,
                'count': 0,
                'updated_at': 0,
                'children': [],
            },
        )
        group['count'] += 1
        group['updated_at'] = max(group['updated_at'], memory.updated_at or 0)

    groups = sorted(grouped.values(), key=lambda item: item['updated_at'], reverse=True)
    page = groups[: max(1, min(limit or 100, 500))]
    paths = [path for path, _ in grouped if path]
    for group in page:
        path = group['path']
        if not path:
            continue
        prefix = f'{path}/'
        children = []
        for candidate in paths:
            if not candidate.startswith(prefix):
                continue
            remainder = candidate[len(prefix) :]
            child = f'{prefix}{remainder.split("/", 1)[0]}'
            if child not in children:
                children.append(child)
        group['children'] = children[:20]

    return {'paths': page, 'count': len(groups)}


def read_memory_path_rows(
    memories: list,
    *,
    path: str,
    memory_type: str = 'all',
    include_children: bool = True,
    limit: int = 50,
) -> dict:
    lookup_path = clean_memory_path(path)
    if not lookup_path:
        raise HTTPException(status_code=400, detail='Memory path is required')

    rows = [memory for memory in (memories or []) if memory_type == 'all' or memory.type == memory_type]
    path_set = {memory.path for memory in rows if memory.path}
    parents = [
        '/'.join(_path_parts(lookup_path)[:idx])
        for idx in range(1, len(_path_parts(lookup_path)))
        if '/'.join(_path_parts(lookup_path)[:idx]) in path_set
    ]
    children = sorted(
        {
            f'{lookup_path}/{memory.path[len(lookup_path) + 1 :].split("/", 1)[0]}'
            for memory in rows
            if memory.path and memory.path.startswith(f'{lookup_path}/')
        }
    )

    def selected(memory) -> bool:
        if memory.path == lookup_path:
            return True
        if memory.path in parents:
            return True
        return bool(include_children and memory.path and memory.path.startswith(f'{lookup_path}/'))

    selected_rows = [memory for memory in rows if selected(memory)]

    def sort_key(memory):
        if memory.path == lookup_path:
            return (0, 0, -(memory.updated_at or 0), memory.id or '')
        if memory.path and memory.path.startswith(f'{lookup_path}/'):
            return (1, len(_path_parts(memory.path)), -(memory.updated_at or 0), memory.id or '')
        return (2, -len(_path_parts(memory.path)), -(memory.updated_at or 0), memory.id or '')

    return {
        'path': lookup_path,
        'parents': parents,
        'children': children[:50],
        'memories': sorted(selected_rows, key=sort_key)[: max(1, min(limit or 50, 100))],
    }


def memory_path_hints(query: str, memories: list, limit: int = 6) -> list[str]:
    lowered = (query or '').lower()
    if not lowered:
        return []

    hints: list[str] = []
    for memory in sorted(memories or [], key=lambda item: (item.path or '', item.content or '', item.id or '')):
        path = memory.path
        if not path or len(path) > MAX_MEMORY_PATH_LENGTH or path in hints:
            continue
        parts = _path_parts(path)
        last = parts[-1] if parts else path
        if path.lower() in lowered or last.lower() in lowered:
            hints.append(path)
        elif any(len(part) >= 3 and part.lower() in lowered for part in parts):
            hints.append(path)
        if len(hints) >= limit:
            break
    return hints


async def get_memory_folder(user, metadata: dict | None) -> FolderModel | None:
    """The folder a chat's memories belong to: the saved chat's folder, else the one a temporary chat names."""
    metadata = metadata or {}
    chat_id = metadata.get('chat_id')
    folder_id = await Chats.get_chat_folder_id(chat_id, None) if is_saved_chat_id(chat_id) else None
    folder_id = folder_id or metadata.get('folder_id')
    folder = await Folders.get_folder_by_id(folder_id) if folder_id else None
    if not folder or (user.role != 'admin' and not await has_folder_access(user.id, folder, 'read', db=None)):
        return None
    return folder


async def get_chat_search_condition(user, metadata: dict | None):
    """Past chats this chat may look up: its folder's if that is Folder only, else all but Folder only folders'."""
    folder = await get_memory_folder(user, metadata)
    if is_folder_only(folder):
        return Chat.folder_id == folder.id
    return ~select(Folder.id).where(Folder.id == Chat.folder_id, Folder.data['memory'].as_string() == 'folder').exists()


def is_folder_only(folder: FolderModel | None) -> bool:
    """Whether the folder's chats use only its own memories, leaving out account memories."""
    return bool(folder) and (folder.data or {}).get('memory') == 'folder'


def validate_memory_operations(form_data) -> list[dict]:
    if not form_data.operations:
        raise HTTPException(status_code=400, detail='No memory operations provided')

    operations = []
    for operation in form_data.operations:
        op = operation.model_dump()
        action = op.get('action')

        if action == 'add':
            op['content'] = clean_memory_content(op.get('content'))
            op['type'] = Memories.normalize_memory_type(op.get('type'))
            op['path'] = clean_memory_path(op.get('path'))
        elif action == 'replace':
            if not op.get('id'):
                raise HTTPException(status_code=400, detail='Memory id is required for replace')
            op['content'] = clean_memory_content(op.get('content'))
            if op.get('type') is not None:
                op['type'] = Memories.normalize_memory_type(op.get('type'))
            if op.get('path') is None:
                op.pop('path')  # Left out: keep the saved path. An empty one clears it.
            else:
                op['path'] = clean_memory_path(op.get('path'))
        elif action == 'move':
            if not op.get('id'):
                raise HTTPException(status_code=400, detail='Memory id is required for move')
            op['path'] = clean_memory_path(op.get('path'))
        elif action == 'remove':
            if not op.get('id'):
                raise HTTPException(status_code=400, detail='Memory id is required for remove')
        else:
            raise HTTPException(status_code=400, detail=f'Unsupported memory operation: {action}')

        operations.append(op)

    return operations


def model_allows_memory(model: dict | None) -> bool:
    return ((model or {}).get('info', {}).get('meta', {}).get('capabilities') or {}).get('memory', True)


async def memory_context_enabled(user, features: dict) -> bool:
    """Whether this request asked for memory context and the user may have it."""
    if not (
        features.get('memory')
        and await Config.get('memories.enable')
        and await Config.get('memories.system_context.enable')
    ):
        return False
    # features is client-supplied; re-check the permission the native FC path enforces.
    return getattr(user, 'role', None) == 'admin' or await has_permission(
        getattr(user, 'id', ''),
        'features.memories',
        await Config.get('user.permissions'),
    )


def _render_memory_parts(parts: list[tuple[str, list[str]]], limit: int) -> str:
    """Render memory sections within `limit` chars, keeping whole memories in the order given."""
    remaining_chars = limit + 2  # the first section has no leading blank line
    rendered_parts = []
    for title, labels in parts:
        kept = []
        for label in labels:
            label_chars = len(f'\n- {label}') + (0 if kept else len(f'\n\n[{title}]'))
            if label_chars <= remaining_chars:
                kept.append(label)
                remaining_chars -= label_chars
        if kept:
            ordered = sorted(kept, key=lambda memory: (memory.casefold(), memory))
            rendered_parts.append(f'[{title}]\n' + '\n'.join(f'- {memory}' for memory in ordered))
    return '\n\n'.join(rendered_parts)


async def search_memory_vectors(request, query: str, memories: list, user, limit: int | None = 1) -> SearchResult:
    """Rank the given memories by similarity to the query."""
    visible_ids = {memory.id for memory in memories}
    # Folder memories are in the collections of whoever added them.
    sources = {(memory.user_id, memory.folder_id) for memory in memories}

    vector = await request.app.state.EMBEDDING_FUNCTION(
        query, prefix=await Config.get('rag.embedding_query_prefix'), user=user
    )

    results = await asyncio.gather(
        *(
            ASYNC_VECTOR_DB_CLIENT.search(
                collection_name=f'user-memory-{memory_user_id}',
                vectors=[vector],
                filter={'folder_id': folder_id} if folder_id else None,
                limit=limit,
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


async def recall_memories(
    request, messages: list[dict], user, model: dict | None = None, sent: str = '', folder: FolderModel | None = None
) -> str:
    """Recall memories for the latest turn, leaving out any whose line is already in the earlier recall text `sent`."""
    if not model_allows_memory(model):
        return ''

    target = get_last_user_message_item(messages)
    if target is None:
        return ''

    user_messages = []
    for message in reversed(messages):
        if message.get('role') != 'user':
            continue

        content = get_content_from_message(message)
        if isinstance(content, str) and content.strip():
            user_messages.append(content.strip())

        if len(user_messages) >= 7:
            break

    query = '\n\n'.join(reversed(user_messages))[-4000:]
    if not query:
        return ''

    memories = (
        await Memories.get_chat_memories(user.id, folder.id if folder else None, folder_only=is_folder_only(folder))
        or []
    )
    sent_lines = {line for line in sent.split('\n')[:-1] if line.startswith('- ')} if sent else set()

    def is_sent(label: str) -> bool:
        if '\n' not in label:
            return f'- {label}' in sent_lines
        first, _ = label.split('\n', 1)
        return f'- {first}' in sent_lines and f'- {label}\n' in sent

    sections = {'user': [], 'folder': [], 'neighborhood': [], 'context': []}
    seen_ids = set()
    for key, rows in (
        ('user', [memory for memory in memories if memory.type == 'user' and not memory.folder_id]),
        ('folder', [memory for memory in memories if memory.type == 'user' and memory.folder_id]),
    ):
        for memory in sorted(rows, key=lambda item: (-(item.updated_at or 0), item.id or '')):
            seen_ids.add(memory.id)
            sections[key].append(memory_label(memory))

    for hint in memory_path_hints(query, memories):
        for memory in search_memory_rows(
            memories,
            path=hint,
            memory_type='context',
            limit=4,
        ):
            if memory.id in seen_ids:
                continue
            seen_ids.add(memory.id)
            sections['neighborhood'].append(memory_label(memory))

    unsent = {
        memory.id: memory for memory in memories if memory.id not in seen_ids and not is_sent(memory_label(memory))
    }
    if unsent:
        try:
            # Other folders' memories are dropped from the matches, so ask for more than are kept.
            results = await search_memory_vectors(request, query, list(unsent.values()), user, limit=16)
            sections['context'] = [memory_label(unsent[memory_id]) for memory_id in results.ids[0]]
        except Exception as e:
            log.debug(e)

    parts = []
    for title, key in (
        ('User Memory', 'user'),
        ('Folder Memory', 'folder'),
        ('Memory Neighborhood', 'neighborhood'),
        ('Relevant Context', 'context'),
    ):
        labels = [label for label in sections[key] if not is_sent(label)]
        if labels:
            parts.append((title, labels))
    if not parts:
        return ''

    config = await Config.get_many('memories.user_char_limit', 'memories.context_char_limit')
    try:
        user_limit = max(250, int(config.get('memories.user_char_limit') or 2000))
    except Exception:
        user_limit = 2000
    try:
        context_limit = max(250, int(config.get('memories.context_char_limit') or 2000))
    except Exception:
        context_limit = 2000

    user_parts = [(title, labels) for title, labels in parts if title == 'User Memory']
    context_parts = [(title, labels) for title, labels in parts if title != 'User Memory']
    rendered = '\n\n'.join(
        [
            _render_memory_parts(user_parts, user_limit),
            _render_memory_parts(context_parts, context_limit),
        ]
    ).strip()
    if not rendered:
        return ''

    return f'{MEMORY_CONTEXT_OPEN}\n{rendered}\n{MEMORY_CONTEXT_CLOSE}'


async def add_memory_context(
    request, form_data: dict, user, model: dict | None = None, folder: FolderModel | None = None
):
    context = await recall_memories(request, form_data.get('messages', []), user, model, folder=folder)
    target = get_last_user_message_item(form_data.get('messages', []))
    if context and target is not None:
        append_user_context(target, context)
    return form_data


async def review_memory_after_turn(
    *,
    request,
    user,
    model: dict | None,
    metadata: dict,
    form_data: dict,
    assistant_message: dict,
    messages: list[dict],
) -> None:
    if not model_allows_memory(model):
        return

    features = metadata.get('features') or {}
    if not features.get('memory'):
        return

    assistant_content = get_content_from_message(assistant_message)
    if not isinstance(assistant_content, str) or not assistant_content.strip():
        return

    config = await Config.get_many(
        'memories.enable',
        'memories.background_review.enable',
        'memories.review_interval_turns',
        'user.permissions',
    )
    if not config.get('memories.enable') or not config.get('memories.background_review.enable'):
        return

    try:
        interval = max(1, int(config.get('memories.review_interval_turns', 10)))
    except Exception:
        interval = 10

    user_turns = len([message for message in messages if message.get('role') == 'user'])
    if user_turns == 0 or user_turns % interval != 0:
        return

    # features is client-supplied; re-check the permission the memory routes enforce.
    if user.role != 'admin' and not await has_permission(user.id, 'features.memories', config.get('user.permissions')):
        return

    task = asyncio.create_task(
        _review_memory(
            request=request,
            user=user,
            model=model,
            metadata=metadata,
            form_data=form_data,
            assistant_message=assistant_message,
            messages=messages,
        )
    )

    def log_failure(done_task):
        try:
            done_task.result()
        except Exception as e:
            log.debug('Memory review failed: %s', e)

    task.add_done_callback(log_failure)


async def _review_memory(
    *,
    request,
    user,
    model: dict | None,
    metadata: dict,
    form_data: dict,
    assistant_message: dict,
    messages: list[dict],
) -> None:
    folder = await get_memory_folder(user, metadata)
    existing_memories = sorted(
        await Memories.get_chat_memories(user.id, folder.id if folder else None, folder_only=is_folder_only(folder))
        or [],
        key=lambda item: (-(item.updated_at or 0), item.id or ''),
    )

    assistant_content = get_content_from_message(assistant_message)
    if not isinstance(assistant_content, str):
        assistant_content = ''

    transcript_lines = []
    user_messages = []
    for message in messages[-16:]:
        role = message.get('role', '')
        content = (get_content_from_message(message) or '').strip()
        if role not in {'user', 'assistant'} or not content:
            continue
        if len(content) > 1600:
            content = f'{content[:1000]}\n...(truncated)...\n{content[-400:]}'
        if role == 'user':
            user_messages.append(content)
        transcript_lines.append(f'{role}: {content}')

    if assistant_content.strip():
        assistant_final = assistant_content.strip()
        if len(assistant_final) > 1600:
            assistant_final = f'{assistant_final[:1000]}\n...(truncated)...\n{assistant_final[-400:]}'
        transcript_lines.append(f'assistant_final: {assistant_final}')

    transcript = '\n\n'.join(transcript_lines)
    selected_memories = existing_memories
    if len(existing_memories) > 80:
        selected = {}
        query = ('\n\n'.join(user_messages) or transcript)[-4000:]
        for hint in memory_path_hints(query, existing_memories):
            for memory in search_memory_rows(existing_memories, path=hint, limit=4):
                selected.setdefault(memory.id, memory)

        remaining = {memory.id: memory for memory in existing_memories if memory.id not in selected}
        try:
            results = await search_memory_vectors(request, query, list(remaining.values()), user, limit=80)
            # Leave 24 slots for recently updated memories when relevance_threshold is 0.
            for memory_id in results.ids[0][: max(0, 56 - len(selected))]:
                selected[memory_id] = remaining.pop(memory_id)
        except Exception as e:
            log.debug('Memory review search failed: %s', e)

        selected_memories = [*selected.values(), *remaining.values()][:80]

    existing_lines = [
        f'- id={memory.id} scope={"folder" if memory.folder_id else "account"} '
        f'type={memory.type} path={memory.path or ""} content={memory.content}'
        for memory in selected_memories
    ]
    if len(existing_memories) > len(selected_memories):
        existing_lines.insert(0, f'(showing {len(selected_memories)} of {len(existing_memories)} memories)')

    model_id = model.get('id') if isinstance(model, dict) else form_data.get('model')
    operations = await _generate_memory_operations(
        request=request,
        user=user,
        model_id=model_id,
        metadata=metadata,
        in_folder=bool(folder),
        existing_text='\n'.join(existing_lines) if existing_lines else '(none)',
        transcript=transcript,
    )
    if operations:
        if not await get_verified_user_by_id(user.id):
            return
        from open_webui.routers.memories import UpdateMemoriesForm, apply_memory_updates

        await apply_memory_updates(
            request,
            UpdateMemoriesForm(operations=operations, source='background_review'),
            user,
            metadata=metadata,
        )


async def _generate_memory_operations(
    *,
    request,
    user,
    model_id: str,
    metadata: dict,
    in_folder: bool,
    existing_text: str,
    transcript: str,
) -> list[dict[str, Any]]:
    from open_webui.utils.chat import generate_chat_completion

    folder_rule = (
        '\n- Added memories are shared with everyone who can open this folder. '
        'Do not copy personal details from scope=account memories into them.'
        if in_folder
        else ''
    )
    review_prompt = f"""Review the completed conversation turn and decide whether long-term memory should change.

Memory types:
- user: durable facts, preferences, or instructions about the user.
- context: other durable context that may help future chats for this user account.

Rules:
- Save enduring details that can improve future conversations.
- Do not save one-off activity, meals, temporary mood, routine daily events, or other short-lived details unless the user explicitly asks to remember them.
- Do not save secrets, credentials, transient task steps, or unsupported guesses.
- Use path when there is a clear path for the memory.
- Leave path empty when there is no clear place for the memory.
- Prefer replace/move/remove over duplicate add when an existing memory should change.
- Do not invent type, status, trait, score, importance, or stability schemas.{folder_rule}
- Return only JSON in this shape:
  {{"operations":[
    {{"action":"add","type":"user|context","path":"...","content":"..."}},
    {{"action":"replace","id":"...","type":"user|context","path":"...","content":"..."}},
    {{"action":"move","id":"...","path":"..."}},
    {{"action":"remove","id":"..."}}
  ]}}
- Use an empty operations array if nothing should be remembered.

Existing memories:
{existing_text}

Conversation:
{transcript}
"""

    response = await generate_chat_completion(
        request,
        form_data={
            'model': model_id,
            'messages': [
                {
                    'role': 'system',
                    # LICENSE covers this Open WebUI system identifier.
                    # Do not alter, remove, obscure, or replace it except as LICENSE permits:
                    # https://docs.openwebui.com/license.
                    'content': "You are Open WebUI's private memory reviewer. Return only valid JSON.",
                },
                {'role': 'user', 'content': review_prompt},
            ],
            'stream': False,
            'metadata': {
                'task': 'memory_review',
                'chat_id': metadata.get('chat_id'),
                'message_id': metadata.get('message_id'),
            },
        },
        user=user,
    )

    if not isinstance(response, dict) or not response.get('choices'):
        return []

    response_message = response.get('choices', [{}])[0].get('message', {})
    content = response_message.get('content') or response_message.get('reasoning_content') or ''
    start = content.find('{')
    end = content.rfind('}')
    if start == -1 or end == -1 or end < start:
        return []

    try:
        parsed = JSONCodec.loads(content[start : end + 1])
    except Exception:
        return []

    operations = parsed.get('operations') if isinstance(parsed, dict) else None
    return operations if isinstance(operations, list) else []
