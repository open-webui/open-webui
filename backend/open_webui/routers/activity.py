"""What happened in the places a user can open, read from the rows each feature already keeps."""

from copy import deepcopy
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from open_webui.constants import ERROR_MESSAGES
from open_webui.internal.db import get_async_session
from open_webui.utils.auth import get_verified_user
from open_webui.utils.inbox import resource_access, resource_queries, source_models
from open_webui.utils.session_records import has_pending_tool_approval
from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter()

# What each "Show" choice covers, by the first part of an item's type.
KINDS = {
    'chats': {'chat'},
    'automations': {'automation'},
    'tasks': {'task'},
    'channels': {'channel'},
    'comments': {'comment'},
    'notes': {'note'},
    'calendar': {'calendar'},
    'knowledge': {'knowledge'},
    'workspace': {'model', 'prompt', 'tool', 'skill'},
    'teams': {'team'},
}

# Comments, messages, notes, calendar events and runs are stamped in nanoseconds; the rest in seconds.
NS = 1_000_000_000


def item(type, created_at, actor, object, target=None, **data):
    return {
        'id': f'{type}:{object["id"]}:{created_at}:{actor.get("id")}:{data.get("message_id") or ""}',
        'type': type,
        'created_at': created_at,
        'actor': actor,
        'object': object,
        'target': target,
        'data': data,
        'count': 1,
    }


def person(id):
    return {'type': 'user', 'id': id}


@router.get('/waiting')
async def get_waiting_chats(
    limit: int = Query(5, ge=1, le=50),
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    """The user's own chats that stopped until they approve a tool call or answer a question, newest first."""
    from open_webui.models.chat_messages import ChatMessage
    from open_webui.models.chats import Chat

    unfinished = await db.stream(
        select(ChatMessage.chat_id, ChatMessage.output, ChatMessage.updated_at, Chat.title)
        .join(Chat, Chat.id == ChatMessage.chat_id)
        .where(
            Chat.user_id == user.id,
            Chat.archived.is_(False),
            Chat.meta['internal'].as_boolean().is_not(True),
            ChatMessage.role == 'assistant',
            ChatMessage.done.is_(False),
        )
        .order_by(ChatMessage.updated_at.desc())
    )
    chats, more = {}, False
    async for row in unfinished:
        if row.chat_id in chats or not has_pending_tool_approval(row.output):
            continue
        if len(chats) == limit:
            more = True
            break
        # A question is always the only call of its turn, so the last call tells which it is.
        call = next(i for i in reversed(row.output) if isinstance(i, dict) and i.get('type') == 'function_call')
        chats[row.chat_id] = {
            'id': row.chat_id,
            'title': row.title,
            'updated_at': row.updated_at,
            'question': call.get('name') == 'ask_user',
        }
    await unfinished.close()
    return {'items': list(chats.values()), 'more': more}


@router.get('/')
async def get_activity(
    request: Request,
    limit: int = Query(5, ge=1, le=50),
    show: Literal[tuple(KINDS)] | None = None,
    actor: Literal['me', 'people', 'agents'] | None = None,
    sort: Literal['last_activity'] | None = None,
    cursor: str | None = Query(None, max_length=100),
    user_id: str | None = None,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    from open_webui.config import BYPASS_ADMIN_ACCESS_CONTROL, DEFAULT_USER_PERMISSIONS
    from open_webui.env import ENABLE_ADMIN_CHAT_ACCESS, ENABLE_TOOLS
    from open_webui.models.access_grants import AccessGrants
    from open_webui.models.apps import App
    from open_webui.models.automations import Automation, AutomationRun
    from open_webui.models.calendar import CalendarEvent, CalendarEventAttendee
    from open_webui.models.channels import Channel, ChannelMember, ChannelWebhook
    from open_webui.models.chat_messages import ChatMessage
    from open_webui.models.chats import Chat
    from open_webui.models.comments import Comment
    from open_webui.models.files import File
    from open_webui.models.folders import Folder
    from open_webui.models.knowledge import Knowledge, KnowledgeFile
    from open_webui.models.messages import Message
    from open_webui.models.model_history import ModelHistory
    from open_webui.models.models import Model
    from open_webui.models.notes import Note
    from open_webui.models.prompt_history import PromptHistory
    from open_webui.models.prompts import Prompt
    from open_webui.models.shared_chats import SharedChat
    from open_webui.models.skill_history import SkillHistory
    from open_webui.models.skills import Skill
    from open_webui.models.tasks import Task, TaskHistory
    from open_webui.models.teams import Team, TeamMember
    from open_webui.models.tool_history import ToolHistory
    from open_webui.models.tools import Tool
    from open_webui.models.users import User, Users
    from open_webui.utils.access_control import combine_permissions, fill_missing_permissions
    from open_webui.utils.access_control.folders import accessible_folder_ids

    # A later page: the time of the last item the previous page ended on.
    timestamp = None
    if cursor:
        try:
            timestamp = int(cursor)
            if not 0 <= timestamp <= 2**63 - 1:
                raise ValueError()
        except ValueError:
            raise HTTPException(422, 'Invalid activity cursor')

    # An admin can see what someone else did, as that person's own feed shows it.
    if user_id:
        if user.role != 'admin':
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
        user = await Users.get_user_by_id(user_id, db=db)
        if not user:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail=ERROR_MESSAGES.USER_NOT_FOUND)
        actor = 'me'

    config, groups = await resource_access([user.id], db)
    user_groups = groups[user.id]
    queries = resource_queries(user, user_groups, config, admin_access=False)
    # Another user's chats only with admin chat access on, as the admin Chats tab.
    if user_id and not ENABLE_ADMIN_CHAT_ACCESS:
        queries.pop('chat', None)
    if not ENABLE_TOOLS:
        queries.pop('tool', None)
    if user.role != 'admin':
        permissions = fill_missing_permissions(deepcopy(config.get('user.permissions') or {}), DEFAULT_USER_PERMISSIONS)
        for group in user_groups:
            combine_permissions(permissions, group.permissions or {})
        workspace = permissions.get('workspace') or {}
        for kind, permission in (
            ('model', 'models'),
            ('knowledge', 'knowledge'),
            ('prompt', 'prompts'),
            ('tool', 'tools'),
            ('skill', 'skills'),
        ):
            if not workspace.get(permission):
                queries.pop(kind, None)
    if not (user.role == 'admin' and BYPASS_ADMIN_ACCESS_CONTROL):
        group_ids = [group.id for group in user_groups]
        # Model and tool links open their editors, which require write access.
        for kind, parent in (('model', Model), ('tool', Tool)):
            if kind in queries:
                write_grant = AccessGrants.has_grant_expression(
                    user.id, kind, parent.id, permission='write', user_group_ids=group_ids
                )
                queries[kind] = queries[kind].where(or_(parent.user_id == user.id, write_grant))
    folder_ids = set((await db.scalars(accessible_folder_ids(user.id, [group.id for group in user_groups]))).all())
    items, waiting = [], []
    more_waiting = False

    async def latest(query, at, per_item=None, ns=False):
        # By last activity: only each item's newest row, so one busy chat can't fill every slot.
        if sort == 'last_activity' and per_item:
            by, key = per_item
            rank = func.row_number().over(partition_by=by, order_by=at.desc()).label('rank')
            ranked = query.with_only_columns(key.label('key'), rank).order_by(None).subquery()
            query = query.where(key.in_(select(ranked.c.key).where(ranked.c.rank == 1)))
        # A later page: up to the end of the second the last one stopped at. Rows from that second
        # come again, and the page drops them by id.
        if timestamp is not None:
            query = query.where(at < min((timestamp + 1) * (NS if ns else 1), 2**63 - 1))
        return (await db.execute(query.order_by(at.desc()).limit(limit))).all()

    model_list = getattr(request.app.state, 'MODELS', {}) or {}

    def model(id):
        # Agent models are discovered per machine and never cached, so name them provider/model as discovery does.
        name = (
            '/'.join(id.split(':')[2:]) if (id or '').startswith('agent:') else (model_list.get(id) or {}).get('name')
        )
        return {'type': 'model', 'id': id, 'name': name or id}

    if 'chat' in queries and sort == 'last_activity':
        # One row per chat, by when it last changed, saying what happened last: as the old recent
        # chats list ordered them, in the same words as the newest view.
        from open_webui.runs import has_active_runs

        chats = await latest(
            select(Chat.id, Chat.title, Chat.user_id, Chat.updated_at, Chat.last_read_at, Chat.folder_id, Folder.name)
            .outerjoin(Folder, Folder.id == Chat.folder_id)
            .where(
                Chat.id.in_(queries['chat']),
                Chat.archived.is_(False),
                Chat.meta['internal'].as_boolean().is_not(True),
            ),
            Chat.updated_at,
        )
        ids = [row.id for row in chats]
        pending = {}
        for row in (
            await db.execute(
                select(ChatMessage.id, ChatMessage.chat_id, ChatMessage.model_id, ChatMessage.output)
                .where(ChatMessage.chat_id.in_(ids), ChatMessage.role == 'assistant', ChatMessage.done.is_(False))
                .order_by(ChatMessage.updated_at.desc())
            )
        ).all():
            if row.chat_id not in pending and has_pending_tool_approval(row.output):
                pending[row.chat_id] = row
        # A reply starts in the same second as the message it answers, then finishes later.
        rank = func.row_number().over(
            partition_by=ChatMessage.chat_id,
            order_by=(
                ChatMessage.updated_at.desc(),
                ChatMessage.created_at.desc(),
                case((ChatMessage.role == 'assistant', 0), else_=1),
            ),
        )
        ranked = select(ChatMessage.id, rank.label('rank')).where(ChatMessage.chat_id.in_(ids)).subquery()
        last = {
            row.chat_id: row
            for row in (
                await db.execute(
                    select(
                        ChatMessage.id,
                        ChatMessage.chat_id,
                        ChatMessage.role,
                        ChatMessage.user_id,
                        ChatMessage.model_id,
                        ChatMessage.done,
                        ChatMessage.error,
                    ).where(ChatMessage.id.in_(select(ranked.c.id).where(ranked.c.rank == 1)))
                )
            ).all()
        }
        for row in chats:
            message = pending.get(row.id) or last.get(row.id)
            active = row.id not in pending and await has_active_runs(request.app.state.redis, row.id)
            if row.id in pending:
                verb, by = 'chat.waiting', model(message.model_id)
            elif message is None:
                verb, by = 'chat.created', person(row.user_id)
            elif message.role == 'user':
                verb, by = 'chat.wrote', person(message.user_id)
            elif active:
                verb, by = 'chat.working', model(message.model_id)
            else:
                verb, by = 'chat.failed' if message.error else 'chat.replied', model(message.model_id)
            items.append(
                item(
                    verb,
                    row.updated_at,
                    by,
                    {'type': 'chat', 'id': row.id, 'title': row.title},
                    {'type': 'folder', 'id': row.folder_id, 'title': row.name} if row.folder_id in folder_ids else None,
                    message_id=message.id.removeprefix(f'{row.id}-') if message else None,
                    active=active,
                    # Same rule as the sidebar: never read, or updated since it was last read.
                    unread=row.user_id == user.id
                    and not active
                    and (not row.last_read_at or row.updated_at > row.last_read_at),
                )
            )
    elif 'chat' in queries:

        def chat_item(type, message, title, folder_id, folder, actor, created_at):
            return item(
                type,
                created_at,
                actor,
                {'type': 'chat', 'id': message.chat_id, 'title': title},
                {'type': 'folder', 'id': folder_id, 'title': folder} if folder_id in folder_ids else None,
                message_id=message.id.removeprefix(f'{message.chat_id}-'),
            )

        messages = (
            select(ChatMessage, Chat.title, Chat.folder_id, Folder.name)
            .join(Chat, Chat.id == ChatMessage.chat_id)
            .outerjoin(Folder, Folder.id == Chat.folder_id)
            .where(
                Chat.id.in_(queries['chat']),
                Chat.archived.is_(False),
                Chat.meta['internal'].as_boolean().is_not(True),
            )
        )
        # Chats waiting on a tool approval, on the first page only, newest first and capped like the rest
        # of the list: read row by row and stop at the cap, so stuck runs piling up don't slow the page.
        if timestamp is None:
            unfinished = await db.stream(
                messages.where(ChatMessage.role == 'assistant', ChatMessage.done.is_(False)).order_by(
                    ChatMessage.updated_at.desc()
                )
            )
            async for message, *chat in unfinished:
                if has_pending_tool_approval(message.output) and message.chat_id not in {
                    i['object']['id'] for i in waiting
                }:
                    if len(waiting) == limit:
                        more_waiting = True
                        break
                    waiting.append(
                        chat_item('chat.waiting', message, *chat, model(message.model_id), message.updated_at)
                    )
            await unfinished.close()
        # A reply in an automation's own chat is that run, which has its own row.
        for message, *chat in await latest(
            messages.where(
                ChatMessage.role == 'assistant',
                ChatMessage.done.is_not(False),
                Chat.meta['automation_id'].as_string().is_(None),
            ),
            ChatMessage.updated_at,
            per_item=(ChatMessage.chat_id, ChatMessage.id),
        ):
            verb = 'chat.failed' if message.error else 'chat.replied'
            items.append(chat_item(verb, message, *chat, model(message.model_id), message.updated_at))
        # Only other people's messages: your own chats are already in the sidebar.
        for message, *chat in await latest(
            messages.where(ChatMessage.role == 'user', ChatMessage.user_id != user.id),
            ChatMessage.created_at,
            per_item=(ChatMessage.chat_id, ChatMessage.id),
        ):
            items.append(chat_item('chat.wrote', message, *chat, person(message.user_id), message.created_at))
        for row in await latest(
            select(SharedChat.user_id, SharedChat.chat_id, SharedChat.created_at, Chat.title)
            .join(Chat, Chat.id == SharedChat.chat_id)
            .where(Chat.id.in_(queries['chat']), Chat.archived.is_(False)),
            SharedChat.created_at,
            per_item=(SharedChat.chat_id, SharedChat.id),
        ):
            chat = {'type': 'chat', 'id': row.chat_id, 'title': row.title}
            items.append(item('chat.shared', row.created_at, person(row.user_id), chat))

    if 'automation' in queries:
        for run, name in await latest(
            select(AutomationRun, Automation.name)
            .join(Automation, Automation.id == AutomationRun.automation_id)
            .where(Automation.id.in_(queries['automation'])),
            AutomationRun.created_at,
            per_item=(AutomationRun.automation_id, AutomationRun.id),
            ns=True,
        ):
            items.append(
                item(
                    'automation.failed' if run.status == 'error' else 'automation.ran',
                    run.created_at // NS,
                    {'type': 'automation', 'id': run.automation_id, 'name': name},
                    {'type': 'automation', 'id': run.automation_id, 'title': name},
                    run_id=run.id,
                )
            )

    if 'task' in queries:
        for row in await latest(
            select(Task.id, Task.title, Task.number, Task.user_id, Task.created_at).where(Task.id.in_(queries['task'])),
            Task.created_at,
        ):
            task = {'type': 'task', 'id': row.id, 'title': row.title, 'number': row.number}
            items.append(item('task.created', row.created_at, person(row.user_id), task))
        for change, title, number in await latest(
            select(TaskHistory, Task.title, Task.number)
            .join(Task, Task.id == TaskHistory.task_id)
            .where(Task.id.in_(queries['task']), TaskHistory.user_id.is_not(None)),
            TaskHistory.created_at,
            per_item=(TaskHistory.task_id, TaskHistory.id),
        ):
            task = {'type': 'task', 'id': change.task_id, 'title': title, 'number': number}
            is_hidden = change.field == 'folder_id' and change.new_value not in folder_ids
            items.append(
                item(
                    'task.updated',
                    change.created_at,
                    person(change.user_id),
                    task,
                    field=change.field,
                    value=None if is_hidden else change.new_value,
                    name=None if is_hidden else change.new_name,
                )
            )

    if config.get('comments.enable'):
        parents = source_models()
        for kind in ('chat', 'task', 'note', 'model', 'knowledge', 'prompt', 'skill', 'tool', 'canvas'):
            # By last activity a chat's row is the chat itself, with its state.
            if kind not in queries or (kind == 'chat' and sort == 'last_activity'):
                continue
            parent = parents[kind]
            title = parent.title if hasattr(parent, 'title') else parent.name
            for comment, name in await latest(
                select(Comment, title)
                .join(parent, parent.id == Comment.resource_id)
                .where(
                    Comment.resource_type == kind,
                    Comment.resource_id.in_(queries[kind]),
                    Comment.deleted_at.is_(None),
                ),
                Comment.created_at,
                per_item=(Comment.resource_id, Comment.id),
                ns=True,
            ):
                items.append(
                    item(
                        'comment.created',
                        comment.created_at // NS,
                        person(comment.user_id),
                        {'type': kind, 'id': comment.resource_id, 'title': name},
                        comment_id=comment.id,
                        target_type=comment.target_type,
                        target_id=comment.target_id,
                    )
                )

    if 'channel' in queries:
        # People's posts are counted by each channel's own unread badge; bots and webhooks are not.
        webhook_id = Message.meta[('webhook', 'id')].as_string()
        for row in await latest(
            select(
                Message.id,
                Message.channel_id,
                Message.parent_id,
                Message.created_at,
                Message.app_id,
                App.name.label('app'),
                webhook_id.label('webhook_id'),
                ChannelWebhook.name.label('webhook'),
                Channel.name,
            )
            .join(Channel, Channel.id == Message.channel_id)
            .outerjoin(App, App.id == Message.app_id)
            .outerjoin(ChannelWebhook, ChannelWebhook.id == webhook_id)
            .where(
                Message.channel_id.in_(queries['channel']), or_(Message.app_id.is_not(None), webhook_id.is_not(None))
            ),
            Message.created_at,
            per_item=(Message.channel_id, Message.id),
            ns=True,
        ):
            items.append(
                item(
                    'channel.posted',
                    row.created_at // NS,
                    {'type': 'app', 'id': row.app_id, 'name': row.app}
                    if row.app_id
                    else {'type': 'webhook', 'id': row.webhook_id, 'name': row.webhook},
                    {'type': 'channel', 'id': row.channel_id, 'title': row.name},
                    message_id=row.id,
                    parent_id=row.parent_id,
                )
            )
        for row in await latest(
            select(
                Message.id, Message.channel_id, Message.parent_id, Message.pinned_at, Message.pinned_by, Channel.name
            )
            .join(Channel, Channel.id == Message.channel_id)
            .where(
                Message.channel_id.in_(queries['channel']),
                Message.pinned_at.is_not(None),
                Message.pinned_by.is_not(None),
            ),
            Message.pinned_at,
            per_item=(Message.channel_id, Message.id),
            ns=True,
        ):
            items.append(
                item(
                    'channel.pinned',
                    row.pinned_at // NS,
                    person(row.pinned_by),
                    {'type': 'channel', 'id': row.channel_id, 'title': row.name},
                    message_id=row.id,
                    parent_id=row.parent_id,
                )
            )
        for member, app, name in await latest(
            select(ChannelMember, App.name, Channel.name)
            .join(Channel, Channel.id == ChannelMember.channel_id)
            .outerjoin(App, App.id == ChannelMember.app_id)
            .where(
                ChannelMember.channel_id.in_(queries['channel']),
                ChannelMember.invited_by.is_not(None),
                ChannelMember.invited_at.is_not(None),
            ),
            ChannelMember.invited_at,
            per_item=(ChannelMember.channel_id, ChannelMember.id),
            ns=True,
        ):
            items.append(
                item(
                    'channel.added',
                    member.invited_at // NS,
                    person(member.invited_by),
                    {'type': 'channel', 'id': member.channel_id, 'title': name},
                    member={'type': 'app', 'id': member.app_id, 'name': app}
                    if member.app_id
                    else person(member.user_id),
                )
            )

    if 'note' in queries:
        for row in await latest(
            select(Note.id, Note.title, Note.user_id, Note.created_at).where(Note.id.in_(queries['note'])),
            Note.created_at,
            ns=True,
        ):
            note = {'type': 'note', 'id': row.id, 'title': row.title}
            items.append(item('note.created', row.created_at // NS, person(row.user_id), note))

    if 'calendar' in queries:
        events = (CalendarEvent.calendar_id.in_(queries['calendar']), CalendarEvent.is_cancelled.is_(False))
        for row in await latest(
            select(CalendarEvent.id, CalendarEvent.title, CalendarEvent.user_id, CalendarEvent.created_at).where(
                *events
            ),
            CalendarEvent.created_at,
            ns=True,
        ):
            event = {'type': 'calendar_event', 'id': row.id, 'title': row.title}
            items.append(item('calendar.scheduled', row.created_at // NS, person(row.user_id), event))
        for row in await latest(
            select(
                CalendarEvent.id,
                CalendarEvent.title,
                CalendarEventAttendee.user_id,
                CalendarEventAttendee.status,
                CalendarEventAttendee.updated_at,
            )
            .join(CalendarEvent, CalendarEvent.id == CalendarEventAttendee.event_id)
            .where(*events, CalendarEventAttendee.status.in_(['accepted', 'declined', 'tentative'])),
            CalendarEventAttendee.updated_at,
            per_item=(CalendarEventAttendee.event_id, CalendarEventAttendee.id),
            ns=True,
        ):
            event = {'type': 'calendar_event', 'id': row.id, 'title': row.title}
            items.append(item('calendar.answered', row.updated_at // NS, person(row.user_id), event, status=row.status))

    if 'knowledge' in queries:
        for row in await latest(
            select(Knowledge.id, Knowledge.name, Knowledge.user_id, Knowledge.created_at).where(
                Knowledge.id.in_(queries['knowledge'])
            ),
            Knowledge.created_at,
        ):
            knowledge = {'type': 'knowledge', 'id': row.id, 'title': row.name}
            items.append(item('knowledge.created', row.created_at, person(row.user_id), knowledge))
        for row in await latest(
            select(Knowledge.id, Knowledge.name, KnowledgeFile.user_id, KnowledgeFile.created_at, File.filename)
            .join(Knowledge, Knowledge.id == KnowledgeFile.knowledge_id)
            .join(File, File.id == KnowledgeFile.file_id)
            .where(Knowledge.id.in_(queries['knowledge'])),
            KnowledgeFile.created_at,
            per_item=(KnowledgeFile.knowledge_id, KnowledgeFile.id),
        ):
            knowledge = {'type': 'knowledge', 'id': row.id, 'title': row.name}
            items.append(
                item('knowledge.file_added', row.created_at, person(row.user_id), knowledge, file=row.filename)
            )

    for kind, history, parent, column in (
        ('model', ModelHistory, Model, ModelHistory.model_id),
        ('prompt', PromptHistory, Prompt, PromptHistory.prompt_id),
        ('tool', ToolHistory, Tool, ToolHistory.tool_id),
        ('skill', SkillHistory, Skill, SkillHistory.skill_id),
    ):
        if kind not in queries:
            continue
        for row in await latest(
            select(column.label('id'), parent.name, history.user_id, history.created_at, history.commit_message)
            .join(parent, parent.id == column)
            .where(column.in_(queries[kind])),
            history.created_at,
            per_item=(column, history.id),
        ):
            resource = {'type': kind, 'id': row.id, 'title': row.name}
            items.append(
                item(f'{kind}.saved', row.created_at, person(row.user_id), resource, message=row.commit_message)
            )

    for row in await latest(
        select(TeamMember.team_id, TeamMember.user_id, TeamMember.invited_by, TeamMember.invited_at, Team.name)
        .join(Team, Team.id == TeamMember.team_id)
        .where(
            Team.deleted_at.is_(None),
            Team.id.in_(select(TeamMember.team_id).where(TeamMember.user_id == user.id)),
            TeamMember.invited_by.is_not(None),
            TeamMember.invited_at.is_not(None),
        ),
        TeamMember.invited_at,
        per_item=(TeamMember.team_id, TeamMember.id),
    ):
        team = {'type': 'team', 'id': row.team_id, 'title': row.name}
        items.append(item('team.added', row.invited_at, person(row.invited_by), team, member=person(row.user_id)))

    # Your own chats and automations count as yours, though the model or the automation acts in them.
    own = set()
    if actor == 'me':
        for kind, parent in (('chat', Chat), ('automation', Automation)):
            ids = {entry['object']['id'] for entry in items + waiting if entry['object']['type'] == kind}
            own |= set(
                (await db.execute(select(parent.id).where(parent.id.in_(ids), parent.user_id == user.id))).scalars()
            )

    def shown(entry):
        is_user = entry['actor']['type'] == 'user'
        if actor == 'me' and not ((is_user and entry['actor'].get('id') == user.id) or entry['object']['id'] in own):
            return False
        if actor in ('people', 'agents') and is_user != (actor == 'people'):
            return False
        return show is None or entry['type'].split('.')[0] in KINDS[show]

    waiting = [entry for entry in waiting if shown(entry)]
    more_waiting = more_waiting and bool(waiting)
    items = [entry for entry in items if shown(entry)]
    items.sort(key=lambda entry: entry['created_at'] or 0, reverse=True)
    if sort == 'last_activity':
        # One row per item, showing the newest thing that happened to it.
        seen = {(entry['object']['type'], entry['object']['id']) for entry in waiting}
        unique = []
        for entry in items:
            key = (entry['object']['type'], entry['object']['id'])
            if key not in seen:
                seen.add(key)
                unique.append(entry)
        items = unique
    # Newest first; a run of the same actor doing the same thing to the same object is one row.
    feed = []
    for entry in items:
        key = (entry['type'], entry['actor'].get('id'), entry['object']['id'])
        if feed and key == (feed[-1]['type'], feed[-1]['actor'].get('id'), feed[-1]['object']['id']):
            feed[-1]['count'] += 1
        elif len(feed) < limit:
            feed.append(entry)
        else:
            break

    people = [
        someone
        for entry in waiting + feed
        for someone in (entry['actor'], entry['data'].get('member'))
        if someone and someone['type'] == 'user'
    ]
    names = dict(
        (await db.execute(select(User.id, User.name).where(User.id.in_({someone['id'] for someone in people})))).all()
    )
    for someone in people:
        someone['name'] = names.get(someone['id'], '')
    # A full page may have more behind it. One that never got past the cursor's own second moves on
    # to the second before it, so a busy second can't hold the feed in place.
    next_cursor = None
    if len(feed) == limit:
        next_cursor = feed[-1]['created_at'] or 0
        if next_cursor == timestamp:
            next_cursor -= 1
        next_cursor = str(next_cursor) if next_cursor >= 0 else None
    return {'items': waiting + feed, 'more_waiting': more_waiting, 'next_cursor': next_cursor}
