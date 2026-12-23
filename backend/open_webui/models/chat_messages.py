import json
import os
import time
import uuid
from collections import Counter
from collections.abc import Mapping
from contextlib import nullcontext
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from open_webui.internal.db import Base, get_async_db_context
from open_webui.utils.response import normalize_usage
from open_webui.utils.session_records import has_pending_tool_approval, normalize_tool_output, recorded_timestamp
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    Float,
    ForeignKey,
    Index,
    Row,
    Text,
    case,
    cast,
    delete,
    distinct,
    func,
    literal,
    or_,
    select,
    true,
)
from sqlalchemy.ext.asyncio import AsyncSession

# Helpers


def _normalize_timestamp(timestamp: Optional[int]) -> float:
    """Normalize and validate timestamp. Returns current time if invalid."""
    now = time.time()
    if timestamp is None:
        return now

    # Treat values above the seconds-range cutoff as milliseconds.
    if timestamp > 10_000_000_000:
        timestamp = timestamp / 1000

    # Accept timestamps from 2020-01-01 through one day ahead of now, inclusive.
    min_valid = 1577836800  # 2020-01-01 00:00:00 UTC
    max_valid = now + 86400  # 1 day in the future (clock skew tolerance)

    if timestamp < min_valid or timestamp > max_valid:
        return now

    return timestamp


def _timezone(tz: str | None) -> ZoneInfo:
    if tz and tz not in {'localtime', 'posixrules'} and not tz.startswith(('right/', 'posix/')):
        try:
            return ZoneInfo(tz)
        except (ValueError, ZoneInfoNotFoundError):
            pass
    return ZoneInfo('UTC')


def get_usage(data: dict) -> Optional[dict]:
    """Extract and normalize usage from message data."""
    info = data.get('info')
    usage = data.get('usage') or (info.get('usage') if isinstance(info, dict) else None)
    return normalize_usage(usage) if isinstance(usage, dict) and usage else None


def _token_count(dialect: str, *path: str):
    """A saved token count of one to ten digits, NULL for anything else."""
    if dialect == 'sqlite':
        json_path = f'$.{".".join(path)}'
        value = cast(func.json_extract(ChatMessage.usage, json_path), Text)
        is_count = func.length(value).between(1, 10) & value.op('NOT GLOB')('*[^0-9]*')
        count = case((func.json_type(ChatMessage.usage, json_path).in_(['integer', 'text']) & is_count, value))
    elif dialect == 'postgresql':
        count = func.substring(func.json_extract_path_text(ChatMessage.usage, *path), '^[0-9]{1,10}$')
    else:
        raise NotImplementedError(f'Unsupported dialect: {dialect}')
    return cast(count, BigInteger)


def _token_columns(dialect: str):
    """Return (input_tokens, output_tokens) SQL column expressions.

    Falls back to OpenAI-style keys (prompt_tokens / completion_tokens)
    when the normalized keys are absent.
    """
    return (
        func.coalesce(_token_count(dialect, 'input_tokens'), _token_count(dialect, 'prompt_tokens')),
        func.coalesce(_token_count(dialect, 'output_tokens'), _token_count(dialect, 'completion_tokens')),
    )


def _daily_usage_bucket(dialect: str, bucket_offset: int):
    """Match Python's server-local day and legacy timestamp normalization in SQL."""
    if dialect not in {'sqlite', 'postgresql'}:
        return None
    if dialect == 'postgresql':
        # The database server/session can use a different timezone from the application.
        zone = os.environ.get('TZ')
        if zone is None:
            localtime = str(Path('/etc/localtime').resolve())
            if '/zoneinfo/' in localtime:
                zone = localtime.split('/zoneinfo/', 1)[1]
            elif time.timezone == 0 and not time.daylight:
                zone = 'UTC'
        try:
            ZoneInfo(zone or '')
        except (ValueError, ZoneInfoNotFoundError):
            # Retain Python bucketing when the OS timezone has no portable IANA name.
            return None

    now = time.time()
    seconds = case(
        (ChatMessage.created_at > 10_000_000_000, cast(ChatMessage.created_at, Float) / 1000),
        else_=ChatMessage.created_at,
    )
    timestamp = case((seconds.between(1577836800, now + 86400), seconds), else_=now) + bucket_offset
    if dialect == 'sqlite':
        return func.strftime('%Y-%m-%d', timestamp, 'unixepoch', 'localtime')
    return func.to_char(func.timezone(zone, func.to_timestamp(timestamp)), 'YYYY-MM-DD')


def _user_daily_bucket(dialect: str, tz: ZoneInfo) -> Any:
    now = time.time()
    seconds = case(
        (ChatMessage.created_at > 10_000_000_000, cast(ChatMessage.created_at, Float) / 1000),
        else_=ChatMessage.created_at,
    )
    timestamp = case((seconds.between(1577836800, now + 86400), seconds), else_=now)
    if dialect == 'postgresql':
        return func.to_char(func.timezone(tz.key, func.to_timestamp(timestamp)), 'YYYY-MM-DD')

    def offset_at(epoch: int) -> int:
        return int(datetime.fromtimestamp(epoch, tz=tz).utcoffset().total_seconds())

    previous_time = 1577836800
    window_end = int(now) + 86400
    previous_offset = offset_at(previous_time)
    transitions: list[tuple[int, int]] = []
    step_time = previous_time
    while step_time < window_end:
        step_time = min(step_time + 7 * 86400, window_end)
        offset = offset_at(step_time)
        if offset != previous_offset:
            low, high = previous_time, step_time
            while low + 1 < high:
                midpoint = (low + high) // 2
                if offset_at(midpoint) == previous_offset:
                    low = midpoint
                else:
                    high = midpoint
            transitions.append((high, previous_offset))
            previous_offset = offset
        previous_time = step_time

    offset_expr = (
        case(*[(timestamp < boundary, span_offset) for boundary, span_offset in transitions], else_=previous_offset)
        if transitions
        else previous_offset
    )
    shifted = timestamp + offset_expr if transitions or previous_offset else timestamp
    return func.strftime('%Y-%m-%d', shifted, 'unixepoch')


def _extract_tool_names(value: Any) -> list[str]:
    names: list[str] = []

    def add(name: Any):
        if isinstance(name, str):
            cleaned = name.strip()
            if cleaned and len(cleaned) <= 128:
                names.append(cleaned)

    def walk(item: Any):
        if isinstance(item, list):
            for child in item:
                walk(child)
            return

        if not isinstance(item, dict):
            return

        item_type = str(item.get('type') or '')
        looks_like_tool = 'tool' in item_type or item_type in {'function_call', 'function_call_output'}
        if looks_like_tool:
            add(item.get('name') or item.get('tool_name'))
            function = item.get('function')
            if isinstance(function, dict):
                add(function.get('name'))

        for key in ('tool_calls', 'tools', 'output', 'meta'):
            if key in item:
                walk(item.get(key))

    walk(value)
    return names


def _user_tool_statements(dialect: str, base_filters: tuple) -> tuple[Any, Any]:
    if dialect not in {'sqlite', 'postgresql'}:
        raise NotImplementedError(f'Unsupported dialect: {dialect}')
    is_sqlite = dialect == 'sqlite'
    string_type = 'text' if is_sqlite else 'string'
    contains = func.instr if is_sqlite else func.strpos
    root_type = func.json_type if is_sqlite else func.json_typeof

    def has_tool_and_name(column: Any) -> Any:
        text = cast(column, Text)
        return (contains(text, 'name"') > 0) & ((contains(text, 'tool') > 0) | (contains(text, 'function_call') > 0))

    eligible_array = has_tool_and_name(ChatMessage.output) & (root_type(ChatMessage.output) == 'array')
    empty_array: Any = literal('[]') if is_sqlite else cast(literal('[]'), JSON)
    output_array = case((eligible_array, ChatMessage.output), else_=empty_array)
    if is_sqlite:
        items = func.json_each(output_array).table_valued('key', 'value', 'type', joins_implicitly=True)
        raw_item, is_object, is_array = items.c.value, items.c.type == 'object', items.c.type == 'array'
        item: Any = case((is_object, raw_item), else_=literal('{}'))
    else:
        items = func.json_array_elements(output_array).table_valued('value').render_derived()
        raw_item = items.c.value
        is_object = root_type(raw_item) == 'object'
        is_array = root_type(raw_item) == 'array'
        item = raw_item

    def json_sub(*path: str) -> Any:
        return func.json_extract(item, f'$.{".".join(path)}') if is_sqlite else func.json_extract_path(item, *path)

    def field_type(*path: str) -> Any:
        return func.json_type(item, f'$.{".".join(path)}') if is_sqlite else root_type(json_sub(*path))

    def json_text(*path: str) -> Any:
        return cast(json_sub(*path), Text) if is_sqlite else func.json_extract_path_text(item, *path)

    def json_str(*path: str) -> Any:
        return case((field_type(*path) == string_type, json_text(*path)))

    def nested_json(key: str) -> Any:
        sub = json_sub(key)
        return case((field_type(key).in_(['array', 'object']) & has_tool_and_name(sub), cast(sub, Text)))

    cols = (
        json_text('type'),
        func.coalesce(func.nullif(json_str('name'), ''), json_str('tool_name')),
        json_str('function', 'name'),
        case((is_array, cast(raw_item, Text))),
        *[nested_json(key) for key in ('tool_calls', 'tools', 'output', 'meta')],
    )
    output_stmt = (
        select(*cols, func.count())
        .select_from(ChatMessage)
        .join(items, true())
        .where(*base_filters, eligible_array, has_tool_and_name(raw_item), is_object | is_array)
        .group_by(*cols)
    )
    dict_output = has_tool_and_name(ChatMessage.output) & (root_type(ChatMessage.output) == 'object')
    meta_tools = has_tool_and_name(ChatMessage.meta)
    extra_stmt = select(
        case((dict_output, ChatMessage.output)),
        case((meta_tools, ChatMessage.meta)),
    ).where(*base_filters, dict_output | meta_tools)
    return output_stmt, extra_stmt


# ChatMessage DB Schema


class ChatMessage(Base):
    __tablename__ = 'chat_message'

    # Identity
    id = Column(Text, primary_key=True)
    chat_id = Column(Text, ForeignKey('chat.id', ondelete='CASCADE'), nullable=False, index=True)
    user_id = Column(Text, index=True)

    # Structure
    role = Column(Text, nullable=False)  # user, assistant, system
    parent_id = Column(Text, nullable=True)

    # Content
    content = Column(JSON, nullable=True)  # Can be str or list of blocks
    output = Column(JSON, nullable=True)

    # Model (for assistant messages)
    model_id = Column(Text, nullable=True, index=True)

    # Attachments
    files = Column(JSON, nullable=True)
    sources = Column(JSON, nullable=True)
    embeds = Column(JSON, nullable=True)
    meta = Column(JSON, nullable=True)

    # Status
    done = Column(Boolean, nullable=True)
    status_history = Column(JSON, nullable=True)
    error = Column(JSON, nullable=True)

    # Usage (tokens, timing, etc.)
    usage = Column(JSON, nullable=True)

    # Context compaction checkpoint
    context_summary = Column(Text, nullable=True)

    data = Column(JSON, nullable=True)

    # Timestamps
    created_at = Column(BigInteger, index=True)
    updated_at = Column(BigInteger)

    __table_args__ = (
        Index('chat_message_chat_parent_idx', 'chat_id', 'parent_id'),
        Index('chat_message_model_created_idx', 'model_id', 'created_at'),
        Index('chat_message_user_created_idx', 'user_id', 'created_at'),
        Index('chat_message_chat_role_done_idx', 'chat_id', 'role', 'done'),  # unfinished-assistant probe
    )


# Pydantic Models


class ChatMessageModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    chat_id: str
    user_id: str
    role: str
    parent_id: Optional[str] = None
    content: Optional[Any] = None  # str or list of blocks
    output: Optional[list] = None
    model_id: Optional[str] = None
    files: Optional[list] = None
    sources: Optional[list] = None
    embeds: Optional[list] = None
    meta: Optional[dict] = None
    done: bool = True
    status_history: Optional[list] = None
    error: Optional[dict | str] = None
    usage: Optional[dict] = None
    context_summary: Optional[str] = None
    created_at: int
    updated_at: int

    @field_validator('done', mode='before')
    @classmethod
    def normalize_done(cls, value: Optional[bool]) -> bool:
        return value is not False


# Table Operations


class ChatMessageTable:
    @staticmethod
    def _apply_message_data(message: ChatMessage, data: dict, now: int) -> None:
        """Overwrite only the columns the payload carries, keeping the message's author and creation time."""
        replacement = ChatMessageTable._build_message(message.id, message.chat_id, message.user_id, data, now)
        kept = {'id', 'chat_id', 'user_id', 'created_at', 'updated_at'}
        changed = False
        for column in ChatMessage.__table__.columns:
            json_key = ChatMessageTable.DB_TO_JSON_KEY_MAP.get(column.key, column.key)
            # Usage may come under the legacy `info` key.
            is_sent = (
                column.key in data or json_key in data or (column.key == 'usage' and replacement.usage is not None)
            )
            if column.key not in kept and (is_sent or column.key == 'data'):
                value = getattr(replacement, column.key)
                if column.key == 'data':
                    changed |= {k: v for k, v in (message.data or {}).items() if k != 'childrenIds'} != {
                        k: v for k, v in (value or {}).items() if k != 'childrenIds'
                    }
                else:
                    changed |= getattr(message, column.key) != value
                setattr(message, column.key, value)
        if changed:
            message.updated_at = now

    @staticmethod
    def _build_message(composite_id: str, chat_id: str, user_id: str, data: dict, now: int) -> ChatMessage:
        def as_text(*keys: str) -> Optional[str]:
            value = next((data[key] for key in keys if data.get(key)), None)
            return value if isinstance(value, str) else None

        columns = dict(
            id=composite_id,
            chat_id=chat_id,
            user_id=user_id,
            role=as_text('role') or '',
            parent_id=as_text('parent_id', 'parentId'),
            content=data.get('content'),
            output=normalize_tool_output(data.get('output')),
            model_id=as_text('model_id', 'model'),
            files=data.get('files'),
            sources=data.get('sources'),
            embeds=data.get('embeds'),
            meta=data.get('meta'),
            done=data['done'] if isinstance(data.get('done'), bool) else None,
            status_history=data.get('status_history') or data.get('statusHistory'),
            error=data.get('error'),
            usage=get_usage(data),
            context_summary=as_text('context_summary', 'contextSummary'),
            created_at=(recorded_timestamp(data.get('timestamp')) or 0) if 'timestamp' in data else now,
            updated_at=now,
        )
        message = ChatMessage(**columns)
        from_columns = ChatMessageTable._message_to_dict(columns)
        message.data = {
            key: value
            for key, value in data.items()
            if key not in ('id', 'user_id', 'output') and (key not in from_columns or from_columns[key] != value)
        }
        return message

    @classmethod
    def _message_to_dict(cls, message: Mapping[str, Any]) -> dict:
        """Convert a row's columns to the chat.history.messages shape, keeping only the fields it has set."""
        message_dict = {
            'id': message['id'].removeprefix(f'{message["chat_id"]}-'),
            **{
                cls.DB_TO_JSON_KEY_MAP.get(column.key, column.key): message[column.key]
                for column in ChatMessage.__table__.columns
                if column.key not in cls.EXCLUDED_COLUMNS and message[column.key] is not None
            },
        }
        if message_dict.get('role') == '':
            del message_dict['role']
        message_dict.setdefault('content', '')
        return message_dict

    async def upsert_message(
        self,
        message_id: str,
        chat_id: str,
        user_id: str,
        data: dict,
        db: Optional[AsyncSession] = None,
    ) -> None:
        """Insert a chat message or update the stored one."""
        async with nullcontext(db) if db is not None else get_async_db_context() as session:
            now = int(time.time())
            # Use composite ID: {chat_id}-{message_id}
            composite_id = f'{chat_id}-{message_id}'

            message = await session.get(ChatMessage, composite_id)
            if message:
                self._apply_message_data(message, data, now)
            else:
                message = self._build_message(composite_id, chat_id, user_id, data, now)
                if message.parent_id is None:
                    # Versions of the first message have no parent to order them, so their timestamps must differ.
                    latest = await session.scalar(
                        select(func.max(ChatMessage.created_at)).where(
                            ChatMessage.chat_id == chat_id, ChatMessage.parent_id.is_(None)
                        )
                    )
                    if latest is not None and message.created_at <= latest:
                        message.created_at = latest + 1
                session.add(message)

            if db is None:
                await session.commit()
            else:
                await session.flush()

    def insert_messages(self, chat_id: str, messages: dict[str, dict], db: AsyncSession) -> None:
        """Add a new chat's messages in the caller's transaction."""
        now = int(time.time())
        rows = [
            self._build_message(f'{chat_id}-{message_id}', chat_id, message['user_id'], message, now)
            for message_id, message in messages.items()
        ]
        # Versions of the first message keep their listed order, so their timestamps must differ.
        latest = None
        for row in rows:
            if row.parent_id is None:
                if latest is not None and row.created_at <= latest:
                    row.created_at = latest + 1
                latest = row.created_at
        db.add_all(rows)

    async def get_message_by_id(self, id: str, db: Optional[AsyncSession] = None) -> Optional[ChatMessageModel]:
        async with get_async_db_context(db) as db:
            message = await db.get(ChatMessage, id)
            return ChatMessageModel.model_validate(message) if message else None

    async def get_in_progress_chats(self, chat_ids: list[str], db: AsyncSession | None = None) -> dict[str, bool]:
        """Chats with a reply in progress, and whether it waits for an approval or answer."""
        if not chat_ids:
            return {}
        async with get_async_db_context(db) as db:
            result = await db.execute(
                select(ChatMessage.chat_id, ChatMessage.output)
                .where(ChatMessage.chat_id.in_(chat_ids))
                .where(ChatMessage.role == 'assistant')
                .where(ChatMessage.done.is_(False))
            )
            in_progress_chats: dict[str, bool] = {}
            for chat_id, output in result.all():
                in_progress_chats[chat_id] = in_progress_chats.get(chat_id) or has_pending_tool_approval(output)
            return in_progress_chats

    async def get_chat_ids_with_pending_approval(self, chat_ids: list[str], db: AsyncSession | None = None) -> set[str]:
        return {chat_id for chat_id, waiting in (await self.get_in_progress_chats(chat_ids, db=db)).items() if waiting}

    async def get_pending_message_metas(
        self, chat_id: str, message_id: str, db: Optional[AsyncSession] = None
    ) -> list[dict]:
        """The messages waiting to be answered after this reply."""
        async with get_async_db_context(db) as db:
            result = await db.execute(
                select(ChatMessage.meta)
                .where(ChatMessage.chat_id == chat_id)
                .where(ChatMessage.parent_id == message_id)
                .where(ChatMessage.role == 'user')
            )
            return [meta for meta in result.scalars() if (meta or {}).get('status') == 'pending']

    async def has_queued_message(self, chat_id: str, message_id: str, db: Optional[AsyncSession] = None) -> bool:
        """Whether the user or another chat sent a message while this reply was still running."""
        return any(
            meta.get('internal') is not True or meta.get('type') == 'message'
            for meta in await self.get_pending_message_metas(chat_id, message_id, db)
        )

    async def get_messages_by_chat_id(self, chat_id: str, db: Optional[AsyncSession] = None) -> list[ChatMessageModel]:
        async with get_async_db_context(db) as db:
            result = await db.execute(
                select(ChatMessage).filter_by(chat_id=chat_id).order_by(ChatMessage.created_at.asc())
            )
            messages = result.scalars().all()
            return [ChatMessageModel.model_validate(message) for message in messages]

    # DB column names that differ from the JSON message keys.
    DB_TO_JSON_KEY_MAP = {
        'parent_id': 'parentId',
        'model_id': 'model',
        'status_history': 'statusHistory',
        'context_summary': 'contextSummary',
        'created_at': 'timestamp',
    }
    # DB-internal columns excluded from the reconstructed message dict.
    EXCLUDED_COLUMNS = frozenset({'id', 'chat_id', 'updated_at', 'data'})

    @staticmethod
    def _child_ids(message: dict) -> list[str]:
        """The message's saved childrenIds, strings only."""
        child_ids = message.get('childrenIds')
        return [child_id for child_id in child_ids if isinstance(child_id, str)] if isinstance(child_ids, list) else []

    def to_message(self, row: Row) -> dict:
        """The message dict a row was saved from, in the shape of chat.history.messages."""
        # Read by key: attribute reads on a Row are several times slower, which long chats feel.
        return {**self._message_to_dict(row._mapping), **(row.data or {})}

    async def get_messages_map_by_chat_id(self, chat_id: str, db: Optional[AsyncSession] = None) -> Optional[dict]:
        """Build a {message_id: message_dict} map from chat_message rows.

        Returns the same shape as chat.history.messages so callers
        (get_message_list, middleware) work unchanged.  Returns None if
        no rows exist for the chat.
        """
        return (await self.get_messages_maps_by_chat_ids([chat_id], db=db)).get(chat_id)

    async def get_messages_maps_by_chat_ids(
        self, chat_ids: list[str], db: Optional[AsyncSession] = None
    ) -> dict[str, dict]:
        """get_messages_map_by_chat_id for many chats in one query; chats without rows are left out."""
        rows = []
        async with nullcontext(db) if db is not None else get_async_db_context() as db:
            # Databases limit how many values one query may bind.
            for start in range(0, len(chat_ids), 500):
                # Plain rows, not session objects: callers change the returned messages and save them back.
                result = await db.execute(
                    select(ChatMessage.__table__).where(ChatMessage.chat_id.in_(chat_ids[start : start + 500]))
                )
                rows.extend(result.all())
        rows_by_chat_id: dict[str, list[Row]] = {}
        for row in sorted(rows, key=lambda row: (row.created_at or 0, row.id)):
            rows_by_chat_id.setdefault(row.chat_id, []).append(row)
        return {chat_id: self._messages_map(chat_id, rows) for chat_id, rows in rows_by_chat_id.items()}

    def _messages_map(self, chat_id: str, rows: list[Row]) -> dict:
        """The {message_id: message} map of one chat's rows."""
        messages_map = {message['id']: message for message in map(self.to_message, rows)}

        # A partial save can move a child away without saving its old parent.
        parent_ids = {msg_id: msg.get('parentId') for msg_id, msg in messages_map.items()}
        for msg_id, msg in messages_map.items():
            msg['childrenIds'] = [
                child_id for child_id in self._child_ids(msg) if parent_ids.get(child_id, msg_id) == msg_id
            ]

        # Reconstruct childrenIds from parentId links so that the map
        # is fully navigable (callers like the frontend rely on this).
        for msg_id, msg in messages_map.items():
            parent_id = msg.get('parentId')
            if parent_id and parent_id in messages_map:
                children = messages_map[parent_id]['childrenIds']
                if msg_id not in children:
                    children.append(msg_id)

        # Siblings saved within the same second keep the order their parent lists them in.
        created_at = {row.id.removeprefix(f'{chat_id}-'): row.created_at or 0 for row in rows}
        position = {
            child_id: index for msg in messages_map.values() for index, child_id in enumerate(msg['childrenIds'])
        }
        return {
            msg_id: messages_map[msg_id]
            for msg_id in sorted(messages_map, key=lambda msg_id: (created_at[msg_id], position.get(msg_id, 0)))
        }

    async def get_messages_map_by_message_ids(
        self, chat_id: str, message_ids: list[str], db: Optional[AsyncSession] = None
    ) -> dict:
        """The given messages of a chat, with all their children's ids, in the shape of chat.history.messages."""
        async with nullcontext(db) if db is not None else get_async_db_context() as session:
            result = await session.execute(
                select(ChatMessage.__table__).where(
                    ChatMessage.id.in_([f'{chat_id}-{message_id}' for message_id in message_ids])
                )
            )
            messages_map = {message['id']: message for message in map(self.to_message, result.all())}
            listed_ids = {child_id for message in messages_map.values() for child_id in self._child_ids(message)}
            children = await session.execute(
                select(ChatMessage.id, ChatMessage.parent_id)
                .where(
                    ChatMessage.chat_id == chat_id,
                    or_(
                        ChatMessage.parent_id.in_(message_ids),
                        ChatMessage.id.in_([f'{chat_id}-{child_id}' for child_id in listed_ids]),
                    ),
                )
                .order_by(ChatMessage.created_at, ChatMessage.id)
            )
            parent_ids = {row_id.removeprefix(f'{chat_id}-'): parent_id for row_id, parent_id in children.all()}

        for message_id, message in messages_map.items():
            message['childrenIds'] = [
                child_id for child_id in self._child_ids(message) if parent_ids.get(child_id, message_id) == message_id
            ]
        for child_id, parent_id in parent_ids.items():
            parent = messages_map.get(parent_id)
            if parent is not None and child_id not in parent['childrenIds']:
                parent['childrenIds'].append(child_id)
        return messages_map

    async def get_message_metadata_map_by_chat_id(
        self, chat_id: str, db: Optional[AsyncSession] = None
    ) -> Optional[dict]:
        """Build a {message_id: {parentId, meta}} map, without loading message content."""
        async with get_async_db_context(db) as db:
            result = await db.execute(
                select(ChatMessage.id, ChatMessage.parent_id, ChatMessage.meta).filter_by(chat_id=chat_id)
            )
            rows = result.all()

        if not rows:
            return None

        prefix = f'{chat_id}-'
        return {row.id.removeprefix(prefix): {'parentId': row.parent_id, 'meta': row.meta} for row in rows}

    async def get_messages_by_user_id(
        self,
        user_id: str,
        skip: int = 0,
        limit: int = 50,
        db: Optional[AsyncSession] = None,
    ) -> list[ChatMessageModel]:
        async with get_async_db_context(db) as db:
            result = await db.execute(
                select(ChatMessage)
                .filter_by(user_id=user_id)
                .order_by(ChatMessage.created_at.desc(), ChatMessage.id)
                .offset(skip)
                .limit(limit)
            )
            messages = result.scalars().all()
            return [ChatMessageModel.model_validate(message) for message in messages]

    async def get_messages_by_model_id(
        self,
        model_id: str,
        start_date: Optional[int] = None,
        end_date: Optional[int] = None,
        skip: int = 0,
        limit: int = 100,
        db: Optional[AsyncSession] = None,
    ) -> list[ChatMessageModel]:
        async with get_async_db_context(db) as db:
            stmt = select(ChatMessage).filter_by(model_id=model_id)
            if start_date:
                stmt = stmt.filter(ChatMessage.created_at >= start_date)
            if end_date:
                stmt = stmt.filter(ChatMessage.created_at <= end_date)
            stmt = stmt.order_by(ChatMessage.created_at.desc(), ChatMessage.id).offset(skip).limit(limit)
            result = await db.execute(stmt)
            messages = result.scalars().all()
            return [ChatMessageModel.model_validate(message) for message in messages]

    async def get_chat_ids_by_model_id(
        self,
        model_id: str,
        start_date: Optional[int] = None,
        end_date: Optional[int] = None,
        skip: int = 0,
        limit: int = 50,
        db: Optional[AsyncSession] = None,
    ) -> list[str]:
        """Get distinct chat_ids that used a specific model."""

        async with get_async_db_context(db) as db:
            stmt = select(
                ChatMessage.chat_id,
                func.max(ChatMessage.created_at).label('last_message_at'),
            ).filter(ChatMessage.model_id == model_id)
            if start_date:
                stmt = stmt.filter(ChatMessage.created_at >= start_date)
            if end_date:
                stmt = stmt.filter(ChatMessage.created_at <= end_date)

            # Group by chat_id and order by most recent message in each chat
            # Secondary sort on chat_id ensures deterministic pagination
            stmt = (
                stmt.group_by(ChatMessage.chat_id)
                .order_by(func.max(ChatMessage.created_at).desc(), ChatMessage.chat_id)
                .offset(skip)
                .limit(limit)
            )
            result = await db.execute(stmt)
            chat_ids = result.all()
            return [chat_id for chat_id, _ in chat_ids]

    async def delete_messages_by_chat_id(self, chat_id: str, db: Optional[AsyncSession] = None) -> bool:
        async with get_async_db_context(db) as db:
            await db.execute(delete(ChatMessage).filter_by(chat_id=chat_id))
            await db.commit()
            return True

    async def delete_message_ids_by_chat_id(
        self,
        chat_id: str,
        message_ids: set[str],
        db: Optional[AsyncSession] = None,
    ) -> bool:
        """Delete specific ``chat_message`` rows by their original message IDs."""
        if not message_ids:
            return True
        async with nullcontext(db) if db is not None else get_async_db_context() as session:
            await session.execute(
                delete(ChatMessage)
                .where(ChatMessage.chat_id == chat_id)
                .where(ChatMessage.id.in_({f'{chat_id}-{mid}' for mid in message_ids}))
            )
            if db is None:
                await session.commit()
            else:
                await session.flush()
            return True

    # Analytics methods
    async def get_analytics_summary(
        self,
        start_date: Optional[int] = None,
        end_date: Optional[int] = None,
        group_id: Optional[str] = None,
        db: Optional[AsyncSession] = None,
    ) -> dict[str, int]:
        """Return dashboard totals without materializing every model, user, and chat group."""
        async with get_async_db_context(db) as db:
            from open_webui.models.groups import group_user_memberships

            stmt = select(
                func.count(ChatMessage.model_id).label('total_messages'),
                func.count(distinct(ChatMessage.chat_id)).label('total_chats'),
                func.count(distinct(ChatMessage.model_id)).label('total_models'),
                # GROUP BY user_id included the anonymous/null group in the old summary.
                (
                    func.count(distinct(ChatMessage.user_id))
                    + case((func.count() > func.count(ChatMessage.user_id), 1), else_=0)
                ).label('total_users'),
            ).where(ChatMessage.role == 'assistant')
            if start_date:
                stmt = stmt.where(ChatMessage.created_at >= start_date)
            if end_date:
                stmt = stmt.where(ChatMessage.created_at <= end_date)
            if group_id:
                group_users = select(group_user_memberships([group_id], True).c.user_id).scalar_subquery()
                stmt = stmt.where(ChatMessage.user_id.in_(group_users))

            return dict((await db.execute(stmt)).mappings().one())

    async def get_message_count_by_model(
        self,
        start_date: Optional[int] = None,
        end_date: Optional[int] = None,
        group_id: Optional[str] = None,
        db: Optional[AsyncSession] = None,
    ) -> dict[str, int]:
        async with get_async_db_context(db) as db:
            from open_webui.models.groups import group_user_memberships

            stmt = select(ChatMessage.model_id, func.count(ChatMessage.id).label('count')).filter(
                ChatMessage.role == 'assistant',
                ChatMessage.model_id.isnot(None),
            )

            if start_date:
                stmt = stmt.filter(ChatMessage.created_at >= start_date)
            if end_date:
                stmt = stmt.filter(ChatMessage.created_at <= end_date)
            if group_id:
                group_users = select(group_user_memberships([group_id], True).c.user_id).scalar_subquery()
                stmt = stmt.filter(ChatMessage.user_id.in_(group_users))

            stmt = stmt.group_by(ChatMessage.model_id)
            result = await db.execute(stmt)
            return {row.model_id: row.count for row in result.all()}

    async def get_model_analytics(
        self,
        start_date: Optional[int] = None,
        end_date: Optional[int] = None,
        group_id: Optional[str] = None,
        db: Optional[AsyncSession] = None,
    ) -> dict[str, dict]:
        """Count messages, distinct users, and chats per model in one pass."""
        async with get_async_db_context(db) as db:
            from open_webui.models.groups import group_user_memberships

            stmt = select(
                ChatMessage.model_id,
                func.max(ChatMessage.meta['model_name'].as_string()).label('model_name'),
                func.count(ChatMessage.id).label('count'),
                func.count(distinct(ChatMessage.user_id)).label('unique_users'),
                func.count(distinct(ChatMessage.chat_id)).label('unique_chats'),
            ).filter(
                ChatMessage.role == 'assistant',
                ChatMessage.model_id.isnot(None),
            )

            if start_date:
                stmt = stmt.filter(ChatMessage.created_at >= start_date)
            if end_date:
                stmt = stmt.filter(ChatMessage.created_at <= end_date)
            if group_id:
                group_users = select(group_user_memberships([group_id], True).c.user_id).scalar_subquery()
                stmt = stmt.filter(ChatMessage.user_id.in_(group_users))

            stmt = stmt.group_by(ChatMessage.model_id)
            result = await db.execute(stmt)
            return {
                row.model_id: {
                    'name': row.model_name if isinstance(row.model_name, str) and row.model_name.strip() else None,
                    'count': row.count,
                    'unique_users': row.unique_users,
                    'unique_chats': row.unique_chats,
                }
                for row in result.all()
            }

    async def get_token_usage_by_model(
        self,
        start_date: Optional[int] = None,
        end_date: Optional[int] = None,
        group_id: Optional[str] = None,
        db: Optional[AsyncSession] = None,
    ) -> dict[str, dict]:
        """Aggregate token usage by model using database-level aggregation."""
        async with get_async_db_context(db) as db:
            from open_webui.models.groups import group_user_memberships

            # We need the dialect to determine JSON extraction syntax
            # For async sessions, access via get_bind()
            bind = await db.connection()
            dialect = bind.dialect.name

            input_tokens, output_tokens = _token_columns(dialect)

            stmt = select(
                ChatMessage.model_id,
                func.coalesce(func.sum(input_tokens), 0).label('input_tokens'),
                func.coalesce(func.sum(output_tokens), 0).label('output_tokens'),
                func.count(ChatMessage.id).label('message_count'),
            ).filter(
                ChatMessage.role == 'assistant',
                ChatMessage.model_id.isnot(None),
                ChatMessage.usage.isnot(None),
            )

            if start_date:
                stmt = stmt.filter(ChatMessage.created_at >= start_date)
            if end_date:
                stmt = stmt.filter(ChatMessage.created_at <= end_date)
            if group_id:
                group_users = select(group_user_memberships([group_id], True).c.user_id).scalar_subquery()
                stmt = stmt.filter(ChatMessage.user_id.in_(group_users))

            stmt = stmt.group_by(ChatMessage.model_id)
            result = await db.execute(stmt)

            return {
                row.model_id: {
                    'input_tokens': row.input_tokens,
                    'output_tokens': row.output_tokens,
                    'total_tokens': row.input_tokens + row.output_tokens,
                    'message_count': row.message_count,
                }
                for row in result.all()
            }

    async def get_user_analytics(
        self,
        start_date: Optional[int] = None,
        end_date: Optional[int] = None,
        group_id: Optional[str] = None,
        db: Optional[AsyncSession] = None,
    ) -> dict[str, dict]:
        """Aggregate all message counts and token usage per user in one pass."""
        async with get_async_db_context(db) as db:
            from open_webui.models.groups import group_user_memberships

            bind = await db.connection()
            dialect = bind.dialect.name

            input_tokens, output_tokens = _token_columns(dialect)

            # The previous token query excluded anonymous users; keep those totals at zero.
            input_tokens = case((ChatMessage.user_id.isnot(None), input_tokens), else_=0)
            output_tokens = case((ChatMessage.user_id.isnot(None), output_tokens), else_=0)

            stmt = select(
                ChatMessage.user_id,
                func.coalesce(func.sum(input_tokens), 0).label('input_tokens'),
                func.coalesce(func.sum(output_tokens), 0).label('output_tokens'),
                func.count(ChatMessage.id).label('message_count'),
            ).filter(
                ChatMessage.role == 'assistant',
            )

            if start_date:
                stmt = stmt.filter(ChatMessage.created_at >= start_date)
            if end_date:
                stmt = stmt.filter(ChatMessage.created_at <= end_date)
            if group_id:
                group_users = select(group_user_memberships([group_id], True).c.user_id).scalar_subquery()
                stmt = stmt.filter(ChatMessage.user_id.in_(group_users))

            stmt = stmt.group_by(ChatMessage.user_id)
            result = await db.execute(stmt)

            return {
                row.user_id: {
                    'input_tokens': row.input_tokens,
                    'output_tokens': row.output_tokens,
                    'total_tokens': row.input_tokens + row.output_tokens,
                    'message_count': row.message_count,
                }
                for row in result.all()
            }

    async def get_user_usage_summary(
        self,
        user_id: str,
        start_date: Optional[int] = None,
        end_date: Optional[int] = None,
        include_active_days: bool = True,
        timezone: Optional[str] = None,
        db: Optional[AsyncSession] = None,
    ) -> dict:
        async with get_async_db_context(db) as db:
            bind = await db.connection()
            dialect = bind.dialect.name
            input_tokens, output_tokens = _token_columns(dialect)
            assistant = ChatMessage.role == 'assistant'
            day = _user_daily_bucket(dialect, _timezone(timezone)) if include_active_days else None

            columns = [
                func.count(ChatMessage.id).label('messages'),
                func.count(case((ChatMessage.role == 'user', 1))).label('user_messages'),
                func.count(case((assistant, 1))).label('assistant_messages'),
                func.coalesce(func.sum(case((assistant, input_tokens))), 0).label('input_tokens'),
                func.coalesce(func.sum(case((assistant, output_tokens))), 0).label('output_tokens'),
                func.count(distinct(case((assistant, ChatMessage.model_id)))).label('models_used'),
                func.count(distinct(ChatMessage.chat_id)).label('chats'),
            ]
            if day is not None:
                columns.append(func.count(distinct(case((ChatMessage.created_at > 0, day)))).label('active_days'))

            stmt = select(*columns).where(ChatMessage.user_id == user_id)
            if start_date:
                stmt = stmt.where(ChatMessage.created_at >= start_date)
            if end_date:
                stmt = stmt.where(ChatMessage.created_at <= end_date)

            row = (await db.execute(stmt)).one()
            input_total = int(row.input_tokens)
            output_total = int(row.output_tokens)

            return {
                'messages': int(row.messages),
                'user_messages': int(row.user_messages),
                'assistant_messages': int(row.assistant_messages),
                'input_tokens': input_total,
                'output_tokens': output_total,
                'total_tokens': input_total + output_total,
                'models_used': int(row.models_used),
                'chats': int(row.chats),
                'active_days': int(row.active_days) if day is not None else 0,
            }

    async def get_user_first_message_created_at(
        self,
        user_id: str,
        db: Optional[AsyncSession] = None,
    ) -> Optional[int]:
        async with get_async_db_context(db) as db:
            result = await db.execute(
                select(func.min(ChatMessage.created_at)).filter(
                    ChatMessage.user_id == user_id,
                    ChatMessage.created_at > 0,
                )
            )
            value = result.scalar()
            return int(_normalize_timestamp(value)) if value else None

    async def get_user_daily_usage(
        self,
        user_id: str,
        start_date: int,
        end_date: int,
        timezone: Optional[str] = None,
        db: Optional[AsyncSession] = None,
    ) -> list[dict]:
        async with get_async_db_context(db) as db:
            tz = _timezone(timezone)
            bind = await db.connection()
            dialect = bind.dialect.name
            input_tokens, output_tokens = _token_columns(dialect)
            day = _user_daily_bucket(dialect, tz)

            base_filters = (
                ChatMessage.user_id == user_id,
                ChatMessage.created_at >= start_date,
                ChatMessage.created_at <= end_date,
                ChatMessage.created_at > 0,
            )

            daily: dict[str, dict] = {}
            totals_stmt = (
                select(
                    day.label('date'),
                    func.count(ChatMessage.id).label('messages'),
                    func.count(distinct(ChatMessage.chat_id)).label('chats'),
                    func.coalesce(
                        func.sum(func.coalesce(input_tokens, 0) + func.coalesce(output_tokens, 0)),
                        0,
                    ).label('tokens'),
                )
                .where(*base_filters)
                .group_by(day)
            )
            for row in (await db.execute(totals_stmt)).all():
                daily[row.date] = {
                    'date': row.date,
                    'messages': int(row.messages),
                    'chats': int(row.chats),
                    'tokens': int(row.tokens),
                    'models': {},
                }

            models_stmt = (
                select(
                    day.label('date'),
                    ChatMessage.model_id,
                    func.count(ChatMessage.id).label('count'),
                )
                .where(
                    *base_filters,
                    ChatMessage.role == 'assistant',
                    ChatMessage.model_id.isnot(None),
                    ChatMessage.model_id != '',
                )
                .group_by(day, ChatMessage.model_id)
            )
            for row in (await db.execute(models_stmt)).all():
                entry = daily.get(row.date)
                if entry is not None:
                    entry['models'][row.model_id] = int(row.count)

            current = datetime.fromtimestamp(_normalize_timestamp(start_date), tz=tz).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            end_dt = datetime.fromtimestamp(_normalize_timestamp(end_date), tz=tz).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            while current <= end_dt:
                date = current.strftime('%Y-%m-%d')
                daily.setdefault(
                    date,
                    {'date': date, 'messages': 0, 'chats': 0, 'tokens': 0, 'models': {}},
                )
                current += timedelta(days=1)

            return sorted(daily.values(), key=lambda x: x['date'])

    async def get_user_top_models(
        self,
        user_id: str,
        start_date: int,
        end_date: int,
        limit: int = 5,
        db: Optional[AsyncSession] = None,
    ) -> list[dict]:
        async with get_async_db_context(db) as db:
            bind = await db.connection()
            dialect = bind.dialect.name
            input_tokens, output_tokens = _token_columns(dialect)

            stmt = (
                select(
                    ChatMessage.model_id,
                    func.count(ChatMessage.id).label('messages'),
                    func.coalesce(func.sum(input_tokens), 0).label('input_tokens'),
                    func.coalesce(func.sum(output_tokens), 0).label('output_tokens'),
                )
                .filter(
                    ChatMessage.user_id == user_id,
                    ChatMessage.role == 'assistant',
                    ChatMessage.model_id.isnot(None),
                    ChatMessage.created_at >= start_date,
                    ChatMessage.created_at <= end_date,
                )
                .group_by(ChatMessage.model_id)
                .order_by(func.count(ChatMessage.id).desc())
                .limit(limit)
            )
            result = await db.execute(stmt)
            return [
                {
                    'model_id': row.model_id,
                    'messages': row.messages,
                    'input_tokens': int(row.input_tokens or 0),
                    'output_tokens': int(row.output_tokens or 0),
                    'total_tokens': int(row.input_tokens or 0) + int(row.output_tokens or 0),
                }
                for row in result.all()
            ]

    async def get_user_top_tools(
        self,
        user_id: str,
        start_date: int,
        end_date: int,
        limit: int = 5,
        db: Optional[AsyncSession] = None,
    ) -> list[dict]:
        async with get_async_db_context(db) as db:
            dialect = (await db.connection()).dialect.name
            output_stmt, extra_stmt = _user_tool_statements(
                dialect,
                (
                    ChatMessage.user_id == user_id,
                    ChatMessage.created_at >= start_date,
                    ChatMessage.created_at <= end_date,
                ),
            )
            counts: Counter[str] = Counter()
            for item_type, name, fn_name, *nested, count in (await db.execute(output_stmt)).all():
                stub = {
                    'type': item_type,
                    'name': name,
                    'function': {'name': fn_name},
                    'tools': [json.loads(text) for text in nested if text is not None],
                }
                for tool_name in _extract_tool_names(stub):
                    counts[tool_name] += count
            for row in (await db.execute(extra_stmt)).all():
                counts.update(_extract_tool_names(list(row)))

            return [{'name': name, 'count': count} for name, count in counts.most_common(limit)]

    async def get_message_count_by_user(
        self,
        start_date: Optional[int] = None,
        end_date: Optional[int] = None,
        group_id: Optional[str] = None,
        db: Optional[AsyncSession] = None,
    ) -> dict[str, int]:
        async with get_async_db_context(db) as db:
            from open_webui.models.groups import group_user_memberships

            stmt = select(ChatMessage.user_id, func.count(ChatMessage.id).label('count')).filter(
                ChatMessage.role == 'assistant',
            )

            if start_date:
                stmt = stmt.filter(ChatMessage.created_at >= start_date)
            if end_date:
                stmt = stmt.filter(ChatMessage.created_at <= end_date)
            if group_id:
                group_users = select(group_user_memberships([group_id], True).c.user_id).scalar_subquery()
                stmt = stmt.filter(ChatMessage.user_id.in_(group_users))

            stmt = stmt.group_by(ChatMessage.user_id)
            result = await db.execute(stmt)
            return {row.user_id: row.count for row in result.all()}

    async def get_message_count_by_chat(
        self,
        start_date: Optional[int] = None,
        end_date: Optional[int] = None,
        group_id: Optional[str] = None,
        db: Optional[AsyncSession] = None,
    ) -> dict[str, int]:
        async with get_async_db_context(db) as db:
            from open_webui.models.groups import group_user_memberships

            stmt = select(ChatMessage.chat_id, func.count(ChatMessage.id).label('count')).filter(
                ChatMessage.role == 'assistant',
            )

            if start_date:
                stmt = stmt.filter(ChatMessage.created_at >= start_date)
            if end_date:
                stmt = stmt.filter(ChatMessage.created_at <= end_date)
            if group_id:
                group_users = select(group_user_memberships([group_id], True).c.user_id).scalar_subquery()
                stmt = stmt.filter(ChatMessage.user_id.in_(group_users))

            stmt = stmt.group_by(ChatMessage.chat_id)
            result = await db.execute(stmt)
            return {row.chat_id: row.count for row in result.all()}

    async def get_usage_over_time_by_model(
        self,
        start_date: Optional[int] = None,
        end_date: Optional[int] = None,
        group_id: Optional[str] = None,
        db: Optional[AsyncSession] = None,
        granularity: str = 'daily',
        metric: str = 'messages',
        bucket_offset: int = 0,
    ) -> dict[str, dict[str, int]]:
        """Get message counts or total tokens grouped by time bucket and model."""
        bucket_minutes = {'10m': 10, 'hourly': 60, '3h': 180, '6h': 360, 'daily': 1440}[granularity]
        date_format = '%Y-%m-%d' if granularity == 'daily' else '%Y-%m-%d %H:%M'
        step = timedelta(minutes=bucket_minutes)

        def bucket_start(timestamp):
            # Shift comparison events before bucketing so partial intervals align exactly.
            date = datetime.fromtimestamp(_normalize_timestamp(timestamp) + bucket_offset)
            minutes = date.hour * 60 + date.minute
            minutes = minutes // bucket_minutes * bucket_minutes
            return date.replace(hour=minutes // 60, minute=minutes % 60, second=0, microsecond=0)

        async with get_async_db_context(db) as db:
            from open_webui.models.groups import group_user_memberships

            bind = await db.connection()
            day = _daily_usage_bucket(bind.dialect.name, bucket_offset) if granularity == 'daily' else None
            value = literal(1)
            if metric == 'tokens':
                input_tokens, output_tokens = _token_columns(bind.dialect.name)
                value = func.coalesce(input_tokens, 0) + func.coalesce(output_tokens, 0)

            stmt = select(
                day if day is not None else ChatMessage.created_at,
                ChatMessage.model_id,
                func.sum(value) if day is not None else value,
            ).filter(
                ChatMessage.role == 'assistant',
                ChatMessage.model_id.isnot(None),
            )

            if start_date:
                stmt = stmt.filter(ChatMessage.created_at >= start_date)
            if end_date:
                stmt = stmt.filter(ChatMessage.created_at <= end_date)
            if group_id:
                group_users = select(group_user_memberships([group_id], True).c.user_id).scalar_subquery()
                stmt = stmt.filter(ChatMessage.user_id.in_(group_users))

            if day is not None:
                stmt = stmt.group_by(day, ChatMessage.model_id)
            result = await db.execute(stmt.where(ChatMessage.created_at > 0))
            counts: dict[str, dict[str, int]] = {}
            for timestamp, model_id, value in result.all():
                date_str = timestamp if day is not None else bucket_start(timestamp).strftime(date_format)
                bucket = counts.setdefault(date_str, {})
                bucket[model_id] = bucket.get(model_id, 0) + int(value)

            if start_date and end_date:
                current = bucket_start(start_date)
                end_dt = datetime.fromtimestamp(_normalize_timestamp(end_date) + bucket_offset)
                while current <= end_dt:
                    counts.setdefault(current.strftime(date_format), {})
                    current += step

            return counts


ChatMessages = ChatMessageTable()
