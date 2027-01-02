from __future__ import annotations

import hashlib
import logging
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response, StreamingResponse
from open_webui.utils.machines import (
    get_folder_directory,
    get_folder_machine_mismatch,
    has_machine_access,
    machine_id_of,
    normalize_machine_id,
    require_chat_folder_machine,
    template_connection,
)
from open_webui.config import (
    CONTEXT_COMPACTION_RETENTION_PERCENTAGE,
    CONTEXT_COMPACTION_TOKEN_THRESHOLD,
    ENABLE_ADMIN_CHAT_ACCESS,
    ENABLE_ADMIN_EXPORT,
)
from open_webui.constants import ERROR_MESSAGES
from open_webui.events import EVENTS, publish_event
from open_webui.internal.db import get_async_session
from open_webui.models.access_grants import AccessGrants
from open_webui.models.chat_messages import ChatMessages
from open_webui.models.chat_views import ChatViewStateForm, ChatViewStates, read_bounded_view
from open_webui.models.chats import (
    AggregateChatStats,
    ChatBody,
    ChatForm,
    ChatHistoryStats,
    ChatImportForm,
    ChatAccessResponse,
    ChatResponse,
    Chats,
    ChatsImportForm,
    ChatStatsExport,
    ChatTitleIdResponse,
    ChatUsageStatsListResponse,
    MessageStats,
)
from open_webui.models.config import Config
from open_webui.models.folders import Folders
from open_webui.models.shared_chats import ChatShareMode, ShareChatForm, SharedChatResponse, SharedChats
from open_webui.models.tags import TagModel, Tags, get_tag_id
from open_webui.models.users import UserModel
from open_webui.socket.main import get_event_emitter
from open_webui.runs import (
    get_response_streams_by_chat_id,
    has_active_runs,
    list_active_item_ids,
    list_run_ids_by_item_id,
    stop_item_runs,
)
from open_webui.utils.access_control import has_permission, validate_access_grants
from open_webui.utils.access_control.files import filter_chat_files, get_accessible_folder_files
from open_webui.utils.access_control.folders import has_folder_move_access, has_folder_write_access
from open_webui.utils.auth import get_admin_user, get_optional_verified_user, get_verified_user
from open_webui.utils.chat_fork import build_fork_history, close_pending_work
from open_webui.utils.context_compaction import compact_chat_branch, get_chat_context_usage
from open_webui.utils.json_codec import JSONCodec
from open_webui.utils.misc import get_message_list
from open_webui.utils.models import get_all_models
from open_webui.utils.tool_permissions import DEFAULT_TOOL_PERMISSIONS_AUTO_PROMPT, get_tool_permissions_auto_config
from open_webui.utils.tool_search import DEFAULT_TOOL_SEARCH_DECISIONS_PROMPT, validate_decisions_config
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger(__name__)

router = APIRouter()

CHAT_CONFIG_KEYS = {
    'CONTEXT_COMPACTION_MODEL': 'chat.context_compaction.model',
    'ENABLE_CONTEXT_COMPACTION': 'chat.context_compaction.enable',
    'CONTEXT_COMPACTION_TOKEN_THRESHOLD': 'chat.context_compaction.token_threshold',
    'CONTEXT_COMPACTION_TOKEN_CAP': 'chat.context_compaction.token_cap',
    'CONTEXT_COMPACTION_RETENTION_PERCENTAGE': 'chat.context_compaction.retention_percentage',
    'CONTEXT_COMPACTION_PROMPT_TEMPLATE': 'chat.context_compaction.prompt_template',
    'VISUALIZATION_PROMPT_TEMPLATE': 'chat.visualizations.prompt_template',
    'ENABLE_TOOL_PERMISSIONS': 'chat.tool_permissions.enable',
    'ENABLE_TOOL_CALL_LABELS': 'chat.tool_call_labels.enable',
    'ENABLE_TOOL_PERMISSIONS_AUTO': 'chat.tool_permissions.auto.enable',
    'TOOL_PERMISSIONS_AUTO_DECISIONS_API_BASE_URL': 'chat.tool_permissions.auto.decisions.api_base_url',
    'TOOL_PERMISSIONS_AUTO_DECISIONS_API_KEY': 'chat.tool_permissions.auto.decisions.api_key',
    'TOOL_PERMISSIONS_AUTO_DECISIONS_MODEL': 'chat.tool_permissions.auto.decisions.model',
    'TOOL_PERMISSIONS_AUTO_DECISIONS_THRESHOLD': 'chat.tool_permissions.auto.decisions.threshold',
    'TOOL_PERMISSIONS_AUTO_ENGINE': 'chat.tool_permissions.auto.engine',
    'TOOL_PERMISSIONS_AUTO_PROMPT': 'chat.tool_permissions.auto.prompt',
    'ENABLE_TOOL_SEARCH': 'chat.tool_search.enable',
    'TOOL_SEARCH_ENGINE': 'chat.tool_search.engine',
    'TOOL_SEARCH_DECISIONS_API_BASE_URL': 'chat.tool_search.decisions.api_base_url',
    'TOOL_SEARCH_DECISIONS_API_KEY': 'chat.tool_search.decisions.api_key',
    'TOOL_SEARCH_DECISIONS_MODEL': 'chat.tool_search.decisions.model',
    'TOOL_SEARCH_DECISIONS_THRESHOLD': 'chat.tool_search.decisions.threshold',
    'TOOL_SEARCH_DECISIONS_PROMPT': 'chat.tool_search.decisions.prompt',
    'TOOL_SEARCH_STRUCTURED_OUTPUTS_MODEL': 'chat.tool_search.structured_outputs.model',
    'TOOL_SEARCH_DEFER_THRESHOLD': 'chat.tool_search.defer_threshold',
    'TOOL_SEARCH_ALWAYS_LOADED': 'chat.tool_search.always_loaded',
    'TOOL_SEARCH_DEFER_BUILTIN_TOOLS': 'chat.tool_search.defer_builtin_tools',
    'TOOL_SEARCH_LIST_TOOLS': 'chat.tool_search.list_tools',
    'ENABLE_PROGRAMMATIC_TOOL_CALLING': 'chat.programmatic_tool_calling.enable',
    'PROGRAMMATIC_TOOL_CALLING_TIMEOUT': 'chat.programmatic_tool_calling.timeout',
}


def apply_response_streams(chat_data: dict, response_streams: list[dict]) -> dict:
    if not response_streams:
        return chat_data

    stream_sequences: dict[str, int] = {}
    messages = chat_data.get('chat', {}).get('history', {}).get('messages')
    if isinstance(messages, dict):
        for stream in response_streams:
            message_id = stream.get('message_id')
            message = messages.get(message_id)
            if isinstance(message, dict):
                message['content'] = stream.get('content', '')
                message['output'] = stream.get('output') or []
                message['done'] = False
                if type(stream.get('sequence')) is int:
                    stream_sequences[message_id] = stream['sequence']

    legacy_messages = chat_data.get('chat', {}).get('messages')
    if isinstance(legacy_messages, list):
        streams_by_message_id = {stream.get('message_id'): stream for stream in response_streams}
        for message in legacy_messages:
            if isinstance(message, dict) and (stream := streams_by_message_id.get(message.get('id'))):
                message['content'] = stream.get('content', '')
                message['output'] = stream.get('output') or []
                message['done'] = False
                if type(stream.get('sequence')) is int:
                    stream_sequences[message['id']] = stream['sequence']

    if stream_sequences:
        chat_data['stream_sequences'] = stream_sequences

    return chat_data


async def is_open_shared_chat(shared, db: AsyncSession) -> bool:
    return await AccessGrants.has_anyone_access(
        resource_type='shared_chat',
        resource_id=shared.chat_id,
        permission='read',
        db=db,
    )


async def can_read_shared_chat(user, shared, db: AsyncSession) -> bool:
    if user.role == 'pending':
        return False
    if user.role == 'admin' and ENABLE_ADMIN_CHAT_ACCESS:
        return True
    if shared.user_id == user.id:
        return True
    return await AccessGrants.has_access(
        user_id=user.id,
        resource_type='shared_chat',
        resource_id=shared.chat_id,
        permission='read',
        db=db,
    )


async def chat_responses(chats, tags=None, db=None) -> list[ChatResponse]:
    """Full chats as the API returns them, with their tag ids in meta.tags."""
    if tags is None:
        tags = await Tags.get_tags_by_resources('chat', [chat.id for chat in chats], db=db)
    responses = []
    for chat in chats:
        response = ChatResponse.model_validate(chat, from_attributes=True)
        if chat.id in tags:
            response.meta = {**response.meta, 'tags': [tag['id'] for tag in tags[chat.id]]}
        responses.append(response)
    return responses


async def chat_response(chat, tags=None, db=None) -> ChatResponse:
    return (await chat_responses([chat], tags=tags, db=db))[0]


async def shared_chat_response(chat, user=None, db=None):
    from open_webui.models.users import Users

    data = (await chat_response(chat, db=db)).model_dump()
    if user is None or chat.user_id != user.id:
        data['variables'] = {}
        for key in ('params', 'tool_servers', 'tool_ids', 'filter_ids', 'variables'):
            data['chat'].pop(key, None)
        if data['chat'].get('files'):
            # The owner set these, but replies open them with the replier's access.
            owner = await Users.get_user_by_id(chat.user_id, db=db)
            data['chat']['files'] = (
                await get_accessible_folder_files(data['chat']['files'], owner, db=db) if owner else []
            )
    messages = list((data['chat'].get('history', {}).get('messages') or {}).values())
    messages.extend(data['chat'].get('messages') or [])
    authors = {}
    for message in messages:
        if message.get('role') == 'user':
            author = message.get('user')
            author = author if isinstance(author, dict) else {}
            author_id = message.get('user_id') or author.get('id') or chat.user_id
            message['user_id'] = author_id
            if author.get('id') == author_id and author.get('name'):
                authors[author_id] = {'id': author_id, 'name': author['name']}
        if user is None or (message.get('user_id') or chat.user_id) != user.id:
            meta = message.get('meta') or {}
            for key in ('meta', 'annotation', 'feedbackId'):
                message.pop(key, None)
            if meta.get('internal') is True:
                message['meta'] = {'internal': True, 'type': meta.get('type')}
    missing_ids = {message['user_id'] for message in messages if message.get('role') == 'user'} - authors.keys()
    if missing_ids:
        for author in await Users.get_users_by_user_ids(list(missing_ids), db=db):
            authors[author.id] = {'id': author.id, 'name': author.name}
    for message in messages:
        if message.get('role') == 'user':
            message['user'] = authors.get(message['user_id'], {'id': message['user_id'], 'name': ''})
    return data


def set_message_authors(chat: dict, user: UserModel) -> None:
    """Attribute client-supplied messages to the user."""
    messages = list((chat.get('history', {}).get('messages') or {}).values())
    messages.extend(chat.get('messages') or [])
    for message in messages:
        message['user_id'] = user.id
        if message.get('role') == 'user':
            message['user'] = {'id': user.id, 'name': user.name}


async def get_shared_machine(chat: ChatResponse, user: UserModel) -> dict:
    """The machine fields of somebody else's chat, if both the owner and this user may use the machine."""
    machine_id = machine_id_of(chat.chat)
    for user_id in (chat.user_id, user.id):
        if not machine_id or not await has_machine_access('user', user_id, machine_id, chat.user_id):
            return {}
    return {'machine_id': machine_id, 'working_directory': chat.chat.get('working_directory') or ''}


async def get_copied_chat_machine(user: UserModel, folder_id: str | None) -> dict:
    """The machine fields of a chat copied into this folder, if the folder fixes a machine this user may use."""
    if not folder_id or not await has_folder_write_access(user.id, folder_id):
        return {}
    machine_id = await get_folder_machine_mismatch(folder_id, None)
    folder = await Folders.get_folder_by_id(folder_id)
    if not machine_id or not await has_machine_access('user', user.id, machine_id, folder.user_id):
        return {}
    return {'machine_id': machine_id, 'working_directory': folder.data.get('working_directory') or ''}


async def add_active_state_to_chat_list(
    request: Request, chat_list: list[ChatTitleIdResponse], db: AsyncSession | None = None
) -> list[ChatTitleIdResponse]:
    in_progress_chats = await ChatMessages.get_in_progress_chats([chat.id for chat in chat_list], db=db)
    for chat in chat_list:
        chat.pending_approval = in_progress_chats.get(chat.id, False)
        chat.active = chat.id in in_progress_chats and await has_active_runs(request.app.state.redis, chat.id)

    return chat_list


async def get_folder_unread_counts(user_id: str, db: AsyncSession | None = None) -> dict[str, int]:
    user_folders = await Folders.get_folders_by_user_id(user_id, db=db)
    parent_by_id = {folder.id: folder.parent_id for folder in user_folders}
    unread_counts = dict.fromkeys(parent_by_id.keys(), 0)
    direct_unread_counts = await Chats.count_unread_by_folder_ids(user_id, list(parent_by_id.keys()), db=db)

    for unread_folder_id, unread_count in direct_unread_counts.items():
        current_id = unread_folder_id
        seen = set()
        while current_id and current_id not in seen:
            seen.add(current_id)
            if current_id in unread_counts:
                unread_counts[current_id] += unread_count
            current_id = parent_by_id.get(current_id)

    return unread_counts


class ChatConfigForm(BaseModel):
    CONTEXT_COMPACTION_MODEL: str | None = ''
    ENABLE_CONTEXT_COMPACTION: bool
    CONTEXT_COMPACTION_TOKEN_THRESHOLD: int | None = None
    CONTEXT_COMPACTION_TOKEN_CAP: int | None = None
    CONTEXT_COMPACTION_RETENTION_PERCENTAGE: int | None = None
    CONTEXT_COMPACTION_PROMPT_TEMPLATE: str
    VISUALIZATION_PROMPT_TEMPLATE: str = ''
    ENABLE_TOOL_PERMISSIONS: bool = False
    ENABLE_TOOL_CALL_LABELS: bool = False
    ENABLE_TOOL_PERMISSIONS_AUTO: bool = False
    TOOL_PERMISSIONS_AUTO_ENGINE: Literal['', 'decisions'] = ''
    TOOL_PERMISSIONS_AUTO_PROMPT: str = ''
    TOOL_PERMISSIONS_AUTO_DECISIONS_API_BASE_URL: str = 'https://api.openai.com/v1'
    TOOL_PERMISSIONS_AUTO_DECISIONS_API_KEY: str = ''
    TOOL_PERMISSIONS_AUTO_DECISIONS_MODEL: str = 'gpt-6-luna'
    TOOL_PERMISSIONS_AUTO_DECISIONS_THRESHOLD: float = Field(default=0.5, ge=0, le=1, allow_inf_nan=False)
    ENABLE_TOOL_SEARCH: bool = False
    TOOL_SEARCH_ENGINE: Literal['bm25', 'embeddings', 'decisions', 'structured_outputs'] = 'bm25'
    TOOL_SEARCH_DECISIONS_API_BASE_URL: str = 'https://api.openai.com/v1'
    TOOL_SEARCH_DECISIONS_API_KEY: str = ''
    TOOL_SEARCH_DECISIONS_MODEL: str = 'gpt-6-luna'
    TOOL_SEARCH_DECISIONS_THRESHOLD: float = Field(default=0.5, ge=0, le=1, allow_inf_nan=False)
    TOOL_SEARCH_DECISIONS_PROMPT: str = ''
    TOOL_SEARCH_STRUCTURED_OUTPUTS_MODEL: str = ''
    TOOL_SEARCH_DEFER_THRESHOLD: int = 400
    TOOL_SEARCH_ALWAYS_LOADED: list[str] = []
    TOOL_SEARCH_DEFER_BUILTIN_TOOLS: bool = True
    TOOL_SEARCH_LIST_TOOLS: bool = True
    ENABLE_PROGRAMMATIC_TOOL_CALLING: bool = False
    PROGRAMMATIC_TOOL_CALLING_TIMEOUT: int = 30

    @field_validator('TOOL_SEARCH_DECISIONS_API_BASE_URL', 'TOOL_PERMISSIONS_AUTO_DECISIONS_API_BASE_URL')
    @classmethod
    def normalize_decisions_url(cls, value: str) -> str:
        return value.strip().rstrip('/')

    @field_validator(
        'TOOL_SEARCH_DECISIONS_MODEL', 'TOOL_SEARCH_STRUCTURED_OUTPUTS_MODEL', 'TOOL_PERMISSIONS_AUTO_DECISIONS_MODEL'
    )
    @classmethod
    def normalize_decisions_model(cls, value: str) -> str:
        return value.strip()

    @field_validator('TOOL_SEARCH_DECISIONS_PROMPT', 'TOOL_PERMISSIONS_AUTO_PROMPT', 'VISUALIZATION_PROMPT_TEMPLATE')
    @classmethod
    def normalize_review_prompt(cls, value: str) -> str:
        return value if value.strip() else ''

    @model_validator(mode='after')
    def validate_tool_search(self):
        if self.ENABLE_TOOL_PERMISSIONS_AUTO and self.TOOL_PERMISSIONS_AUTO_ENGINE == 'decisions':
            validate_decisions_config(
                self.TOOL_PERMISSIONS_AUTO_DECISIONS_API_BASE_URL, self.TOOL_PERMISSIONS_AUTO_DECISIONS_MODEL
            )
        if self.ENABLE_TOOL_SEARCH and self.TOOL_SEARCH_ENGINE == 'decisions':
            validate_decisions_config(self.TOOL_SEARCH_DECISIONS_API_BASE_URL, self.TOOL_SEARCH_DECISIONS_MODEL)
        if (
            self.ENABLE_TOOL_SEARCH
            and self.TOOL_SEARCH_ENGINE == 'structured_outputs'
            and not self.TOOL_SEARCH_STRUCTURED_OUTPUTS_MODEL
        ):
            raise ValueError('Structured Outputs search requires a model.')
        return self


class ChatConfigResponse(ChatConfigForm):
    DEFAULT_TOOL_PERMISSIONS_AUTO_PROMPT: str = DEFAULT_TOOL_PERMISSIONS_AUTO_PROMPT
    DEFAULT_TOOL_SEARCH_DECISIONS_PROMPT: str = DEFAULT_TOOL_SEARCH_DECISIONS_PROMPT
    TOOL_SEARCH_EMBEDDING_MODEL: str = ''


class CompactChatForm(BaseModel):
    model: str | None = None


async def get_chat_config_values() -> dict:
    values = await Config.get_many(*CHAT_CONFIG_KEYS.values(), 'rag.embedding_model')
    config = {field: values[storage_key] for field, storage_key in CHAT_CONFIG_KEYS.items() if storage_key in values}
    if config.get('CONTEXT_COMPACTION_MODEL') is None:
        config['CONTEXT_COMPACTION_MODEL'] = ''
    if config.get('CONTEXT_COMPACTION_TOKEN_CAP') is None:
        config['CONTEXT_COMPACTION_TOKEN_CAP'] = config.get('CONTEXT_COMPACTION_TOKEN_THRESHOLD', 80000)
    if config.get('CONTEXT_COMPACTION_RETENTION_PERCENTAGE') is None:
        config['CONTEXT_COMPACTION_RETENTION_PERCENTAGE'] = 40
    auto_config = await get_tool_permissions_auto_config()
    config['TOOL_PERMISSIONS_AUTO_PROMPT'] = auto_config['prompt']
    for key in ('api_base_url', 'api_key', 'model', 'threshold'):
        config[f'TOOL_PERMISSIONS_AUTO_DECISIONS_{key.upper()}'] = auto_config[key]
    config['DEFAULT_TOOL_PERMISSIONS_AUTO_PROMPT'] = DEFAULT_TOOL_PERMISSIONS_AUTO_PROMPT
    config['DEFAULT_TOOL_SEARCH_DECISIONS_PROMPT'] = DEFAULT_TOOL_SEARCH_DECISIONS_PROMPT
    config['TOOL_SEARCH_EMBEDDING_MODEL'] = values.get('rag.embedding_model') or ''
    return config


def chat_config_updates(data: dict) -> dict:
    return {CHAT_CONFIG_KEYS[field]: value for field, value in data.items() if field in CHAT_CONFIG_KEYS}


async def require_chat_import_permission(request: Request, user, db: AsyncSession):
    if user.role != 'admin' and not await has_permission(
        user.id, 'chat.import', await Config.get('user.permissions'), db=db
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )


# Get Chat List
# Let the record outlive the session, so that what was
# learned here not need to be learned again.


@router.get('/', response_model=list[ChatTitleIdResponse])
@router.get('/list', response_model=list[ChatTitleIdResponse])
async def get_session_user_chat_list(
    request: Request,
    user=Depends(get_verified_user),
    page: int | None = None,
    limit: int | None = Query(None, ge=1),
    include_pinned: bool | None = False,
    include_folders: bool | None = False,
    sort_by: str = 'updated_at',
    sort_dir: str = 'desc',
    status: Literal['active', 'archived', 'all'] = 'active',
    db: AsyncSession = Depends(get_async_session),
):
    try:
        if page is not None:
            # Page size; a caller may ask for fewer, never more.
            limit = min(limit or 60, 60)
            skip = (page - 1) * limit

            chats = await Chats.get_chat_title_id_list_by_user_id(
                user.id,
                include_folders=include_folders,
                include_pinned=include_pinned,
                sort_by=sort_by,
                sort_dir=sort_dir,
                skip=skip,
                limit=limit,
                status=status,
                db=db,
            )
        else:
            chats = await Chats.get_chat_title_id_list_by_user_id(
                user.id,
                include_folders=include_folders,
                include_pinned=include_pinned,
                sort_by=sort_by,
                sort_dir=sort_dir,
                status=status,
                db=db,
            )
        return await add_active_state_to_chat_list(request, chats, db=db)
    except Exception as e:
        log.exception(e)
        # `status` here is the query parameter, so the code is written out.
        raise HTTPException(status_code=400, detail=ERROR_MESSAGES.DEFAULT())


@router.post('/read')
async def mark_chats_read_by_user_id(
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    return {
        'updated_count': await Chats.mark_chats_read_by_user_id(user.id, db=db),
        'folder_unread_counts': await get_folder_unread_counts(user.id, db=db),
    }


# Get Chat Usage Stats
# EXPERIMENTAL: may be removed in future releases


@router.get('/stats/usage', response_model=ChatUsageStatsListResponse)
async def get_session_user_chat_usage_stats(
    items_per_page: int | None = 50,
    page: int | None = 1,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    try:
        limit = items_per_page
        skip = (page - 1) * limit

        result = await Chats.get_chats_by_user_id(user.id, skip=skip, limit=limit, db=db)

        chats = result.items
        total = result.total
        tags = await Tags.get_tags_by_resources('chat', [chat.id for chat in chats], db=db)

        chat_stats = []
        for chat in chats:
            messages_map = chat.chat.get('history', {}).get('messages', {})
            message_id = chat.chat.get('history', {}).get('currentId')

            if messages_map and message_id:
                try:
                    history_models = {}
                    history_message_count = len(messages_map)
                    history_user_messages = []
                    history_assistant_messages = []

                    for message in messages_map.values():
                        if message.get('role', '') == 'user':
                            history_user_messages.append(message)
                        elif message.get('role', '') == 'assistant':
                            history_assistant_messages.append(message)
                            model = message.get('model', None)
                            if model:
                                if model not in history_models:
                                    history_models[model] = 0
                                history_models[model] += 1

                    average_user_message_content_length = (
                        sum(len(message.get('content', '')) for message in history_user_messages)
                        / len(history_user_messages)
                        if len(history_user_messages) > 0
                        else 0
                    )
                    average_assistant_message_content_length = (
                        sum(len(message.get('content', '')) for message in history_assistant_messages)
                        / len(history_assistant_messages)
                        if len(history_assistant_messages) > 0
                        else 0
                    )

                    response_times = []
                    for message in history_assistant_messages:
                        user_message_id = message.get('parentId', None)
                        if user_message_id and user_message_id in messages_map:
                            user_message = messages_map[user_message_id]
                            response_time = message.get('timestamp', 0) - user_message.get('timestamp', 0)

                            response_times.append(response_time)

                    average_response_time = sum(response_times) / len(response_times) if len(response_times) > 0 else 0

                    message_list = get_message_list(messages_map, message_id)
                    message_count = len(message_list)

                    models = {}
                    for message in reversed(message_list):
                        if message.get('role') == 'assistant':
                            model = message.get('model', None)
                            if model:
                                if model not in models:
                                    models[model] = 0
                                models[model] += 1

                            annotation = message.get('annotation', {})

                    chat_stats.append(
                        {
                            'id': chat.id,
                            'models': models,
                            'message_count': message_count,
                            'history_models': history_models,
                            'history_message_count': history_message_count,
                            'history_user_message_count': len(history_user_messages),
                            'history_assistant_message_count': len(history_assistant_messages),
                            'average_response_time': average_response_time,
                            'average_user_message_content_length': average_user_message_content_length,
                            'average_assistant_message_content_length': average_assistant_message_content_length,
                            'tags': [tag['id'] for tag in tags.get(chat.id, [])],
                            'last_message_at': message_list[-1].get('timestamp', None),
                            'updated_at': chat.updated_at,
                            'created_at': chat.created_at,
                        }
                    )
                except Exception as e:
                    pass

        return ChatUsageStatsListResponse(items=chat_stats, total=total)

    except Exception as e:
        log.exception(e)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=ERROR_MESSAGES.DEFAULT())


# Get Chat Stats Export


CHAT_EXPORT_PAGE_ITEM_COUNT = 10


class ChatStatsExportList(BaseModel):
    type: str = 'chats'
    items: list[ChatStatsExport]
    total: int
    page: int


def _process_chat_for_export(chat, chat_tags: list[dict]) -> ChatStatsExport | None:
    try:

        def get_message_content_length(message):
            content = message.get('content', '')
            if isinstance(content, str):
                return len(content)
            elif isinstance(content, list):
                return sum(len(item.get('text', '')) for item in content if item.get('type') == 'text')
            return 0

        messages_map = chat.chat.get('history', {}).get('messages', {})
        message_id = chat.chat.get('history', {}).get('currentId')

        history_models = {}
        history_message_count = len(messages_map)
        history_user_messages = []
        history_assistant_messages = []

        export_messages = {}
        for key, message in messages_map.items():
            try:
                content_length = get_message_content_length(message)

                # Extract rating safely
                rating = message.get('annotation', {}).get('rating')
                tags = message.get('annotation', {}).get('tags')

                message_stat = MessageStats(
                    id=message.get('id'),
                    role=message.get('role'),
                    model=message.get('model'),
                    timestamp=message.get('timestamp'),
                    content_length=content_length,
                    token_count=None,  # Populate if available, e.g. message.get("info", {}).get("token_count")
                    rating=rating,
                    tags=tags,
                )

                export_messages[key] = message_stat

                # Aggregation logic (copied/adapted from usage stats)
                role = message.get('role', '')
                if role == 'user':
                    history_user_messages.append(message)
                elif role == 'assistant':
                    history_assistant_messages.append(message)
                    model = message.get('model')
                    if model:
                        if model not in history_models:
                            history_models[model] = 0
                        history_models[model] += 1
            except Exception as e:
                log.debug('Error processing message %s: %s', key, e)
                continue

        # Calculate Averages
        average_user_message_content_length = (
            sum(get_message_content_length(m) for m in history_user_messages) / len(history_user_messages)
            if history_user_messages
            else 0
        )

        average_assistant_message_content_length = (
            sum(get_message_content_length(m) for m in history_assistant_messages) / len(history_assistant_messages)
            if history_assistant_messages
            else 0
        )

        # Response Times
        response_times = []
        for message in history_assistant_messages:
            user_message_id = message.get('parentId', None)
            if user_message_id and user_message_id in messages_map:
                user_message = messages_map[user_message_id]
                # Ensure timestamps exist
                t1 = message.get('timestamp')
                t0 = user_message.get('timestamp')
                if t1 and t0:
                    response_times.append(t1 - t0)

        average_response_time = sum(response_times) / len(response_times) if response_times else 0

        # Current Message List Logic (Main path)
        message_list = get_message_list(messages_map, message_id)
        message_count = len(message_list)
        models = {}
        for message in reversed(message_list):
            if message.get('role') == 'assistant':
                model = message.get('model')
                if model:
                    if model not in models:
                        models[model] = 0
                    models[model] += 1

        # Construct Aggregate Stats
        stats = AggregateChatStats(
            average_response_time=average_response_time,
            average_user_message_content_length=average_user_message_content_length,
            average_assistant_message_content_length=average_assistant_message_content_length,
            models=models,
            message_count=message_count,
            history_models=history_models,
            history_message_count=history_message_count,
            history_user_message_count=len(history_user_messages),
            history_assistant_message_count=len(history_assistant_messages),
        )

        # Construct Chat Body
        chat_body = ChatBody(history=ChatHistoryStats(messages=export_messages, currentId=message_id))

        return ChatStatsExport(
            id=chat.id,
            user_id=chat.user_id,
            created_at=chat.created_at,
            updated_at=chat.updated_at,
            tags=[tag['id'] for tag in chat_tags],
            stats=stats,
            chat=chat_body,
        )
    except Exception as e:
        log.exception(f'Error exporting stats for chat {chat.id}: {e}')
        return None


async def calculate_chat_stats(user_id, skip=0, limit=10, filter=None):
    if filter is None:
        filter = {}

    result = await Chats.get_chats_by_user_id(
        user_id,
        skip=skip,
        limit=limit,
        filter=filter,
    )

    tags = await Tags.get_tags_by_resources('chat', [chat.id for chat in result.items])
    chat_stats_export_list = []
    for chat in result.items:
        chat_stat = _process_chat_for_export(chat, tags.get(chat.id, []))
        if chat_stat:
            chat_stats_export_list.append(chat_stat)

    return chat_stats_export_list, result.total


async def generate_chat_stats_jsonl_generator(user_id, filter):
    """
    Async generator for streaming chat stats export.

    NOTE: We intentionally do NOT pass a shared db session here. Instead, we let
    each batch create its own short-lived session via get_async_db_context(None).
    This is critical for SQLite in low-resource environments because:
    1. SQLite uses file-level locking
    2. Holding a session open for the entire streaming duration blocks other requests
    3. Short-lived sessions release locks between batches, allowing other operations
    """
    skip = 0
    limit = CHAT_EXPORT_PAGE_ITEM_COUNT

    while True:
        # Each batch gets its own session that closes after the query
        result = await Chats.get_chats_by_user_id(
            user_id,
            filter=filter,
            skip=skip,
            limit=limit,
            db=None,  # Let get_async_db_context create a fresh session per batch
        )
        if not result.items:
            break

        tags = await Tags.get_tags_by_resources('chat', [chat.id for chat in result.items])
        for chat in result.items:
            try:
                chat_stat = _process_chat_for_export(chat, tags.get(chat.id, []))
                if chat_stat:
                    yield chat_stat.model_dump_json() + '\n'
            except Exception as e:
                log.exception(f'Error processing chat {chat.id}: {e}')

        skip += limit


@router.get('/stats/export', response_model=ChatStatsExportList)
async def export_chat_stats(
    request: Request,
    updated_at: int | None = None,
    page: int | None = 1,
    stream: bool = False,
    user=Depends(get_verified_user),
):
    # Check if the user has permission to share/export chats
    if (user.role != 'admin') and (not await Config.get('ui.enable_community_sharing')):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )

    try:
        # Fetch chats with date filtering
        filter = {'order_by': 'updated_at', 'direction': 'asc'}

        if updated_at:
            filter['updated_at'] = updated_at

        if stream:
            return StreamingResponse(
                generate_chat_stats_jsonl_generator(user.id, filter),
                media_type='application/x-ndjson',
                headers={'Content-Disposition': f'attachment; filename=chat-stats-export-{user.id}.jsonl'},
            )
        else:
            limit = CHAT_EXPORT_PAGE_ITEM_COUNT
            skip = (page - 1) * limit

            chat_stats_export_list, total = await calculate_chat_stats(user.id, skip, limit, filter)

            return ChatStatsExportList(items=chat_stats_export_list, total=total, page=page)

    except Exception as e:
        log.debug('Error exporting chat stats: %s', e)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=ERROR_MESSAGES.DEFAULT())


# Get Single Chat Stats Export


@router.get('/stats/export/{chat_id}', response_model=ChatStatsExport | None)
async def export_single_chat_stats(
    request: Request,
    chat_id: str,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    """
    Export stats for exactly one chat by ID.
    Returns ChatStatsExport for the specified chat.
    """
    # Check if the user has permission to share/export chats
    if (user.role != 'admin') and (not await Config.get('ui.enable_community_sharing')):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )

    try:
        chat = await Chats.get_chat_by_id(chat_id, db=db)

        if not chat:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=ERROR_MESSAGES.NOT_FOUND,
            )

        # Verify the chat belongs to the user (unless admin)
        if chat.user_id != user.id and not (user.role == 'admin' and ENABLE_ADMIN_CHAT_ACCESS):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
            )

        tags = await Tags.get_tags_by_resources('chat', [chat.id], db=db)
        # Process the chat for export (pure computation, no DB)
        chat_stats = _process_chat_for_export(chat, tags.get(chat.id, []))

        if not chat_stats:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail='Failed to process chat stats',
            )

        return chat_stats

    except HTTPException:
        raise
    except Exception as e:
        log.debug('Error exporting single chat stats: %s', e)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=ERROR_MESSAGES.DEFAULT())


@router.delete('/', response_model=bool)
async def delete_all_user_chats(
    request: Request,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    if user.role == 'user' and not await has_permission(user.id, 'chat.delete', await Config.get('user.permissions')):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )

    chat_ids = await Chats.get_chat_ids_by_user_id(user.id, db=db)
    result = await Chats.delete_chats_by_user_id(user.id, db=db)
    if result:
        # Delete first so stopped sub-agents have no chat to report back to.
        for chat_id in chat_ids:
            await stop_item_runs(request.app.state.redis, chat_id)

        await publish_event(
            request,
            EVENTS.CHAT_ALL_DELETED,
            actor=user,
            subject_id=user.id,
            subject_type='user',
        )
    return result


# Get User Chat List


@router.get('/list/user/{user_id}', response_model=list[ChatTitleIdResponse])
async def get_user_chat_list_by_user_id(
    request: Request,
    user_id: str,
    page: int | None = None,
    query: str | None = None,
    order_by: str | None = None,
    direction: str | None = None,
    archived: bool | None = None,
    user=Depends(get_admin_user),
    db: AsyncSession = Depends(get_async_session),
):
    """List chat summaries for a given user (admin-only endpoint)."""
    if not ENABLE_ADMIN_CHAT_ACCESS:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)

    effective_page = page if page is not None else 1
    limit = 60
    skip = (effective_page - 1) * limit

    filter = {}
    if query:
        filter['query'] = query
    if order_by:
        filter['order_by'] = order_by
    if direction:
        filter['direction'] = direction
    if archived is not None:
        filter['archived'] = archived

    chats = await Chats.get_chat_list_by_user_id(
        user_id, include_archived=True, filter=filter, skip=skip, limit=limit, db=db
    )
    return await add_active_state_to_chat_list(request, chats, db=db)


# Create New Chat


@router.post('/new', response_model=ChatResponse | None)
async def create_new_chat(
    request: Request,
    form_data: ChatForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    if form_data.folder_id is not None and not await has_folder_write_access(user.id, form_data.folder_id, db=db):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )
    if form_data.task_id is not None:
        # A chat started from a task runs in the task's folder.
        from open_webui.models.tasks import Tasks
        from open_webui.utils.access_control.tasks import has_task_access

        task = await Tasks.get_task_by_id(form_data.task_id, db=db)
        if (
            task is None
            or task.folder_id != form_data.folder_id
            or not await has_task_access(user.id, task, 'read', db)
        ):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ERROR_MESSAGES.NOT_FOUND)
    normalize_machine_id(form_data.chat)
    await require_chat_folder_machine(form_data.folder_id, machine_id_of(form_data.chat))
    directory = await get_folder_directory(form_data.folder_id)
    if directory and machine_id_of(form_data.chat):
        form_data.chat['working_directory'] = directory

    try:
        set_message_authors(form_data.chat, user)
        await filter_chat_files(form_data.chat, user)
        chat = await Chats.insert_new_chat(str(uuid4()), user.id, form_data, db=db)
        await publish_event(
            request,
            EVENTS.CHAT_CREATED,
            actor=user,
            subject_id=chat.id,
            data={'title': chat.title, 'folder_id': chat.folder_id},
        )
        return await chat_response(chat, db=db)
    except HTTPException:
        raise
    except Exception as e:
        log.exception(e)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=ERROR_MESSAGES.DEFAULT())


# Import Chats


@router.post('/import', response_model=list[ChatResponse])
async def import_chats(
    request: Request,
    form_data: ChatsImportForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    await require_chat_import_permission(request, user, db)

    try:
        folder_ids = {chat_form.folder_id for chat_form in form_data.chats}
        machines = {folder_id: await get_copied_chat_machine(user, folder_id) for folder_id in folder_ids}
        for chat_form in form_data.chats:
            set_message_authors(chat_form.chat, user)
            await filter_chat_files(chat_form.chat, user)
            chat_form.chat = close_pending_work(chat_form.chat, user.id, chat_form.current_message_id)
            chat_form.current_message_id = chat_form.chat['history']['currentId']
            chat_form.chat.update(machines[chat_form.folder_id])
        chats = await Chats.import_chats(user.id, form_data.chats, db=db)
        responses = await chat_responses(chats, db=db)
        await Tags.ensure_tags_exist(
            list({tag_id for response in responses for tag_id in response.meta.get('tags', [])}), user.id, db=db
        )
        await publish_event(
            request,
            EVENTS.CHAT_IMPORTED,
            actor=user,
            subject_type='chat.import',
            data={'count': len(chats), 'chat_ids': [chat.id for chat in chats]},
        )
        return responses
    except HTTPException:
        raise
    except Exception as e:
        log.exception(e)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=ERROR_MESSAGES.DEFAULT())


# Chat Config


@router.get('/config', response_model=ChatConfigResponse)
async def get_chat_config(user=Depends(get_admin_user)):
    return await get_chat_config_values()


@router.post('/config', response_model=ChatConfigResponse)
async def set_chat_config(form_data: ChatConfigForm, user=Depends(get_admin_user)):
    # Older clients do not send the engine settings; preserve their saved values.
    updates = form_data.model_dump()
    current = await get_chat_config_values()
    for field in ChatConfigForm.model_fields:
        if (
            field
            in {
                'TOOL_SEARCH_ENGINE',
                'TOOL_SEARCH_LIST_TOOLS',
                'ENABLE_TOOL_PERMISSIONS_AUTO',
                'ENABLE_TOOL_CALL_LABELS',
                'ENABLE_PROGRAMMATIC_TOOL_CALLING',
                'PROGRAMMATIC_TOOL_CALLING_TIMEOUT',
                'VISUALIZATION_PROMPT_TEMPLATE',
            }
            or field.startswith(('TOOL_SEARCH_DECISIONS_', 'TOOL_SEARCH_STRUCTURED_OUTPUTS_', 'TOOL_PERMISSIONS_AUTO_'))
        ) and (field not in form_data.model_fields_set):
            updates[field] = current.get(field, updates[field])
    try:
        form_data = ChatConfigForm.model_validate(updates)
    except ValidationError as error:
        raise HTTPException(422, detail=error.errors(include_input=False, include_context=False)) from None
    threshold = form_data.CONTEXT_COMPACTION_TOKEN_THRESHOLD
    if threshold is None:
        threshold = CONTEXT_COMPACTION_TOKEN_THRESHOLD
    threshold = max(1, int(threshold))
    token_cap = max(1, int(form_data.CONTEXT_COMPACTION_TOKEN_CAP or threshold))
    retention_percentage = form_data.CONTEXT_COMPACTION_RETENTION_PERCENTAGE
    if retention_percentage is None:
        retention_percentage = CONTEXT_COMPACTION_RETENTION_PERCENTAGE
    retention_percentage = min(50, max(10, int(retention_percentage)))
    tool_search_defer_threshold = max(0, int(form_data.TOOL_SEARCH_DEFER_THRESHOLD))
    tool_search_always_loaded = [item.strip() for item in form_data.TOOL_SEARCH_ALWAYS_LOADED if item.strip()]
    await Config.upsert(
        chat_config_updates(
            {
                **form_data.model_dump(),
                'CONTEXT_COMPACTION_MODEL': form_data.CONTEXT_COMPACTION_MODEL or '',
                'CONTEXT_COMPACTION_TOKEN_THRESHOLD': threshold,
                'CONTEXT_COMPACTION_TOKEN_CAP': token_cap,
                'CONTEXT_COMPACTION_RETENTION_PERCENTAGE': retention_percentage,
                'TOOL_SEARCH_DEFER_THRESHOLD': tool_search_defer_threshold,
                'TOOL_SEARCH_ALWAYS_LOADED': tool_search_always_loaded,
                'PROGRAMMATIC_TOOL_CALLING_TIMEOUT': max(1, form_data.PROGRAMMATIC_TOOL_CALLING_TIMEOUT),
            }
        )
    )
    return await get_chat_config_values()


# Get Chats


@router.get('/search', response_model=list[ChatTitleIdResponse])
async def search_user_chats(
    request: Request,
    text: str,
    page: int | None = None,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    if page is None:
        page = 1

    limit = 60
    skip = (page - 1) * limit

    chat_list = await Chats.get_chats_by_user_id_and_search_text(user.id, text, skip=skip, limit=limit, db=db)

    return await add_active_state_to_chat_list(request, chat_list, db=db)


@router.get('/{id}/search/snippet', response_model=str | None)
async def get_chat_search_snippet(
    id: str,
    text: str,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    snippets = await Chats.get_chat_search_snippets([id], user.id, text, db=db)
    return snippets.get(id)


# Get Chats By Folder Id


@router.get('/folder/{folder_id}', response_model=list[ChatResponse])
async def get_chats_by_folder_id(
    folder_id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    folder_ids = [folder_id]
    children_folders = await Folders.get_children_folders_by_id_and_user_id(folder_id, user.id, db=db)
    if children_folders:
        folder_ids.extend([folder.id for folder in children_folders])

    return await chat_responses(await Chats.get_chats_by_folder_ids_and_user_id(folder_ids, user.id, db=db), db=db)


@router.get('/folder/{folder_id}/list', response_model=list[ChatTitleIdResponse])
async def get_chat_list_by_folder_id(
    request: Request,
    folder_id: str,
    page: int | None = 1,
    sort_by: str = 'unread_updated_at',
    sort_dir: str = 'desc',
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    try:
        limit = 10
        skip = (page - 1) * limit

        chats = await Chats.get_chats_by_folder_id_and_user_id(
            folder_id,
            user.id,
            skip=skip,
            limit=limit,
            sort_by=sort_by,
            sort_dir=sort_dir,
            db=db,
        )
        return await add_active_state_to_chat_list(request, chats, db=db)

    except Exception as e:
        log.exception(e)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=ERROR_MESSAGES.DEFAULT())


# Get Pinned Chats


@router.get('/pinned', response_model=list[ChatTitleIdResponse])
async def get_user_pinned_chats(
    request: Request, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    chats = await Chats.get_pinned_chats_by_user_id(user.id, db=db)
    return await add_active_state_to_chat_list(request, chats, db=db)


# Get Chats

CHAT_EXPORT_BATCH_SIZE = 100


async def generate_chat_export_ndjson(user_id: str):
    """
    Async generator that streams all user chats as NDJSON (one JSON object per line).

    Pages through chat ids and loads one full chat at a time, so memory never
    holds more than the largest chat. Uses short-lived DB sessions to avoid
    holding locks for the entire duration, which is critical for SQLite.
    """
    skip = 0

    while True:
        chat_list = await Chats.get_chat_list_by_user_id(
            user_id,
            include_archived=True,
            skip=skip,
            limit=CHAT_EXPORT_BATCH_SIZE,
        )
        if not chat_list:
            break

        tags = await Tags.get_tags_by_resources('chat', [item.id for item in chat_list])
        for item in chat_list:
            chat = await Chats.get_chat_by_id(item.id)
            if chat is None:
                log.warning(f'Skipping chat {item.id} in export: it could not be loaded')
                continue
            try:
                yield (await chat_response(chat, tags=tags)).model_dump_json() + '\n'
            except Exception as e:
                log.exception(f'Error serializing chat {chat.id}: {e}')

        if len(chat_list) < CHAT_EXPORT_BATCH_SIZE:
            break

        skip += CHAT_EXPORT_BATCH_SIZE


@router.get('/all')
async def get_user_chats(user=Depends(get_verified_user)):
    return StreamingResponse(
        generate_chat_export_ndjson(user.id),
        media_type='application/x-ndjson',
    )


# Get Archived Chats


@router.get('/all/archived', response_model=list[ChatResponse])
async def get_user_archived_chats(user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    return await chat_responses(await Chats.get_archived_chats_by_user_id(user.id, db=db), db=db)


# Get All Tags


@router.get('/all/tags', response_model=list[TagModel])
async def get_all_user_tags(user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    try:
        tags = await Tags.get_tags_by_user_id(user.id, db=db)
        return tags
    except Exception as e:
        log.exception(e)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=ERROR_MESSAGES.DEFAULT())


# Get All Chats In DB


@router.get('/all/db', response_model=list[ChatResponse])
async def get_all_user_chats_in_db(user=Depends(get_admin_user), db: AsyncSession = Depends(get_async_session)):
    if not ENABLE_ADMIN_EXPORT:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
    return await chat_responses(await Chats.get_chats(db=db), db=db)


# Get Archived Chats


@router.get('/archived', response_model=list[ChatTitleIdResponse])
async def get_archived_session_user_chat_list(
    request: Request,
    page: int | None = None,
    query: str | None = None,
    order_by: str | None = None,
    direction: str | None = None,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    if page is None:
        page = 1

    limit = 60
    skip = (page - 1) * limit

    filter = {}
    if query:
        filter['query'] = query
    if order_by:
        filter['order_by'] = order_by
    if direction:
        filter['direction'] = direction

    chats = await Chats.get_archived_chat_list_by_user_id(
        user.id,
        filter=filter,
        skip=skip,
        limit=limit,
        db=db,
    )
    return await add_active_state_to_chat_list(request, chats, db=db)


# Get Archived Chats Count


@router.get('/archived/count', response_model=int)
async def get_archived_session_user_chat_count(
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    return await Chats.count_archived_chats_by_user_id(user.id, db=db)


# Archive All Chats


@router.post('/archive/all', response_model=bool)
async def archive_all_chats(
    request: Request, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    result = await Chats.archive_all_chats_by_user_id(user.id, db=db)
    if result:
        active_ids = await list_active_item_ids(request.app.state.redis)
        owners = await Chats.get_owner_ids_by_chat_ids(active_ids, db=db)
        for chat_id, owner_id in owners.items():
            if owner_id == user.id:
                await stop_item_runs(request.app.state.redis, chat_id)
        await publish_event(request, EVENTS.CHAT_ARCHIVED, actor=user, subject_id=user.id, subject_type='user')
    return result


# Unarchive All Chats


@router.post('/unarchive/all', response_model=bool)
async def unarchive_all_chats(
    request: Request, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    chats = await Chats.get_archived_chat_list_by_user_id(user.id, limit=None, db=db)
    tags = await Tags.get_tags_by_resources('chat', [chat.id for chat in chats], db=db)
    tag_ids = {tag['id'] for chat_tags in tags.values() for tag in chat_tags}
    result = await Chats.unarchive_all_chats_by_user_id(user.id, db=db)
    if result:
        await Tags.ensure_tags_exist(list(tag_ids), user.id, db=db)
        await publish_event(request, EVENTS.CHAT_UNARCHIVED, actor=user, subject_id=user.id, subject_type='user')
    return result


# Unshare All Chats


@router.delete('/share/all', response_model=bool)
async def unshare_all_chats(
    request: Request, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    # Collect chat_ids that have shares so we can clear share_id and access grants
    chat_ids = await Chats.get_shared_chat_ids_by_user_id(user.id, db=db)

    # Delete all shared_chat rows for this user
    result = await SharedChats.delete_all_by_user_id(user.id, db=db)

    # Clear share_id on the original chats and remove access grants
    for chat_id in chat_ids:
        await Chats.update_chat_share_id_by_id(chat_id, None, db=db)
        await AccessGrants.set_access_grants('shared_chat', chat_id, [], db=db)

    if result:
        await publish_event(
            request,
            EVENTS.CHAT_UNSHARED,
            actor=user,
            subject_id=user.id,
            subject_type='user',
            data={'count': len(chat_ids), 'chat_ids': chat_ids},
        )
    return result


@router.get('/shared', response_model=list[SharedChatResponse])
async def get_shared_session_user_chat_list(
    page: int | None = None,
    query: str | None = None,
    order_by: str | None = None,
    direction: str | None = None,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    if page is None:
        page = 1

    limit = 60
    skip = (page - 1) * limit

    filter = {}
    if query:
        filter['query'] = query
    if order_by:
        filter['order_by'] = order_by
    if direction:
        filter['direction'] = direction

    return await SharedChats.get_by_user_id(
        user.id,
        filter=filter,
        skip=skip,
        limit=limit,
        db=db,
    )


# Get Shared Chat By Id


@router.get('/share/{share_id}', response_model=ChatAccessResponse | None)
async def get_shared_chat_by_id(
    share_id: str, user=Depends(get_optional_verified_user), db: AsyncSession = Depends(get_async_session)
):
    shared = await SharedChats.get_by_id(share_id, db=db)
    if shared:
        if await is_open_shared_chat(shared, db=db) or (
            user is not None and await can_read_shared_chat(user, shared, db=db)
        ):
            live = (
                shared.chat.get('share_mode') == 'continue'
                and user is not None
                and await Chats.has_chat_access(shared.chat_id, user, db=db, permission='write')
            )
            chat = (
                await Chats.get_chat_by_id(shared.chat_id, db=db)
                if live
                else await Chats.get_chat_by_share_id(share_id, db=db)
            )
            if chat:
                data = await shared_chat_response(chat, user, db=db)
                data['write_access'] = live
                data['chat']['share_mode'] = shared.chat.get('share_mode')
                return data

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED if user else ERROR_MESSAGES.INVALID_TOKEN,
        )

    # Fallback: admins can also access any chat directly by chat ID
    chat = None
    if user is not None and user.role == 'admin' and ENABLE_ADMIN_CHAT_ACCESS:
        chat = await Chats.get_chat_by_id(share_id, db=db)
        if chat:
            data = await shared_chat_response(chat, user, db=db)
            data['write_access'] = await Chats.has_chat_access(chat.id, user, db=db, permission='write', chat=chat)
            return data

    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.NOT_FOUND)


# Get Chats By Tags


class TagForm(BaseModel):
    name: str


class TagFilterForm(TagForm):
    skip: int | None = 0
    limit: int | None = 50


@router.post('/tags', response_model=list[ChatTitleIdResponse])
async def get_user_chat_list_by_tag_name(
    request: Request,
    form_data: TagFilterForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    chats = await Chats.get_chat_list_by_user_id_and_tag_name(
        user.id, form_data.name, form_data.skip, form_data.limit, db=db
    )
    return await add_active_state_to_chat_list(request, chats, db=db)


async def has_active_response(request: Request, chat) -> bool:
    # Runs outlive their replies while generating follow-ups, titles and tags.
    run_ids = set(await list_run_ids_by_item_id(request.app.state.redis, chat.id))
    if not run_ids:
        return False
    messages = (chat.chat.get('history') or {}).get('messages') or {}
    untracked_reply = False
    for message in messages.values():
        if message.get('role') != 'assistant':
            continue
        run_id = (message.get('meta') or {}).get('run_id')
        if not isinstance(run_id, str):
            untracked_reply |= message.get('done') is False
        elif message.get('done') is True:
            run_ids.discard(run_id)
        elif message.get('done') is False and run_id in run_ids:
            return True
    # A legacy reply without a run ID can only be live if a run is still unaccounted for.
    return untracked_reply and bool(run_ids)


# Compact Chat


@router.post('/{id}/compact')
async def compact_chat_by_id(
    request: Request,
    id: str,
    form_data: CompactChatForm | None = None,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    chat = await Chats.get_chat_by_id_and_user_id(id, user.id, db=db)
    if not chat:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.NOT_FOUND)

    if await has_active_response(request, chat):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail='Wait for the current response to finish before compacting.',
        )

    if not request.app.state.MODELS:
        await get_all_models(request, user=user)

    history = (chat.chat or {}).get('history') or {}
    messages_map = history.get('messages') or {}
    current_message_id = chat.current_message_id or history.get('currentId')
    message_list = get_message_list(messages_map, current_message_id)
    model_id = (form_data.model if form_data else None) or next(
        (message.get('model') for message in reversed(message_list) if message.get('model')),
        None,
    )

    if not model_id:
        chat_models = (chat.chat or {}).get('models') or []
        model_id = chat_models[0] if chat_models else None
    if not model_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='No model found for context compaction.')

    result = await compact_chat_branch(request, user, chat, model_id, request.app.state.MODELS)
    result['context_usage'] = await get_chat_context_usage(chat, model_id)
    if result.get('compacted'):
        await publish_event(
            request,
            EVENTS.CHAT_COMPACTED,
            actor=user,
            subject_id=id,
            data={'dropped_messages': result.get('dropped_messages')},
        )
    return result


# A view is private to its authenticated viewer, even for shared chats.
class ChatChildResponse(BaseModel):
    id: str
    title: str
    type: Literal['subagent', 'process', 'timer']
    status: Literal['waiting', 'running', 'scheduled', 'done']
    created_at: int
    due_at: int | None = None


@router.get('/{id}/children', response_model=list[ChatChildResponse])
async def get_chat_children(request: Request, id: str, user=Depends(get_verified_user)):
    """The user's subagents, background commands and scheduled timers of a chat."""
    children = await Chats.get_children_by_parent_id(id, user.id)
    in_progress_chats = await ChatMessages.get_in_progress_chats([child.id for child in children])
    results = []
    for child in children:
        meta = child.meta or {}
        if meta.get('type') == 'subagent':
            if in_progress_chats.get(child.id):
                status = 'waiting'
            # Its task goes on after its reply, to hand over the report.
            elif child.id in in_progress_chats and await has_active_runs(request.app.state.redis, child.id):
                status = 'running'
            else:
                status = 'done'
        elif meta.get('type') == 'timer' and meta.get('status') == 'pending':
            status = 'scheduled'
        else:
            continue
        results.append(
            ChatChildResponse(
                id=child.id,
                title=child.title,
                type=meta['type'],
                status=status,
                created_at=child.created_at,
                due_at=meta['timer_at'] // 1_000_000_000 if meta.get('timer_at') else None,
            )
        )
    if await Chats.is_chat_owner(id, user.id):
        from open_webui.utils.subagents import list_processes

        for process in await list_processes(request.app.state.redis, id):
            results.append(
                ChatChildResponse(
                    id=process['id'],
                    title=process['command'],
                    type='process',
                    status='running',
                    created_at=process['created_at'],
                )
            )
    return results


@router.get('/{id}/view')
async def get_chat_view(
    id: str,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    if not await Chats.has_chat_access(id, user, db=db):
        raise HTTPException(status_code=404, detail='Chat not found')
    return {'state': await ChatViewStates.get(user.id, id, db)}


async def bounded_chat_view(request: Request):
    body = await read_bounded_view(request)
    try:
        return ChatViewStateForm.model_validate_json(body)
    except ValueError:
        raise HTTPException(status_code=422, detail='Invalid chat view')


@router.post('/{id}/view')
async def update_chat_view(
    id: str,
    user=Depends(get_verified_user),
    form: ChatViewStateForm = Depends(bounded_chat_view),
    db: AsyncSession = Depends(get_async_session),
):
    if not await Chats.has_chat_access(id, user, db=db):
        raise HTTPException(status_code=404, detail='Chat not found')
    return await ChatViewStates.upsert(user.id, id, form.state.model_dump(exclude_unset=True), db)


# Get Chat By Id


@router.get('/{id}', response_model=ChatAccessResponse | None)
async def get_chat_by_id(
    id: str,
    request: Request,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    chat = await Chats.get_accessible_chat_by_id(
        id,
        user,
        db=db,
    )

    if chat:
        from open_webui.utils.agents.session import ensure_chat_selections

        chat = await ensure_chat_selections(chat)
        data = await shared_chat_response(chat, user, db=db)
        data['write_access'] = await Chats.has_chat_access(id, user, db=db, permission='write', chat=chat)
        data = apply_response_streams(
            data,
            await get_response_streams_by_chat_id(request.app.state.redis, id),
        )
        data['context_usage'] = await get_chat_context_usage(chat)
        data['run_ids'] = (
            await Chats.filter_run_ids_by_user_id(
                chat, user.id, await list_run_ids_by_item_id(request.app.state.redis, id)
            )
            if data['write_access']
            else []
        )
        body = ChatAccessResponse.model_validate(data).model_dump_json().encode()
        etag = f'W/"{hashlib.sha256(body).hexdigest()}"'
        headers = {'ETag': etag, 'Cache-Control': 'private, no-cache'}
        if request.headers.get('If-None-Match') == etag:
            return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
        return Response(content=body, media_type='application/json', headers=headers)

    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.NOT_FOUND)


# Update Chat By Id


@router.post('/{id}', response_model=ChatAccessResponse | None)
async def update_chat_by_id(
    request: Request,
    id: str,
    form_data: ChatForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    normalize_machine_id(form_data.chat)
    chat = await Chats.get_chat_metadata_by_id(id, db=db)
    if chat and chat.user_id != user.id:
        if form_data.variables is not None or form_data.folder_id is not None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
        if not (
            bool(form_data.chat)
            and set(form_data.chat) <= {'models', 'machine_id', 'working_directory'}
            and await Chats.has_chat_access(id, user, db=db, permission='write', chat=chat)
        ):
            folder = (
                await Folders.get_folder_by_id_and_user_id(chat.folder_id, user.id, db=db) if chat.folder_id else None
            )
            if not folder or set(form_data.chat) != {'title'}:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
            title = form_data.chat['title']
            if not isinstance(title, str) or not title.strip():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail=ERROR_MESSAGES.DEFAULT('Invalid title')
                )
            form_data.chat['title'] = title.strip()
    if chat:
        if machine_id_of(form_data.chat) != machine_id_of(chat.chat):
            await require_chat_folder_machine(chat.folder_id, machine_id_of(form_data.chat))
            machine_id = machine_id_of(form_data.chat)
            if chat.user_id != user.id and machine_id and machine_id.startswith('template:'):
                await template_connection(user, machine_id)
        directory = form_data.chat.get('working_directory')
        if directory and directory != (chat.chat or {}).get('working_directory'):
            folder_directory = await get_folder_directory(chat.folder_id)
            if folder_directory and directory != folder_directory:
                raise HTTPException(status.HTTP_409_CONFLICT, 'Chats in this folder start in its directory')
        set_message_authors(form_data.chat, user)
        await filter_chat_files(form_data.chat, user, chat)
        touch = 'history' in form_data.chat or 'messages' in form_data.chat
        chat = await Chats.update_chat_by_id(id, form_data.chat, db=db, touch=touch)
        if form_data.variables is not None:
            updated_chat = await Chats.update_chat_variables_by_id(
                id,
                form_data.variables,
                db=db,
                touch=False,
            )
            if updated_chat is not None:
                chat = chat.model_copy(update={'variables': updated_chat.variables}) if chat else updated_chat
        if chat is not None and 'history' not in chat.chat:
            # Clients replace their chat with this response, so it carries the messages too.
            chat = await Chats.get_chat_by_id(id) or chat

        await publish_event(
            request,
            EVENTS.CHAT_UPDATED,
            actor=user,
            subject_id=id,
            data={'title': chat.title},
        )
        data = await shared_chat_response(chat, user, db=db)
        data['write_access'] = await Chats.has_chat_access(id, user, db=db, permission='write', chat=chat)
        return data
    else:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )


# Update Chat Params


@router.patch('/{id}/params', response_model=dict)
async def update_chat_params(
    request: Request,
    id: str,
    form_data: dict,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    if not await Chats.is_chat_owner(id, user.id, db=db):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )

    chat = await Chats.update_chat_params_by_id(id, form_data)
    if chat is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ERROR_MESSAGES.NOT_FOUND)

    await publish_event(
        request,
        EVENTS.CHAT_UPDATED,
        actor=user,
        subject_id=id,
        data={'title': chat.title},
    )
    return chat.chat['params']


# Add Chat Messages By Id
class MessagesForm(BaseModel):
    messages: dict[str, dict]


@router.post('/{id}/messages', response_model=bool)
async def add_chat_messages_by_id(
    request: Request,
    id: str,
    form_data: MessagesForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    """Append new messages without reading or returning the whole chat; stored ids are left untouched."""
    if not await Chats.is_chat_owner(id, user.id, db=db):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
    stored = await ChatMessages.get_messages_map_by_message_ids(id, list(form_data.messages), db=db)
    messages = {mid: message for mid, message in form_data.messages.items() if mid not in stored}
    if not messages:
        return True

    chat_fields = {'history': {'messages': messages}}
    set_message_authors(chat_fields, user)
    await filter_chat_files(chat_fields, user)
    for message_id, message in chat_fields['history']['messages'].items():
        chat = await Chats.upsert_message_to_chat_by_id_and_message_id(id, message_id, message)
        if chat is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=ERROR_MESSAGES.DEFAULT())

    await publish_event(
        request,
        EVENTS.CHAT_UPDATED,
        actor=user,
        subject_id=id,
        data={'title': chat.title},
    )
    return True


# Update Chat Message By Id
class MessageForm(BaseModel):
    content: str | None = None
    voice: dict | None = None


@router.post('/{id}/messages/{message_id}', response_model=ChatResponse | None)
async def update_chat_message_by_id(
    request: Request,
    id: str,
    message_id: str,
    form_data: MessageForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    chat = await Chats.get_chat_metadata_by_id(id, db=db)

    if not chat:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )

    if chat.user_id != user.id and not (user.role == 'admin' and ENABLE_ADMIN_CHAT_ACCESS):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )

    message = await Chats.get_message_by_id_and_message_id(id, message_id)
    if message and (message.get('user_id') or chat.user_id) != chat.user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )

    updates = {}
    if form_data.content is not None:
        updates['content'] = form_data.content
    if form_data.voice is not None:
        if len(JSONCodec.dumps(form_data.voice)) > 100000:
            raise HTTPException(400, 'Voice metadata is too large')
        if not message:
            raise HTTPException(404, ERROR_MESSAGES.NOT_FOUND)
        updates['meta'] = {'voice': form_data.voice}
    if not updates:
        raise HTTPException(400, 'No message changes supplied')
    chat = await Chats.upsert_message_to_chat_by_id_and_message_id(id, message_id, updates)

    event_emitter = await get_event_emitter(
        {
            'user_id': chat.user_id,
            'chat_id': id,
            'message_id': message_id,
        },
        False,
    )

    if event_emitter:
        await event_emitter(
            {
                'type': 'chat:message' if form_data.content is not None else 'chat:message:voice',
                'data': {
                    'chat_id': id,
                    'message_id': message_id,
                    **({'content': form_data.content} if form_data.content is not None else {'voice': form_data.voice}),
                },
            }
        )

    await publish_event(
        request,
        EVENTS.MESSAGE_UPDATED,
        actor=user,
        subject_id=message_id,
        data={'chat_id': id, 'content_preview': (form_data.content or '')[:300]},
    )
    return await chat_response(await Chats.get_chat_by_id(id) or chat, db=db)


@router.delete('/{id}/messages/{message_id}', response_model=ChatResponse | None)
async def delete_chat_message_by_id(
    request: Request,
    id: str,
    message_id: str,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    if not (user.role == 'admin' and ENABLE_ADMIN_CHAT_ACCESS) and not await Chats.is_chat_owner(id, user.id, db=db):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )

    chat = await Chats.delete_message_from_chat_by_id_and_message_id(id, message_id)
    if not chat:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )

    await publish_event(
        request,
        EVENTS.MESSAGE_DELETED,
        actor=user,
        subject_id=message_id,
        data={'chat_id': id},
    )
    return await chat_response(chat, db=db)


# Send Chat Message Event By Id
class EventForm(BaseModel):
    type: str
    data: dict


@router.post('/{id}/messages/{message_id}/event', response_model=bool | None)
async def send_chat_message_event_by_id(
    request: Request,
    id: str,
    message_id: str,
    form_data: EventForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    chat = await Chats.get_chat_metadata_by_id(id, db=db)

    if not chat:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )

    if chat.user_id != user.id and not (user.role == 'admin' and ENABLE_ADMIN_CHAT_ACCESS):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )

    message = await Chats.get_message_by_id_and_message_id(id, message_id)
    if message and (message.get('user_id') or chat.user_id) != chat.user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )

    event_emitter = await get_event_emitter(
        {
            'user_id': chat.user_id,
            'chat_id': id,
            'message_id': message_id,
        }
    )

    try:
        if form_data.type == 'files':
            await filter_chat_files(form_data.data, user)
        if event_emitter:
            await event_emitter(form_data.model_dump())
        else:
            return False
        await publish_event(
            request,
            EVENTS.MESSAGE_EVENT_RECEIVED,
            actor=user,
            subject_id=message_id,
            data={'chat_id': id, 'event_type': form_data.type},
        )
        return True
    except Exception:
        return False


# Delete Chat By Id


@router.delete('/{id}', response_model=bool)
async def delete_chat_by_id(
    request: Request,
    id: str,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    # Authorize before any side effect: cancelling a chat's in-flight tasks must
    # not be reachable for a chat the caller may not delete.
    if user.role == 'admin':
        chat = await Chats.get_chat_metadata_by_id(id, db=db)
        if chat and chat.user_id != user.id and not ENABLE_ADMIN_CHAT_ACCESS:
            chat = None
    else:
        if not await has_permission(user.id, 'chat.delete', await Config.get('user.permissions')):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
            )
        chat = await Chats.get_chat_metadata_by_id(id, db=db)
        if chat and chat.user_id != user.id:
            chat = None

    if not chat:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )

    # Cancel any in-flight LLM tasks (streaming, title/tags generation) before
    # deleting the chat to prevent orphaned requests.
    await stop_item_runs(request.app.state.redis, id)

    # Delete first so stopped sub-agents have no chat to report back to.
    if user.role == 'admin':
        result = await Chats.delete_chat_by_id(id, db=db)
    else:
        result = await Chats.delete_chat_by_id_and_user_id(id, user.id, db=db)

    # Cascade to internal child chats spawned from this one.
    for child_id in await Chats.get_internal_chat_ids_by_parent_id(id, chat.user_id):
        await stop_item_runs(request.app.state.redis, child_id)
        await Chats.delete_chat_by_id_and_user_id(child_id, chat.user_id)

    if result:
        await publish_event(
            request,
            EVENTS.CHAT_DELETED,
            actor=user,
            subject_id=id,
            data={'owner_id': chat.user_id},
        )
    return result


# Get Pinned Status By Id


@router.get('/{id}/pinned', response_model=bool | None)
async def get_pinned_status_by_id(
    id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    chat = await Chats.get_chat_pinned_by_id_and_user_id(id, user.id, db=db)
    if chat:
        return chat.pinned
    else:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.DEFAULT())


# Pin Chat By Id


@router.post('/{id}/pin', response_model=ChatResponse | None)
async def pin_chat_by_id(
    request: Request, id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    if await Chats.is_chat_owner(id, user.id, db=db):
        chat = await Chats.toggle_chat_pinned_by_id(id, db=db)
        await publish_event(
            request,
            EVENTS.CHAT_PINNED if chat.pinned else EVENTS.CHAT_UNPINNED,
            actor=user,
            subject_id=id,
            subject_type='chat',
        )
        return await chat_response(chat, db=db)
    else:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.DEFAULT())


# Clone Chat


class CloneForm(BaseModel):
    title: str | None = None


class ForkForm(BaseModel):
    message_id: str | None = None


@router.post('/{id}/fork', response_model=ChatResponse | None)
async def fork_chat_by_id(
    request: Request,
    id: str,
    form_data: ForkForm | None = None,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    await require_chat_import_permission(request, user, db)

    chat = await Chats.get_accessible_chat_by_id(id, user, db=db)
    if not chat:
        chat = ChatResponse.model_validate(await get_shared_chat_by_id(id, user=user, db=db))

    is_snapshot = chat.id == chat.share_id
    is_owner = chat.user_id == user.id

    if not is_snapshot and await has_active_response(request, chat):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail='Wait for the current response to finish before forking.',
        )

    history = (chat.chat or {}).get('history') or {}
    messages_map = history.get('messages') or {}

    source_message_id = (
        (form_data.message_id if form_data else None) or chat.current_message_id or history.get('currentId')
    )
    if not source_message_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='chat has no messages to fork')

    try:
        fork_history, fork_messages = build_fork_history(messages_map, source_message_id)
    except ValueError as exc:
        detail = str(exc)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND if detail == 'message not found' else status.HTTP_400_BAD_REQUEST,
            detail=detail,
        ) from exc

    for message in fork_history['messages'].values():
        author = (history.get('messages', {}).get(message['id']) or {}).get('user')
        if isinstance(author, dict) and author.get('id') == message.get('user_id'):
            message['user'] = author
        if message.get('role') != 'assistant' or message.get('done') is not False:
            continue

        # An unfinished message is stale unless it is awaiting tool approval
        output = message.get('output')
        if isinstance(output, list) and any(
            isinstance(item, dict)
            and item.get('type') == 'function_call'
            and item.get('status') in {'pending', 'queued', 'requires_approval'}
            for item in output
        ):
            continue

        message['done'] = True

    updated_chat = {**(chat.chat or {})}
    updated_chat.pop('currentId', None)
    updated_chat.pop('share_mode', None)
    updated_chat.update(
        {
            'originalChatId': chat.id,
            'branchPointMessageId': source_message_id,
            'title': f'{chat.title} (fork)',
            'history': fork_history,
            'messages': fork_messages,
        }
    )
    if not is_owner:
        machine = await get_shared_machine(chat, user)
        updated_chat = {**close_pending_work(updated_chat, chat.user_id), **machine}
        source_message_id = updated_chat['history']['currentId']
        updated_chat['branchPointMessageId'] = source_message_id
        updated_chat = (await shared_chat_response(chat.model_copy(update={'chat': updated_chat}), user, db=db))['chat']
        messages = list((updated_chat.get('history', {}).get('messages') or {}).values())
        messages.extend(updated_chat.get('messages') or [])
        for message in messages:
            if (message.get('user_id') or chat.user_id) == chat.user_id:
                message['user_id'] = user.id
                if message.get('role') == 'user':
                    message['user'] = {'id': user.id, 'name': user.name}
        await filter_chat_files(updated_chat, user)
    # A chat read through its share link carries its tags in meta; they are copied as links below.
    meta = {
        **({key: value for key, value in (chat.meta or {}).items() if key != 'tags'} if is_owner else {}),
        'forked_from': chat.id,
        'forked_from_message_id': source_message_id,
    }

    # The source chat's folder may no longer be writable by the caller.
    folder_id = chat.folder_id
    if folder_id is not None and not await has_folder_write_access(user.id, folder_id, db=db):
        folder_id = None
    if not is_owner:
        machine = await get_copied_chat_machine(user, folder_id)
        if machine.get('working_directory') or machine.get('machine_id') != updated_chat['machine_id']:
            updated_chat.update(machine)

    fork = await Chats.insert_new_chat(
        str(uuid4()),
        user.id,
        ChatForm(chat=updated_chat, variables=chat.variables if is_owner else None, folder_id=folder_id),
        db=db,
        internal_meta=meta,
    )

    if fork and is_owner:
        tags = await Tags.get_tags_by_resources('chat', [chat.id], db=db)
        tag_ids = [tag['id'] for tag in tags.get(chat.id, [])]
        await Tags.add_tags_to_resources('chat', {fork.id: tag_ids}, user.id, db=db)

    if not fork:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=ERROR_MESSAGES.DEFAULT())

    if is_owner and chat.pinned:
        pinned_fork = await Chats.toggle_chat_pinned_by_id(fork.id, db=db)
        if pinned_fork:
            fork = fork.model_copy(update={'pinned': pinned_fork.pinned})

    await publish_event(
        request,
        EVENTS.CHAT_CLONED,
        actor=user,
        subject_id=fork.id,
        data={'original_chat_id': id, 'forked_from_message_id': source_message_id},
    )
    return await chat_response(fork, db=db)


@router.post('/{id}/clone', response_model=ChatResponse | None)
async def clone_chat_by_id(
    request: Request,
    form_data: CloneForm,
    id: str,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    await require_chat_import_permission(request, user, db)

    chat = await Chats.get_chat_by_id_and_user_id(id, user.id, db=db)
    if chat:
        updated_chat = {
            **chat.chat,
            'originalChatId': chat.id,
            'branchPointMessageId': chat.chat['history']['currentId'],
            'title': form_data.title if form_data.title else f'Clone of {chat.title}',
        }

        chats = await Chats.import_chats(
            user.id,
            [
                ChatImportForm(
                    **{
                        'chat': updated_chat,
                        'meta': (await chat_response(chat, db=db)).meta,
                        'variables': chat.variables or {},
                        'pinned': chat.pinned,
                        'folder_id': chat.folder_id,
                    }
                )
            ],
            db=db,
        )

        if chats:
            chat = chats[0]
            await publish_event(
                request,
                EVENTS.CHAT_CLONED,
                actor=user,
                subject_id=chat.id,
                data={'original_chat_id': id},
            )
            return await chat_response(chat, db=db)
        else:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=ERROR_MESSAGES.DEFAULT(),
            )
    else:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.DEFAULT())


# Clone Shared Chat By Id


@router.post('/{id}/clone/shared', response_model=ChatResponse | None)
async def clone_shared_chat_by_id(
    request: Request,
    id: str,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    await require_chat_import_permission(request, user, db)

    # Enforce access grants (owner and admins bypass)
    shared = await SharedChats.get_by_id(id, db=db)
    if shared and not (user.role == 'admin' and ENABLE_ADMIN_CHAT_ACCESS) and shared.user_id != user.id:
        has_grant = await is_open_shared_chat(shared, db=db) or await AccessGrants.has_access(
            user_id=user.id,
            resource_type='shared_chat',
            resource_id=shared.chat_id,
            permission='read',
            db=db,
        )
        if not has_grant:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
            )

    chat = await Chats.get_chat_by_share_id(id, db=db) if shared else None
    if shared and shared.chat.get('share_mode') == 'continue' and await can_read_shared_chat(user, shared, db=db):
        chat = await Chats.get_chat_by_id(shared.chat_id, db=db)

    # Fallback: admins can also access any chat directly by chat ID
    if not chat and user.role == 'admin' and ENABLE_ADMIN_CHAT_ACCESS:
        chat = await Chats.get_chat_by_id(id, db=db)

    if not chat:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )

    if chat.user_id != user.id:
        machine = await get_shared_machine(chat, user)
        chat = chat.model_copy(update={'chat': {**close_pending_work(chat.chat, chat.user_id), **machine}})
    updated_chat = {
        **(await shared_chat_response(chat, user, db=db))['chat'],
        'originalChatId': chat.id,
        'branchPointMessageId': chat.chat['history']['currentId'],
        'title': f'Clone of {chat.title}',
    }
    messages = list((updated_chat.get('history', {}).get('messages') or {}).values())
    messages.extend(updated_chat.get('messages') or [])
    for message in messages:
        if (message.get('user_id') or chat.user_id) == chat.user_id:
            message['user_id'] = user.id
            if message.get('role') == 'user':
                message['user'] = {'id': user.id, 'name': user.name}
    await filter_chat_files(updated_chat, user)

    chats = await Chats.import_chats(
        user.id,
        [
            ChatImportForm(
                **{
                    'chat': updated_chat,
                    'meta': (await chat_response(chat, db=db)).meta,
                    'variables': {},
                    'pinned': chat.pinned,
                    'folder_id': None,
                }
            )
        ],
        db=db,
    )

    if chats:
        chat = chats[0]
        return await chat_response(chat, db=db)
    else:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=ERROR_MESSAGES.DEFAULT(),
        )


# Archive Chat


@router.post('/{id}/archive', response_model=ChatResponse | None)
async def archive_chat_by_id(
    request: Request,
    id: str,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    if await Chats.is_chat_owner(id, user.id, db=db):
        chat = await Chats.toggle_chat_archive_by_id(id, db=db)

        response = await chat_response(chat, db=db)
        if chat.archived:
            # Cancel any in-flight LLM tasks before archiving
            await stop_item_runs(request.app.state.redis, id)
            for child_id in await Chats.get_internal_chat_ids_by_parent_id(id, user.id):
                await stop_item_runs(request.app.state.redis, child_id)
        else:
            # Unarchived — ensure tag rows exist
            await Tags.ensure_tags_exist(response.meta.get('tags', []), user.id, db=db)

        await publish_event(
            request,
            EVENTS.CHAT_ARCHIVED if chat.archived else EVENTS.CHAT_UNARCHIVED,
            actor=user,
            subject_id=id,
            subject_type='chat',
        )
        return await chat_response(chat, db=db)
    else:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.DEFAULT())


# Share chat


@router.post('/{id}/share', response_model=ChatResponse | None)
async def share_chat_by_id(
    request: Request,
    id: str,
    form_data: ShareChatForm | None = None,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    if user.role != 'admin' and not await has_permission(user.id, 'chat.share', await Config.get('user.permissions')):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)

    chat = await Chats.get_chat_metadata_by_id(id, db=db)
    if not chat or chat.user_id != user.id:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)

    # If a share already exists, re-snapshot it
    if chat.share_id:
        shared = await SharedChats.update(chat.share_id, form_data, db=db)
        if shared:
            chat = await Chats.get_chat_by_id(id, db=db)
            await publish_event(
                request,
                EVENTS.CHAT_SHARED,
                actor=user,
                subject_id=id,
                data={'share_id': chat.share_id, 'updated': True},
            )
            return await chat_response(chat, db=db)

    # Create a new share
    shared = await SharedChats.create(id, user.id, db=db, share_mode=form_data.share_mode if form_data else None)
    if not shared:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail=ERROR_MESSAGES.DEFAULT())

    chat = await Chats.update_chat_share_id_by_id(id, shared.id, db=db)
    if not chat:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail=ERROR_MESSAGES.DEFAULT())

    await publish_event(
        request,
        EVENTS.CHAT_SHARED,
        actor=user,
        subject_id=id,
        data={'share_id': shared.id},
    )
    return await chat_response(chat, db=db)


# Delete shared chat


@router.delete('/{id}/share', response_model=bool | None)
async def delete_shared_chat_by_id(
    request: Request, id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    chat = await Chats.get_chat_metadata_by_id(id, db=db)
    if not chat or chat.user_id != user.id:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)

    await SharedChats.delete_by_chat_id(id, db=db)

    if chat.share_id:
        await Chats.update_chat_share_id_by_id(id, None, db=db)

    await AccessGrants.set_access_grants('shared_chat', id, [], db=db)

    await publish_event(
        request,
        EVENTS.CHAT_UNSHARED,
        actor=user,
        subject_id=id,
        data={'share_id': chat.share_id},
    )
    return True


# Update Shared Chat Access By Id


class ChatAccessGrantsForm(BaseModel):
    access_grants: list[dict]
    share_mode: ChatShareMode = None


@router.post('/shared/{id}/access/update', response_model=ChatResponse | None)
async def update_shared_chat_access_by_id(
    request: Request,
    id: str,
    form_data: ChatAccessGrantsForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    if user.role == 'admin' and ENABLE_ADMIN_CHAT_ACCESS:
        chat = await Chats.get_chat_by_id(id, db=db)
    else:
        chat = await Chats.get_chat_by_id_and_user_id(id, user.id, db=db)
    if not chat:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )

    form_data.access_grants = await validate_access_grants(
        await Config.get('user.permissions'),
        user.id,
        user.role,
        form_data.access_grants,
        resource_type='shared_chat',
        db=db,
    )

    await AccessGrants.set_access_grants('shared_chat', id, form_data.access_grants, db=db)
    if 'share_mode' in form_data.model_fields_set and chat.share_id:
        await SharedChats.set_share_mode(chat.share_id, form_data.share_mode, db=db)
    from open_webui.socket.main import refresh_access

    await refresh_access(f'chat:{id}')

    return await chat_response(chat, db=db)


# Get Shared Chat Access By Id


@router.get('/shared/{id}/access', response_model=list)
async def get_shared_chat_access_by_id(
    id: str,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    chat = await Chats.get_chat_metadata_by_id(id, db=db)
    if not chat or (chat.user_id != user.id and not (user.role == 'admin' and ENABLE_ADMIN_CHAT_ACCESS)):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )

    grants = await AccessGrants.get_grants_by_resource('shared_chat', id, db=db)
    return [
        {
            'id': g.id,
            'principal_type': g.principal_type,
            'principal_id': g.principal_id,
            'permission': g.permission,
        }
        for g in grants
    ]


# Update Chat Folder Id By Id


class ChatFolderIdForm(BaseModel):
    folder_id: str | None = None


@router.post('/{id}/unread')
async def mark_chat_unread_by_id(
    id: str,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    chat = await Chats.mark_chat_unread_by_id(id, user.id, db=db)
    if not chat:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )

    folder_id = await Chats.get_chat_folder_id(id, user.id, db=db)
    return {
        'chat_id': id,
        'last_read_at': chat.last_read_at,
        'folder_id': folder_id,
        'folder_unread_counts': await get_folder_unread_counts(user.id, db=db),
    }


@router.post('/{id}/folder', response_model=ChatResponse | None)
async def update_chat_folder_id_by_id(
    request: Request,
    id: str,
    form_data: ChatFolderIdForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    chat = await Chats.get_chat_metadata_by_id(id, db=db)
    if chat and chat.user_id != user.id:
        if not await has_folder_move_access(user.id, chat.folder_id, form_data.folder_id, db=db):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.DEFAULT())
    if chat:
        # None is allowed: it moves the chat out of any folder.
        if form_data.folder_id is not None and not await has_folder_write_access(user.id, form_data.folder_id, db=db):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=ERROR_MESSAGES.NOT_FOUND,
            )

        chat = await Chats.update_chat_folder_id_by_id_and_user_id(id, user.id, form_data.folder_id, db=db)
        await publish_event(
            request,
            EVENTS.CHAT_FOLDER_UPDATED,
            actor=user,
            subject_id=id,
            data={'folder_id': form_data.folder_id},
        )
        if chat.user_id != user.id:
            return await shared_chat_response(chat, user, db=db)
        return await chat_response(chat, db=db)
    else:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.DEFAULT())


# Get Chat Tags By Id


@router.get('/{id}/tags', response_model=list[TagModel])
async def get_chat_tags_by_id(id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    if await Chats.has_chat_access(id, user, db=db):
        return await Tags.get_tags_by_resource('chat', id, db=db)
    else:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.NOT_FOUND)


# Add Chat Tag By Id


async def get_chat_with_tag_access(id: str, user, db: AsyncSession):
    """The chat whose tags this user may change: their own, or any chat in a folder they can edit.

    Tags are the chat owner's records, so a folder editor's change is made in the owner's tags.
    """
    chat = await Chats.get_chat_metadata_by_id(id, db=db)
    if not chat:
        return None
    if chat.user_id == user.id:
        return chat
    if chat.folder_id and (user.role == 'admin' or await has_folder_write_access(user.id, chat.folder_id, db=db)):
        return chat
    return None


@router.post('/{id}/tags', response_model=list[TagModel])
async def add_tag_by_id_and_tag_name(
    request: Request,
    id: str,
    form_data: TagForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    chat = await get_chat_with_tag_access(id, user, db)
    if chat:
        tags = await Tags.get_tags_by_resources('chat', [id], db=db)
        tag_id = get_tag_id(form_data.name)

        if tag_id == 'none':
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=ERROR_MESSAGES.DEFAULT("Tag name cannot be 'None'"),
            )

        if tag_id not in [tag['id'] for tag in tags.get(id, [])]:
            await Tags.add_tag_to_resource('chat', id, form_data.name, chat.user_id, db=db)
            await publish_event(
                request,
                EVENTS.CHAT_TAG_ADDED,
                actor=user,
                subject_id=id,
                data={'tag': form_data.name},
            )

        return await Tags.get_tags_by_resource('chat', id, db=db)
    else:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.DEFAULT())


# Delete Chat Tag By Id


@router.delete('/{id}/tags', response_model=list[TagModel])
async def delete_tag_by_id_and_tag_name(
    request: Request,
    id: str,
    form_data: TagForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    chat = await get_chat_with_tag_access(id, user, db)
    if chat:
        await Tags.remove_tag_from_resource('chat', id, form_data.name, chat.user_id, db=db)
        await publish_event(
            request,
            EVENTS.CHAT_TAG_REMOVED,
            actor=user,
            subject_id=id,
            data={'tag': form_data.name},
        )

        return await Tags.get_tags_by_resource('chat', id, db=db)
    else:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.NOT_FOUND)


class TagColorForm(BaseModel):
    name: str
    # A palette name chosen by the frontend, e.g. 'blue'; the server only stores it.
    color: str = Field(min_length=1, max_length=32, pattern=r'^[a-z][a-z0-9-]*$')


@router.patch('/{id}/tags', response_model=list[TagModel])
async def update_chat_tag_color(
    request: Request,
    id: str,
    form_data: TagColorForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    chat = await get_chat_with_tag_access(id, user, db)
    tags = await Tags.get_tags_by_resources('chat', [id], db=db)
    if not chat or get_tag_id(form_data.name) not in [tag['id'] for tag in tags.get(id, [])]:
        raise HTTPException(status_code=403, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
    if not await Tags.update_tag_color_by_name_and_user_id(form_data.name, chat.user_id, form_data.color, db=db):
        raise HTTPException(status_code=403, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
    await publish_event(request, EVENTS.CHAT_UPDATED, actor=user, subject_id=id, data={'tag': form_data.name})
    return await Tags.get_tags_by_resource('chat', id, db=db)
