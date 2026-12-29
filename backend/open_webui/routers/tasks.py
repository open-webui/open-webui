import logging
import time
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from open_webui.constants import ERROR_MESSAGES
from open_webui.events import EVENTS, publish_event
from open_webui.internal.db import get_async_db_context, get_async_session
from open_webui.models.chats import Chat, ChatTitleIdResponse
from open_webui.models.config import Config
from open_webui.models.folders import Folders
from open_webui.models.groups import Groups
from open_webui.models.notifications import emit_changes, insert_notifications
from open_webui.models.tags import TagModel, Tags, get_tag_id
from open_webui.models.tasks import (
    TASK_SORT_KEYS,
    STATUS_GLYPHS,
    Task,
    TaskForm,
    TaskHistoryModel,
    TaskModel,
    Tasks,
    TaskUpdateForm,
    task_statuses,
)
from open_webui.models.users import Users
from open_webui.routers.chats import add_active_state_to_chat_list
from open_webui.routers.folders import check_folders_permission
from open_webui.socket.main import emit_to_users
from open_webui.utils.access_control.folders import accessible_folder_ids, has_folder_access, has_folder_move_access
from open_webui.utils.access_control.tasks import folder_user_ids, has_task_access
from open_webui.utils.auth import get_verified_user, is_verified_user
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger(__name__)

router = APIRouter()


async def check_tasks_enabled(request: Request, user=Depends(get_verified_user)):
    if not await Config.get('tasks.enable'):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.FEATURE_DISABLED('Tasks'))
    # Tasks live in folders, so they need folders too.
    await check_folders_permission(request, user)


class TaskResponse(TaskModel):
    folder: Optional[dict] = None
    user: Optional[dict] = None
    assignee: Optional[dict] = None
    chat_count: int = 0
    write_access: Optional[bool] = None
    # The task's tags as list rows show them: id, name and color.
    tags: list[dict] = []


class TaskListResponse(BaseModel):
    tasks: list[TaskResponse]
    total: int
    has_more: bool


class TaskHistoryResponse(TaskHistoryModel):
    user: Optional[dict] = None


class TaskChatResponse(ChatTitleIdResponse):
    user_id: str
    owner_name: Optional[str] = None


async def task_responses(tasks: list[TaskModel], db: AsyncSession, user=None) -> list[TaskResponse]:
    """Tasks with their folder, creator and assignee, fetched once for the whole list.

    With a user, each task also says whether that user may edit it, checked once per folder.
    """
    folders = {
        folder.id: folder for folder in await Folders.get_folders_by_ids(list({t.folder_id for t in tasks}), db=db)
    }
    writable = (
        {id: await has_folder_access(user.id, folder, 'write', db) for id, folder in folders.items()} if user else {}
    )
    user_ids = {t.user_id for t in tasks} | {t.assignee_id for t in tasks if t.assignee_id}
    users = {
        u.id: {'id': u.id, 'name': u.name, 'archived_at': u.archived_at}
        for u in await Users.get_users_by_user_ids(list(user_ids), db=db)
    }
    chat_counts = await Tasks.get_chat_counts([t.id for t in tasks], db=db)
    tags = await Tags.get_tags_by_resources('task', [t.id for t in tasks], db=db)
    responses = []
    for task in tasks:
        folder = folders.get(task.folder_id)
        responses.append(
            TaskResponse(
                **task.model_dump(),
                folder=(
                    {
                        'id': folder.id,
                        'user_id': folder.user_id,
                        'name': folder.name,
                        'icon': (folder.meta or {}).get('icon'),
                        'statuses': (folder.meta or {}).get('statuses') or [],
                    }
                    if folder
                    else None
                ),
                user=users.get(task.user_id),
                assignee=users.get(task.assignee_id) if task.assignee_id else None,
                chat_count=chat_counts.get(task.id, 0),
                write_access=writable.get(task.folder_id) if user else None,
                tags=tags.get(task.id, []),
            )
        )
    return responses


async def get_readable_task(id: str, user, db: AsyncSession, permission: str = 'read') -> TaskModel:
    task = await Tasks.get_task_by_id(id, db=db)
    if task is None or not await has_task_access(user.id, task, 'read', db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ERROR_MESSAGES.NOT_FOUND)
    if permission == 'write' and not await has_task_access(user.id, task, 'write', db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
    return task


async def get_writable_folder(folder_id: str, user, db: AsyncSession):
    folder = await Folders.get_folder_by_id(folder_id, db=db)
    if folder is None or not await has_folder_access(user.id, folder, 'write', db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ERROR_MESSAGES.NOT_FOUND)
    return folder


def check_status(statuses: list[dict], value: str | None) -> None:
    if value is not None and all(item['id'] != value for item in statuses):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Unknown status for this folder')


async def check_assignee(folder, assignee_id: str | None, db: AsyncSession) -> None:
    if assignee_id is None:
        return
    writers = await folder_user_ids(folder, 'write', db)
    if writers is not None and assignee_id not in writers:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail='The assignee must be able to edit the folder'
        )
    if not is_verified_user(await Users.get_user_by_id(assignee_id, db=db)):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Unknown assignee')


async def notify_task_change(task: TaskModel, actor_id: str, db: AsyncSession) -> None:
    """Refresh open task lists and pages of everyone who can read the task's folder."""
    folder = await Folders.get_folder_by_id(task.folder_id, db=db)
    readers = await folder_user_ids(folder, 'read', db) if folder else None
    [response] = await task_responses([task], db)
    await emit_to_users(
        'events',
        {'data': {'type': 'task:changed', 'data': {'task': response.model_dump()}}},
        list(readers if readers is not None else {actor_id}),
    )


async def notify_assignee(task: TaskModel, actor_id: str) -> None:
    if not task.assignee_id or task.assignee_id == actor_id:
        return
    async with get_async_db_context() as db:
        recipients = await insert_notifications(
            recipients={task.assignee_id: 'task.assigned'},
            event_key=f'task.assigned:{task.id}:{time.time_ns()}',
            actor_id=actor_id,
            resource_type='task',
            resource_id=task.id,
            object_type='task',
            object_id=task.id,
            data={'number': task.number},
            db=db,
        )
        await db.commit()
    await emit_changes(recipients)


############################
# Tasks
############################


@router.get('/', response_model=TaskListResponse, dependencies=[Depends(check_tasks_enabled)])
async def get_tasks(
    folder_id: Optional[str] = None,
    assigned_to_me: bool = False,
    created_by_me: bool = False,
    search: Optional[str] = Query(default=None, max_length=256),
    status_ids: list[str] = Query(default=[], alias='status'),
    # 'none' keeps tasks whose status has no category.
    categories: list[Literal[(*STATUS_GLYPHS, 'none')]] = Query(default=[], alias='category'),
    priorities: list[str] = Query(default=[], alias='priority'),
    assignee_ids: list[str] = Query(default=[], alias='assignee_id'),
    folder_ids: list[str] = Query(default=[], alias='folder'),
    # 'none' keeps untagged tasks.
    tag_ids: list[str] = Query(default=[], alias='tag'),
    # Seconds; keeps tasks changed since then, as the folder chat list's Updated filter does.
    updated_at_gte: Optional[int] = None,
    sort_by: str = 'updated_at',
    sort_dir: Literal['asc', 'desc'] = 'desc',
    page: int = Query(default=1, ge=1),
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    if sort_by not in TASK_SORT_KEYS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Unknown sort')
    group_ids = {group.id for group in await Groups.get_groups_by_member_id(user.id, db=db, include_inherited=True)}
    page_data = await Tasks.get_tasks(
        accessible_folder_ids(user.id, group_ids, 'read'),
        folder_id=folder_id,
        assignee_id=user.id if assigned_to_me else None,
        creator_id=user.id if created_by_me else None,
        statuses=status_ids,
        categories=categories,
        priorities=priorities,
        assignee_ids=assignee_ids,
        folder_ids=folder_ids,
        tag_ids=tag_ids,
        updated_at_gte=updated_at_gte,
        search=search,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        db=db,
    )
    return TaskListResponse(
        tasks=await task_responses(page_data['tasks'], db, user),
        total=page_data['total'],
        has_more=page_data['has_more'],
    )


@router.get('/assignees', dependencies=[Depends(check_tasks_enabled)])
async def get_task_assignees(
    folder_id: str,
    query: str = Query(default='', max_length=256),
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    """Everyone who can edit the folder, plus archived people still holding tasks here when there is no search."""
    folder = await Folders.get_folder_by_id(folder_id, db=db)
    if folder is None or not await has_folder_access(user.id, folder, 'read', db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ERROR_MESSAGES.NOT_FOUND)
    writers = await folder_user_ids(folder, 'write', db)
    if writers is None:
        # Open to everyone: search the users instead of listing them all.
        result = await Users.get_users(
            filter={'query': query, 'archived': False, 'roles': ['user', 'admin']}, limit=30, db=db
        )
        users = result['users']
    else:
        users = await Users.get_users_by_user_ids(list(writers), db=db)
        text = query.strip().lower()
        users = [
            u
            for u in users
            if is_verified_user(u) and (not text or text in u.name.lower() or text in (u.email or '').lower())
        ]
    if not query:
        assignee_ids = await db.scalars(select(Task.assignee_id).where(Task.folder_id == folder_id).distinct())
        users += [u for u in await Users.get_users_by_user_ids(list(assignee_ids), db=db) if u.archived_at]
    return sorted(
        [{'id': u.id, 'name': u.name, 'archived_at': u.archived_at} for u in users],
        key=lambda entry: (entry['id'] != user.id, entry['name'].casefold()),
    )


@router.get('/tags', dependencies=[Depends(check_tasks_enabled)])
async def get_task_tag_counts(
    folder_id: Optional[str] = None,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    """Tags on the tasks the user can read, or a folder's, with how many carry each; for filters and pickers."""
    group_ids = {group.id for group in await Groups.get_groups_by_member_id(user.id, db=db, include_inherited=True)}
    task_ids = select(Task.id).where(Task.folder_id.in_(accessible_folder_ids(user.id, group_ids, 'read')))
    if folder_id:
        task_ids = task_ids.where(Task.folder_id == folder_id)
    return await Tags.get_tag_counts('task', task_ids, db=db)


@router.get('/count', dependencies=[Depends(check_tasks_enabled)])
async def count_folder_tasks(
    folder_id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    """How many tasks a folder and its subfolders hold; they go with the folder when it's deleted."""
    folder = await Folders.get_folder_by_id(folder_id, db=db)
    if folder is None or not await has_folder_access(user.id, folder, 'read', db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ERROR_MESSAGES.NOT_FOUND)
    folder_ids = await Folders.get_folder_ids_by_id_and_user_id_in_subtree(folder_id, folder.user_id, db=db)
    return {'count': await Tasks.count_tasks_by_folder_ids(folder_ids, db=db)}


@router.post('/create', response_model=TaskResponse, dependencies=[Depends(check_tasks_enabled)])
async def create_task(
    request: Request,
    form_data: TaskForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    folder = await get_writable_folder(form_data.folder_id, user, db)
    statuses = task_statuses(folder.meta)
    check_status(statuses, form_data.status)
    await check_assignee(folder, form_data.assignee_id, db)

    task = await Tasks.insert_new_task(user.id, form_data, statuses, db=db)
    if form_data.tags:
        await Tags.set_resource_tags('task', task.id, form_data.tags, folder.user_id, db=db)
    await publish_event(
        request,
        EVENTS.TASK_CREATED,
        actor=user,
        subject_id=task.id,
        data={'title': task.title, 'folder_id': task.folder_id, 'number': task.number},
    )
    await notify_assignee(task, user.id)
    await notify_task_change(task, user.id, db)
    [response] = await task_responses([task], db, user)
    return response


@router.get('/id/{id}', response_model=TaskResponse, dependencies=[Depends(check_tasks_enabled)])
async def get_task_by_id(id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    task = await get_readable_task(id, user, db)
    [response] = await task_responses([task], db, user)
    return response


class TaskTagForm(BaseModel):
    name: str = Field(min_length=1, max_length=64)


class TaskTagColorForm(TaskTagForm):
    # A palette name chosen by the frontend, e.g. 'blue'; the server only stores it.
    color: str = Field(min_length=1, max_length=32, pattern=r'^[a-z][a-z0-9-]*$')


async def get_tag_owner(task: TaskModel, db: AsyncSession) -> str:
    """Whose tags a task's are: its folder owner's, so every task in a folder shares one set."""
    folder = await Folders.get_folder_by_id(task.folder_id, db=db)
    if folder is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ERROR_MESSAGES.NOT_FOUND)
    return folder.user_id


@router.get('/id/{id}/tags', response_model=list[TagModel], dependencies=[Depends(check_tasks_enabled)])
async def get_task_tags(id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    await get_readable_task(id, user, db)
    return await Tags.get_tags_by_resource('task', id, db=db)


@router.post('/id/{id}/tags', response_model=list[TagModel], dependencies=[Depends(check_tasks_enabled)])
async def add_task_tag(
    id: str,
    form_data: TaskTagForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    task = await get_readable_task(id, user, db, 'write')
    # 'none' is how filters name untagged tasks.
    if get_tag_id(form_data.name) == 'none':
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=ERROR_MESSAGES.DEFAULT('Tag name cannot be "None"')
        )
    await Tags.add_tag_to_resource('task', id, form_data.name, await get_tag_owner(task, db), db=db)
    await notify_task_change(task, user.id, db)
    return await Tags.get_tags_by_resource('task', id, db=db)


@router.delete('/id/{id}/tags', response_model=list[TagModel], dependencies=[Depends(check_tasks_enabled)])
async def remove_task_tag(
    id: str,
    form_data: TaskTagForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    task = await get_readable_task(id, user, db, 'write')
    await Tags.remove_tag_from_resource('task', id, form_data.name, await get_tag_owner(task, db), db=db)
    await notify_task_change(task, user.id, db)
    return await Tags.get_tags_by_resource('task', id, db=db)


@router.patch('/id/{id}/tags', response_model=list[TagModel], dependencies=[Depends(check_tasks_enabled)])
async def update_task_tag_color(
    id: str,
    form_data: TaskTagColorForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    task = await get_readable_task(id, user, db, 'write')
    tags = await Tags.get_tags_by_resources('task', [id], db=db)
    if get_tag_id(form_data.name) not in [tag['id'] for tag in tags.get(id, [])]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
    owner = await get_tag_owner(task, db)
    if not await Tags.update_tag_color_by_name_and_user_id(form_data.name, owner, form_data.color, db=db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
    await notify_task_change(task, user.id, db)
    return await Tags.get_tags_by_resource('task', id, db=db)


@router.post('/id/{id}/update', response_model=TaskResponse, dependencies=[Depends(check_tasks_enabled)])
async def update_task_by_id(
    request: Request,
    id: str,
    form_data: TaskUpdateForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    task = await get_readable_task(id, user, db, 'write')
    changes = form_data.model_dump(include=form_data.model_fields_set)
    if 'title' in changes and changes['title'] is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='A task needs a title')
    if 'status' in changes and changes['status'] is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='A task needs a status')

    folder_id = changes.pop('folder_id', None) or task.folder_id
    folder = await get_writable_folder(folder_id, user, db)
    statuses = task_statuses(folder.meta)
    check_status(statuses, changes.get('status'))
    if changes.get('assignee_id'):
        await check_assignee(folder, changes['assignee_id'], db)

    previous_assignee = task.assignee_id
    if folder_id != task.folder_id:
        if task.user_id != user.id and not await has_folder_move_access(user.id, task.folder_id, folder_id, db=db):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
        # The assignee comes along only if they can edit the new folder too.
        if 'assignee_id' in changes:
            keep = changes['assignee_id'] is not None
        else:
            writers = await folder_user_ids(folder, 'write', db)
            keep = (
                task.assignee_id is not None
                and (writers is None or task.assignee_id in writers)
                and is_verified_user(await Users.get_user_by_id(task.assignee_id, db=db))
            )
        task = await Tasks.move_task(id, user.id, folder_id, statuses, keep, db=db)

    task = await Tasks.update_task(id, user.id, changes, statuses, db=db)
    await publish_event(
        request,
        EVENTS.TASK_UPDATED,
        actor=user,
        subject_id=task.id,
        data={'title': task.title, 'folder_id': task.folder_id, 'number': task.number},
    )
    if task.assignee_id != previous_assignee and task.assignee_id:
        await publish_event(
            request,
            EVENTS.TASK_ASSIGNED,
            actor=user,
            subject_id=task.id,
            data={'title': task.title, 'assignee_id': task.assignee_id},
        )
        await notify_assignee(task, user.id)
    await notify_task_change(task, user.id, db)
    [response] = await task_responses([task], db, user)
    return response


@router.delete('/id/{id}/delete', response_model=bool, dependencies=[Depends(check_tasks_enabled)])
async def delete_task_by_id(
    request: Request, id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    task = await get_readable_task(id, user, db, 'write')
    folder = await Folders.get_folder_by_id(task.folder_id, db=db)
    if user.role != 'admin' and user.id not in {task.user_id, folder.user_id if folder else None}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
    await Tasks.delete_tasks([task.id], db=db)
    await publish_event(
        request,
        EVENTS.TASK_DELETED,
        actor=user,
        subject_id=task.id,
        data={'title': task.title, 'folder_id': task.folder_id},
    )
    readers = await folder_user_ids(folder, 'read', db) if folder else None
    await emit_to_users(
        'events',
        {'data': {'type': 'task:deleted', 'data': {'id': task.id, 'folder_id': task.folder_id}}},
        list(readers if readers is not None else {user.id}),
    )
    return True


@router.get('/id/{id}/history', response_model=list[TaskHistoryResponse], dependencies=[Depends(check_tasks_enabled)])
async def get_task_history(id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    await get_readable_task(id, user, db)
    history = await Tasks.get_history(id, db=db)
    group_ids = {group.id for group in await Groups.get_groups_by_member_id(user.id, db=db, include_inherited=True)}
    folder_ids = set((await db.scalars(accessible_folder_ids(user.id, group_ids, 'read'))).all())
    for row in history:
        if row.field == 'folder_id':
            if row.old_value not in folder_ids:
                row.old_value = row.old_name = None
            if row.new_value not in folder_ids:
                row.new_value = row.new_name = None
    user_ids = list({row.user_id for row in history if row.user_id})
    users = {u.id: u.name for u in await Users.get_users_by_user_ids(user_ids, db=db)}
    return [
        TaskHistoryResponse(
            **row.model_dump(),
            user={'id': row.user_id, 'name': users[row.user_id]} if row.user_id in users else None,
        )
        for row in history
    ]


@router.get('/id/{id}/chats', response_model=list[TaskChatResponse], dependencies=[Depends(check_tasks_enabled)])
async def get_task_chats(
    request: Request, id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    """The chats started from this task that the caller can open, newest first."""
    from open_webui.models.chats import Chats

    await get_readable_task(id, user, db)
    rows = (
        await db.execute(
            select(Chat.id, Chat.title, Chat.user_id, Chat.meta, Chat.folder_id, Chat.updated_at, Chat.created_at)
            .where(Chat.task_id == id, Chat.archived.is_(False))
            .order_by(Chat.updated_at.desc())
        )
    ).all()
    visible = [row for row in rows if await Chats.has_chat_access(row.id, user, db=db, chat=row)]
    owners = {u.id: u.name for u in await Users.get_users_by_user_ids(list({row.user_id for row in visible}), db=db)}
    chats = [
        TaskChatResponse(
            id=row.id,
            title=row.title,
            updated_at=row.updated_at,
            created_at=row.created_at,
            user_id=row.user_id,
            owner_name=owners.get(row.user_id),
        )
        for row in visible
    ]
    return await add_active_state_to_chat_list(request, chats, db=db)
