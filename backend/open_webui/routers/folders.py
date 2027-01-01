import logging
import mimetypes
import os
import re
import shutil
import uuid
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from open_webui.config import UPLOAD_DIR
from open_webui.constants import ERROR_MESSAGES
from open_webui.events import EVENTS, publish_event
from open_webui.internal.db import get_async_session
from open_webui.models.access_grants import AccessGrants
from open_webui.models.artifacts import Artifacts
from open_webui.models.automations import AutomationResponse, AutomationRuns, Automations, hide_webhook_token
from open_webui.models.canvases import Canvases
from open_webui.models.chat_messages import ChatMessages
from open_webui.models.chats import FOLDER_PRIORITIES, NO_FOLDER_PRIORITY, Chats
from open_webui.models.config import Config
from open_webui.models.chat_views import read_bounded_view
from open_webui.models.folder_views import FolderViewStateForm, FolderViewStates
from open_webui.models.folders import (
    FolderForm,
    FolderModel,
    FolderNameIdResponse,
    Folders,
    FolderUpdateForm,
    folder_status_ids,
)
from open_webui.models.groups import Groups
from open_webui.models.memories import Memories
from open_webui.models.notes import NoteListResponse, Notes, NoteUserResponse
from open_webui.models.pins import delete_resource_pins
from open_webui.models.shared_chats import ChatShareMode
from open_webui.models.tasks import Tasks, task_statuses
from open_webui.models.users import UserResponse, Users
from open_webui.retrieval.vector.async_client import ASYNC_VECTOR_DB_CLIENT
from open_webui.routers.notes import check_notes_access, truncate_note_data
from open_webui.socket.main import close_canvas, close_note
from open_webui.runs import has_active_runs, stop_item_runs
from open_webui.utils.access_control import (
    has_permission,
    validate_access_grants,
)
from open_webui.utils.access_control.files import (
    can_read_all_folder_files,
    get_accessible_folder_files,
    get_owner_accessible_folder_files,
)
from open_webui.utils.artifacts import can_use_artifacts, delete_artifact
from open_webui.utils.auth import get_admin_user, get_verified_user
from open_webui.utils.machines import machine_id_of
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger(__name__)


router = APIRouter()

# Folder list and board views page through a folder's chats this many at a time.
FOLDER_PAGE_SIZE = 50
FolderActivity = Literal['unread', 'generating', 'waiting_for_approval', 'idle']


from open_webui.utils.access_control.folders import has_folder_access as _has_folder_access
from open_webui.utils.access_control.tasks import unassign_tasks_without_access


async def get_folder_unread_counts(user_id: str, db: AsyncSession | None = None) -> dict[str, int]:
    folders = await Folders.get_folders_by_user_id(user_id, db=db)
    parent_by_id = {folder.id: folder.parent_id for folder in folders}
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


async def check_folders_permission(request: Request, user, db=None):
    """Verify the folders feature is enabled and the user has permission."""
    config = await Config.get_many('folders.enable', 'user.permissions')
    if config.get('folders.enable') is False:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )
    if user.role != 'admin' and not await has_permission(
        user.id,
        'features.folders',
        config.get('user.permissions'),
        db=db,
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )


# Get Folders


async def get_shared_folders(user, db: AsyncSession) -> tuple[list[FolderModel], dict[str, str]]:
    """Folders shared with or by the user, with the folders inside them, and the permission on each."""
    groups = await Groups.get_groups_by_member_id(user.id, db=db, include_inherited=True)
    permissions = await Folders.get_shared_folder_ids_for_user(user.id, {group.id for group in groups}, db=db)
    folders = {folder.id: folder for folder in await Folders.get_folders_by_ids(list(permissions), db=db)}

    for folder in list(folders.values()):
        children = await Folders.get_children_folders_by_id_and_user_id(folder.id, folder.user_id, db=db)
        for child in children or []:
            folders.setdefault(child.id, child)
            # A weaker direct grant must not hide inherited write access.
            if permissions.get(child.id) != 'write':
                permissions[child.id] = permissions[folder.id]

    return list(folders.values()), permissions


@router.get('/', response_model=list[FolderNameIdResponse])
async def get_folders(
    request: Request,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    """Get the user's own folders and the ones shared with them."""
    await check_folders_permission(request, user, db=db)

    folders = await Folders.get_folders_by_user_id(user.id, db=db)
    parent_by_id = {folder.id: folder.parent_id for folder in folders}

    def is_in_parent_cycle(folder_id):
        seen_ids = {folder_id}
        current_id = parent_by_id.get(folder_id)
        while current_id and current_id not in seen_ids:
            seen_ids.add(current_id)
            current_id = parent_by_id.get(current_id)
        return current_id == folder_id

    user_group_ids = None
    if user.role != 'admin' and any(folder.data and 'files' in folder.data for folder in folders):
        user_group_ids = {
            group.id for group in await Groups.get_groups_by_member_id(user.id, db=db, include_inherited=True)
        }

    # Verify folder data integrity
    folder_list = []
    for folder in folders:
        # A missing or looping parent hides the folder from the tree, so put it back at the root
        if folder.parent_id and (folder.parent_id not in parent_by_id or is_in_parent_cycle(folder.id)):
            parent_by_id[folder.id] = None
            folder = await Folders.update_folder_parent_id_by_id_and_user_id(folder.id, user.id, None, db=db)

        if folder.data and 'files' in folder.data:
            accessible_files = await get_accessible_folder_files(
                folder.data['files'], user, db=db, user_group_ids=user_group_ids
            )
            if len(accessible_files) != len(folder.data.get('files', [])):
                folder.data['files'] = accessible_files
                await Folders.update_folder_by_id_and_user_id(
                    folder.id, user.id, FolderUpdateForm(data=folder.data), db=db
                )

        folder_list.append(folder)

    unread_counts = dict.fromkeys(parent_by_id.keys(), 0)
    direct_unread_counts = await Chats.count_unread_by_folder_ids(user.id, list(parent_by_id.keys()), db=db)
    for unread_folder_id, unread_count in direct_unread_counts.items():
        current_id = unread_folder_id
        seen = set()
        while current_id and current_id not in seen:
            seen.add(current_id)
            if current_id in unread_counts:
                unread_counts[current_id] += unread_count
            current_id = parent_by_id.get(current_id)

    shared_folders, permissions = await get_shared_folders(user, db)
    owners = await Users.get_users_by_user_ids([folder.user_id for folder in shared_folders], db=db)
    owner_names = {owner.id: owner.name for owner in owners}
    folder_list += [folder for folder in shared_folders if folder.user_id != user.id]

    parent_by_id = {folder.id: folder.parent_id for folder in folder_list}
    chat_updated_at = await Chats.get_latest_updated_at_by_folder_ids(
        [folder.id for folder in folder_list if folder.id not in permissions], user_id=user.id, db=db
    )
    chat_updated_at.update(
        await Chats.get_latest_updated_at_by_folder_ids(
            [folder.id for folder in folder_list if folder.id in permissions], db=db
        )
    )
    latest_updated_at = {folder.id: max(folder.updated_at, chat_updated_at.get(folder.id, 0)) for folder in folder_list}
    for folder in folder_list:
        updated_at = latest_updated_at[folder.id]
        current_id = folder.parent_id
        while current_id in latest_updated_at and updated_at > latest_updated_at[current_id]:
            latest_updated_at[current_id] = updated_at
            current_id = parent_by_id.get(current_id)

    return [
        FolderNameIdResponse(
            **folder.model_dump(exclude={'updated_at'}),
            updated_at=latest_updated_at[folder.id],
            machine_id=machine_id_of(folder.data or {}),
            directory=(folder.data or {}).get('working_directory'),
            unread_count=unread_counts.get(folder.id, 0),
            owner_name=owner_names.get(folder.user_id, 'Unknown') if folder.id in permissions else None,
            write_access=folder.user_id == user.id or permissions[folder.id] == 'write',
        )
        for folder in folder_list
    ]


# Folders to continue in: a chat running or waiting, or tabs left open.


class ActiveFolderResponse(BaseModel):
    id: str
    name: str
    machine_id: str | None = None
    directory: str | None = None
    waiting: bool = False
    running: bool = False
    terminals: int = 0
    ports: list[int] = []
    tabs: list[str] = []
    updated_at: int = 0


@router.get('/active', response_model=list[ActiveFolderResponse])
async def get_active_folders(
    request: Request,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    await check_folders_permission(request, user, db=db)
    folders = {folder.id: folder for folder in await Folders.get_folders_by_user_id(user.id, db=db)}
    shared_folders, _ = await get_shared_folders(user, db)
    for folder in shared_folders:
        folders.setdefault(folder.id, folder)
    folder_ids = list(folders)
    in_progress_chats = await Chats.get_in_progress_chats(user.id, folder_ids, db=db)
    views = await FolderViewStates.get_by_folder_ids(user.id, folder_ids, db)

    active = {
        folder.id: ActiveFolderResponse(
            id=folder.id,
            name=folder.name,
            machine_id=machine_id_of(folder.data or {}),
            directory=(folder.data or {}).get('working_directory'),
        )
        for folder in folders.values()
    }
    for chat_id, (folder_id, waiting, updated_at) in in_progress_chats.items():
        if waiting:
            active[folder_id].waiting = True
        elif await has_active_runs(request.app.state.redis, chat_id):
            active[folder_id].running = True
        else:
            continue
        active[folder_id].updated_at = max(active[folder_id].updated_at, updated_at)
    for folder_id, view in views.items():
        # These are tabs left open; whether the machine still runs them is not asked.
        tabs = ((view.state or {}).get('panels') or {}).get('tabs') or []
        # The main chat tab is the folder page itself.
        if not any(
            tab.get('id') != 'main-chat' and tab.get('kind') in ('chat', 'file', 'terminal', 'browser', 'desktop')
            for tab in tabs
        ):
            continue
        active[folder_id].tabs = [
            tab['label']
            for tab in tabs
            if tab.get('id') != 'main-chat' and tab.get('kind') in ('chat', 'file') and tab.get('label')
        ][:2]
        active[folder_id].terminals = sum(tab.get('kind') == 'terminal' for tab in tabs)
        active[folder_id].ports = sorted(
            {
                int(match[1])
                for tab in tabs
                if tab.get('kind') == 'browser'
                # The label becomes the page's title, so the port is read from the address.
                and (
                    match := re.match(
                        r'https?://(?:localhost|127\.0\.0\.1):(\d{1,5})(?:[/?#]|$)', tab.get('path') or ''
                    )
                )
            }
        )
        active[folder_id].updated_at = max(active[folder_id].updated_at, view.updated_at)

    results = [folder for folder in active.values() if folder.updated_at]
    results.sort(
        key=lambda folder: (
            folder.waiting,
            folder.running,
            folder.updated_at,
        ),
        reverse=True,
    )
    return results[:3]


# Create Folder


@router.post('/')
async def create_folder(
    request: Request,
    form_data: FolderForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    await check_folders_permission(request, user, db=db)
    folder = await Folders.get_folder_by_parent_id_and_user_id_and_name(
        form_data.parent_id, user.id, form_data.name, db=db
    )

    if folder:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=ERROR_MESSAGES.DEFAULT('Folder already exists'),
        )

    if (
        form_data.data
        and 'files' in form_data.data
        and not await can_read_all_folder_files(form_data.data['files'], user, db=db)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )

    # Check if creating a subfolder in a shared folder
    if form_data.parent_id:
        parent = await Folders.get_folder_by_id(form_data.parent_id, db=db)
        if parent and parent.user_id != user.id:
            # Creating subfolder in someone else's shared folder
            if user.role != 'admin' and not await _has_folder_access(user.id, parent, 'write', db):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
                )
            if user.role != 'admin' and (form_data.data or {}).get('share_mode') is not None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
                )
            if form_data.data and 'files' in form_data.data:
                owner = await Users.get_user_by_id(parent.user_id, db=db)
                if not owner:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=ERROR_MESSAGES.NOT_FOUND,
                    )
                if not await can_read_all_folder_files(form_data.data['files'], owner, db=db):
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
                    )
            # Create as the folder owner's subfolder (keep tree consistent)
            try:
                folder = await Folders.insert_new_folder(parent.user_id, form_data, form_data.parent_id, db=db)
                await publish_event(
                    request,
                    EVENTS.FOLDER_CREATED,
                    actor=user,
                    subject_id=folder.id,
                    data={'name': folder.name, 'parent_id': folder.parent_id, 'owner_id': folder.user_id},
                )
                return folder
            except Exception as e:
                log.exception(e)
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=ERROR_MESSAGES.DEFAULT('Error creating folder'),
                )

    try:
        folder = await Folders.insert_new_folder(user.id, form_data, form_data.parent_id, db=db)
        await publish_event(
            request,
            EVENTS.FOLDER_CREATED,
            actor=user,
            subject_id=folder.id,
            data={'name': folder.name, 'parent_id': folder.parent_id, 'owner_id': folder.user_id},
        )
        return folder
    except Exception as e:
        log.exception(e)
        log.error('Error creating folder')
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=ERROR_MESSAGES.DEFAULT('Error creating folder'),
        )


# Get Folders By Id


class FolderResponse(FolderModel):
    access_grants: list[dict] = []
    write_access: bool = False


@router.get('/{id}', response_model=FolderResponse)
async def get_folder_by_id(
    request: Request, id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    await check_folders_permission(request, user, db=db)
    folder = await Folders.get_folder_by_id_and_user_id(id, user.id, db=db)
    if folder:
        # List only the knowledge the folder's chats still use.
        if folder.data and 'files' in folder.data:
            folder.data['files'] = await get_owner_accessible_folder_files(folder, db=db)
        grants = await AccessGrants.get_grants_by_resource('folder', id, db=db)
        return FolderResponse(
            **folder.model_dump(),
            access_grants=[g.model_dump() for g in grants],
            write_access=True,
        )

    # Check shared access
    folder = await Folders.get_folder_by_id(id, db=db)
    if folder and (user.role == 'admin' or await _has_folder_access(user.id, folder, 'read', db)):
        if folder.data and 'files' in folder.data:
            folder.data['files'] = await get_owner_accessible_folder_files(folder, db=db)
        grants = await AccessGrants.get_grants_by_resource('folder', id, db=db)
        return FolderResponse(
            **folder.model_dump(),
            access_grants=[g.model_dump() for g in grants],
            write_access=user.role == 'admin' or await _has_folder_access(user.id, folder, 'write', db),
        )

    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=ERROR_MESSAGES.NOT_FOUND,
    )


# Update Folder Name By Id


@router.post('/{id}/update')
async def update_folder_name_by_id(
    request: Request,
    id: str,
    form_data: FolderUpdateForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    await check_folders_permission(request, user, db=db)
    folder = await Folders.get_folder_by_id_and_user_id(id, user.id, db=db)
    if not folder:
        # Check shared write access
        folder = await Folders.get_folder_by_id(id, db=db)
        if not folder or (user.role != 'admin' and not await _has_folder_access(user.id, folder, 'write', db)):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=ERROR_MESSAGES.NOT_FOUND,
            )

    if folder:
        if (
            user.role != 'admin'
            and user.id != folder.user_id
            and form_data.data
            and 'share_mode' in form_data.data
            and form_data.data['share_mode'] != (folder.data or {}).get('share_mode')
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
            )

        if form_data.name is not None:
            # Check if folder with same name exists
            existing_folder = await Folders.get_folder_by_parent_id_and_user_id_and_name(
                folder.parent_id, folder.user_id, form_data.name, db=db
            )
            if existing_folder and existing_folder.id != id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=ERROR_MESSAGES.DEFAULT('Folder already exists'),
                )

        if form_data.data and 'files' in form_data.data:
            owner = user if folder.user_id == user.id else await Users.get_user_by_id(folder.user_id, db=db)
            if not owner:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=ERROR_MESSAGES.NOT_FOUND,
                )
            if not await can_read_all_folder_files(form_data.data['files'], owner, db=db):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
                )

            # Editors send back the owner's existing entries, so only new ones are checked against the editor.
            existing_files = (folder.data or {}).get('files') or []
            added_files = [entry for entry in form_data.data['files'] or [] if entry not in existing_files]
            if not await can_read_all_folder_files(added_files, user, db=db):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
                )

        try:
            old_statuses = task_statuses(folder.meta)
            folder = await Folders.update_folder_by_id_and_user_id(id, folder.user_id, form_data, db=db)
            if form_data.meta and 'statuses' in form_data.meta:
                # Tasks on a removed status move to the nearest one left.
                await Tasks.remap_statuses(id, old_statuses, task_statuses(folder.meta), db=db)
            await publish_event(
                request,
                EVENTS.FOLDER_UPDATED,
                actor=user,
                subject_id=id,
                data={'name': folder.name},
            )
            return folder
        except Exception as e:
            log.exception(e)
            log.error(f'Error updating folder: {id}')
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=ERROR_MESSAGES.DEFAULT('Error updating folder'),
            )


# Update Folder Parent Id By Id


class FolderParentIdForm(BaseModel):
    parent_id: Optional[str] = None


@router.post('/{id}/update/parent')
async def update_folder_parent_id_by_id(
    request: Request,
    id: str,
    form_data: FolderParentIdForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    await check_folders_permission(request, user, db=db)
    folder = await Folders.get_folder_by_id_and_user_id(id, user.id, db=db)
    if folder:
        existing_folder = await Folders.get_folder_by_parent_id_and_user_id_and_name(
            form_data.parent_id, user.id, folder.name, db=db
        )

        if existing_folder and existing_folder.id != id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=ERROR_MESSAGES.DEFAULT('Folder already exists'),
            )

        if form_data.parent_id and not await Folders.get_folder_by_id_and_user_id(form_data.parent_id, user.id, db=db):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
            )

        if form_data.parent_id and form_data.parent_id in await Folders.get_folder_ids_by_id_and_user_id_in_subtree(
            id, user.id, db=db
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=ERROR_MESSAGES.DEFAULT('Cannot move a folder into itself or one of its subfolders'),
            )

        try:
            folder = await Folders.update_folder_parent_id_by_id_and_user_id(id, user.id, form_data.parent_id, db=db)
            # A new parent can change who inherits access.
            await unassign_tasks_without_access(
                await Folders.get_folder_ids_by_id_and_user_id_in_subtree(id, user.id, db=db), db
            )
            await publish_event(
                request,
                EVENTS.FOLDER_PARENT_UPDATED,
                actor=user,
                subject_id=id,
                data={'parent_id': form_data.parent_id},
            )
            return folder
        except Exception as e:
            log.exception(e)
            log.error(f'Error updating folder: {id}')
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=ERROR_MESSAGES.DEFAULT('Error updating folder'),
            )
    else:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )


# Update Folder Is Expanded By Id


class FolderIsExpandedForm(BaseModel):
    is_expanded: bool


@router.post('/{id}/update/expanded')
async def update_folder_is_expanded_by_id(
    request: Request,
    id: str,
    form_data: FolderIsExpandedForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    await check_folders_permission(request, user, db=db)
    folder = await Folders.get_folder_by_id_and_user_id(id, user.id, db=db)
    if not folder:
        folder = await Folders.get_folder_by_id(id, db=db)
        if folder and (user.role == 'admin' or await _has_folder_access(user.id, folder, 'read', db)):
            return folder

    if folder:
        try:
            folder = await Folders.update_folder_is_expanded_by_id_and_user_id(
                id, user.id, form_data.is_expanded, db=db
            )
            return folder
        except Exception as e:
            log.exception(e)
            log.error(f'Error updating folder: {id}')
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=ERROR_MESSAGES.DEFAULT('Error updating folder'),
            )
    else:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )


# Update Folder Access By Id


class FolderAccessGrantsForm(BaseModel):
    access_grants: list[dict]
    share_mode: ChatShareMode = None


@router.post('/{id}/access/update')
async def update_folder_access_by_id(
    request: Request,
    id: str,
    form_data: FolderAccessGrantsForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    await check_folders_permission(request, user, db=db)
    folder = await Folders.get_folder_by_id(id, db=db)
    if not folder:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )

    # Editing folder contents does not grant permission to manage sharing.
    if user.role != 'admin' and user.id != folder.user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )

    form_data.access_grants = await validate_access_grants(
        await Config.get('user.permissions'),
        user.id,
        user.role,
        form_data.access_grants,
        resource_type='folder',
        db=db,
    )

    await AccessGrants.set_access_grants('folder', id, form_data.access_grants, db=db)
    if 'share_mode' in form_data.model_fields_set:
        folder = await Folders.update_folder_by_id_and_user_id(
            id, folder.user_id, FolderUpdateForm(data={'share_mode': form_data.share_mode}), db=db
        )

    await unassign_tasks_without_access(
        await Folders.get_folder_ids_by_id_and_user_id_in_subtree(id, folder.user_id, db=db), db
    )
    grants = await AccessGrants.get_grants_by_resource('folder', id, db=db)
    await publish_event(
        request,
        EVENTS.FOLDER_ACCESS_UPDATED,
        actor=user,
        subject_id=id,
        data={'grant_count': len(grants)},
    )
    return {
        **folder.model_dump(),
        'access_grants': [g.model_dump() for g in grants],
    }


# Get Shared Folder Chats


@router.get('/{id}/shared/chats')
async def get_shared_folder_chats(
    request: Request,
    id: str,
    page: int | None = Query(None, ge=1),
    sort_by: str = Query('unread_updated_at'),
    sort_dir: str = Query('desc'),
    workspace: bool = False,
    search: str = Query('', max_length=256),
    tag_ids: list[str] = Query(default=[]),
    user_ids: list[str] = Query(default=[]),
    # `status` is taken by fastapi's status module here, hence the alias.
    status_filter: list[str] = Query(default=[], alias='status'),
    priority_filter: list[str] = Query(default=[], alias='priority'),
    activity: FolderActivity | None = None,
    updated_at_gte: int | None = Query(None, ge=0),
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    """Get chats within a shared folder. Returns readonly flag based on permission."""
    await check_folders_permission(request, user, db=db)
    folder = await Folders.get_folder_by_id(id, db=db)
    if not folder:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )

    is_owner = user.id == folder.user_id
    is_admin = user.role == 'admin'
    has_write = is_owner or is_admin or await _has_folder_access(user.id, folder, 'write', db)
    has_read = has_write or await _has_folder_access(user.id, folder, 'read', db)

    if not has_read:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )

    limit = FOLDER_PAGE_SIZE if workspace else 10
    skip = (page - 1) * limit if page is not None else 0
    if workspace:
        if sort_by not in ('title', 'updated_at', 'unread_updated_at', 'priority') or sort_dir not in ('asc', 'desc'):
            raise HTTPException(status_code=422, detail='Invalid sort')
        if len(tag_ids) > 50 or len(user_ids) > 50:
            raise HTTPException(status_code=422, detail='Too many filters')
        statuses = folder_status_ids(folder.meta)
        # 'none' (or the older 'not_started') filters for chats without a status.
        if any(value not in (*statuses, 'none', 'not_started') for value in status_filter):
            raise HTTPException(status_code=422, detail='Invalid status')
        if any(value not in (*FOLDER_PRIORITIES, NO_FOLDER_PRIORITY) for value in priority_filter):
            raise HTTPException(status_code=422, detail='Invalid priority')
        chats, total = await Chats.get_folder_chat_page(
            id,
            user.id,
            skip=skip,
            limit=limit,
            search=search.strip(),
            tag_ids=tag_ids,
            status_ids=status_filter,
            valid_status_ids=statuses,
            priority_ids=priority_filter,
            user_ids=user_ids,
            activity=activity,
            updated_at_gte=updated_at_gte,
            sort_by=sort_by,
            sort_dir=sort_dir,
            redis=request.app.state.redis,
            db=db,
        )
    else:
        chats = await Chats.get_all_chats_by_folder_id(
            id,
            skip=skip,
            limit=limit if page is not None else 60,
            sort_by=sort_by,
            sort_dir=sort_dir,
            unread_for_user_id=user.id,
            db=db,
        )
        total = await Chats.count_all_chats_by_folder_id(id, db=db) if page is not None else len(chats)
    participant_ids = await Chats.get_participant_ids_by_chat_ids([chat['id'] for chat in chats], db=db)
    user_ids = {chat['user_id'] for chat in chats}
    user_ids.update(uid for ids in participant_ids.values() for uid in ids)
    users = await Users.get_users_by_user_ids(list(user_ids), db=db) if user_ids else []
    names = {u.id: u.name for u in users}
    in_progress_chats = await ChatMessages.get_in_progress_chats([chat['id'] for chat in chats], db=db)
    for chat in chats:
        uid = chat['user_id']
        chat['owner_name'] = names.get(uid, 'Unknown')
        chat['participants'] = sorted(
            [{'id': author_id, 'name': names.get(author_id)} for author_id in participant_ids[chat['id']]],
            key=lambda author: (
                author['id'] != uid,
                not bool(author['name']),
                (author['name'] or '').casefold(),
                author['id'],
            ),
        )
        chat['pending_approval'] = in_progress_chats.get(chat['id'], False)
        if chat['user_id'] != user.id:
            chat['last_read_at'] = chat['updated_at']
        chat['active'] = chat['id'] in in_progress_chats and await has_active_runs(request.app.state.redis, chat['id'])

    response = {
        'chats': [{**chat, 'readonly': chat['user_id'] != user.id} for chat in chats],
        'folder_permission': 'write' if has_write else 'read',
    }
    if page is not None:
        response.update({'total': total, 'has_more': skip + limit < total})
    return response


@router.post('/{id}/read')
async def mark_folder_chats_read_by_id(
    request: Request,
    id: str,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    await check_folders_permission(request, user, db=db)
    folder = await Folders.get_folder_by_id(id, db=db)
    if not folder:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )

    is_owner = user.id == folder.user_id
    is_admin = user.role == 'admin'
    if not (is_owner or is_admin or await _has_folder_access(user.id, folder, 'read', db)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )

    folder_ids = (
        await Folders.get_folder_ids_by_id_and_user_id_in_subtree(id, folder.user_id, db=db)
        if is_owner or is_admin
        else [id]
    )
    updated_count = await Chats.mark_chats_read_by_folder_ids(user.id, folder_ids, db=db)

    return {
        'folder_id': id,
        'folder_ids': folder_ids,
        'updated_count': updated_count,
        'folder_unread_counts': await get_folder_unread_counts(user.id, db=db),
    }


async def check_folder_read_access(request: Request, id: str, user, db: AsyncSession) -> FolderModel:
    """Return the folder if the user may read it (owner, admin or shared), else raise."""
    await check_folders_permission(request, user, db=db)
    folder = await Folders.get_folder_by_id(id, db=db)
    if not folder:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )
    if user.role != 'admin' and folder.user_id != user.id and not await _has_folder_access(user.id, folder, 'read', db):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )
    return folder


# A view is private to its authenticated viewer, even for shared folders.
@router.get('/{id}/view')
async def get_folder_view(
    request: Request, id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    await check_folder_read_access(request, id, user, db)
    return await FolderViewStates.get(user.id, id, db)


async def bounded_folder_view(request: Request):
    body = await read_bounded_view(request)
    try:
        return FolderViewStateForm.model_validate_json(body)
    except ValueError:
        raise HTTPException(status_code=422, detail='Invalid folder view')


@router.post('/{id}/view')
async def update_folder_view(
    request: Request,
    id: str,
    user=Depends(get_verified_user),
    form: FolderViewStateForm = Depends(bounded_folder_view),
    db: AsyncSession = Depends(get_async_session),
):
    await check_folder_read_access(request, id, user, db)
    saved = await FolderViewStates.save(user.id, id, form.state.model_dump(exclude_unset=True), form.revision, db)
    if not saved:
        return JSONResponse(await FolderViewStates.get(user.id, id, db), status_code=409)
    return saved


@router.get('/{id}/automations')
async def get_folder_automations(
    request: Request, id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    """The folder's automations, whoever made them. Only creators edit; folder editors, and anyone
    an automation is shared with for editing, may rename, reschedule, pause and run it."""
    folder = await check_folder_read_access(request, id, user, db)
    automations = await Automations.get_by_folder(id, db=db)
    if not automations:
        return []
    latest = await AutomationRuns.get_latest_batch([item.id for item in automations], db=db)
    users = await Users.get_users_by_user_ids(list({a.user_id for a in automations}), db=db)
    creators = {u.id: u.name for u in users}
    archived_creator_ids = {u.id for u in users if u.archived_at}
    has_write = (
        user.role == 'admin' or folder.user_id == user.id or await _has_folder_access(user.id, folder, 'write', db)
    )
    shared_write = (
        set()
        if has_write
        else await AccessGrants.get_accessible_resource_ids(
            user_id=user.id,
            resource_type='automation',
            resource_ids=[item.id for item in automations],
            permission='write',
            db=db,
        )
    )
    return [
        {
            **AutomationResponse(
                **{
                    **item.model_dump(),
                    'data': item.data if item.user_id == user.id else hide_webhook_token(item.data),
                    'is_active': item.is_active and item.user_id not in archived_creator_ids,
                },
                last_run=latest.get(item.id),
            ).model_dump(),
            'user_name': creators.get(item.user_id) or 'Unknown',
            'can_edit': item.user_id == user.id,
            'can_manage': item.user_id not in archived_creator_ids
            and (item.user_id == user.id or has_write or item.id in shared_write),
        }
        for item in automations
    ]


class FolderNoteResponse(NoteUserResponse):
    write_access: bool = False


class FolderNoteListResponse(NoteListResponse):
    items: list[FolderNoteResponse]


@router.get('/{id}/notes', response_model=FolderNoteListResponse)
async def get_folder_notes(
    request: Request,
    id: str,
    page: int = Query(1, ge=1),
    query: Optional[str] = Query(None, max_length=256),
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    """The folder's notes, whoever made them. Anyone who can read the folder can read its notes."""
    folder = await check_folder_read_access(request, id, user, db)
    await check_notes_access(user, db=db)
    result = await Notes.search_notes(
        user.id,
        {'folder_id': id, **({'query': query} if query else {})},
        skip=(page - 1) * FOLDER_PAGE_SIZE,
        limit=FOLDER_PAGE_SIZE,
        db=db,
    )
    has_write = (
        user.role == 'admin' or folder.user_id == user.id or await _has_folder_access(user.id, folder, 'write', db)
    )
    shared_write = (
        set()
        if has_write
        else await AccessGrants.get_accessible_resource_ids(
            user_id=user.id,
            resource_type='note',
            resource_ids=[note.id for note in result.items],
            permission='write',
            db=db,
        )
    )
    return FolderNoteListResponse(
        items=[
            FolderNoteResponse(
                **{
                    **note.model_dump(),
                    'data': truncate_note_data(note.data),
                    'write_access': has_write or note.user_id == user.id or note.id in shared_write,
                }
            )
            for note in result.items
        ],
        total=result.total,
    )


class FolderLibraryItem(BaseModel):
    type: Literal['note', 'canvas', 'artifact']
    id: str
    user_id: str
    title: str
    data: dict | None = None
    meta: dict | None = None
    folder_id: str | None = None
    tags: list = []
    user: UserResponse | None = None
    write_access: bool = False
    created_at: int
    updated_at: int


class FolderLibraryResponse(BaseModel):
    items: list[FolderLibraryItem]
    total: int


@router.get('/{id}/library', response_model=FolderLibraryResponse)
async def get_folder_library(
    request: Request,
    id: str,
    limit: int = Query(FOLDER_PAGE_SIZE, ge=1),
    query: Optional[str] = Query(None, max_length=256),
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    """The folder's notes, canvases and artifacts in one list, last changed first, whoever made them."""
    folder = await check_folder_read_access(request, id, user, db)
    config = await Config.get_many('notes.enable', 'canvas.enable', 'user.permissions')
    permissions = config.get('user.permissions')
    filter = {'folder_id': id, **({'query': query} if query else {})}

    # The first `limit` of each type hold the first `limit` of all of them.
    results = {}
    if config.get('notes.enable') and (
        user.role == 'admin' or await has_permission(user.id, 'features.notes', permissions, db=db)
    ):
        results['note'] = await Notes.search_notes(user.id, filter, limit=limit, db=db)
    if config.get('canvas.enable') and (
        user.role == 'admin' or await has_permission(user.id, 'features.canvas', permissions, db=db)
    ):
        results['canvas'] = await Canvases.search_canvases(user.id, filter, limit=limit, db=db)
    if await can_use_artifacts(user):
        results['artifact'] = await Artifacts.search_artifacts(user.id, filter, limit=limit, db=db)

    has_write = (
        user.role == 'admin' or folder.user_id == user.id or await _has_folder_access(user.id, folder, 'write', db)
    )
    items = []
    for type, result in results.items():
        shared_write = (
            set()
            if has_write
            else await AccessGrants.get_accessible_resource_ids(
                user_id=user.id,
                resource_type=type,
                resource_ids=[item.id for item in result.items],
                permission='write',
                db=db,
            )
        )
        items += [
            FolderLibraryItem(
                **{
                    **item.model_dump(),
                    'type': type,
                    # A list shows titles and owners; the contents come with the item itself.
                    'data': truncate_note_data(item.data) if type == 'note' else None,
                    'write_access': has_write or item.user_id == user.id or item.id in shared_write,
                }
            )
            for item in result.items
        ]
    items.sort(key=lambda item: item.updated_at, reverse=True)
    return FolderLibraryResponse(items=items[:limit], total=sum(result.total for result in results.values()))


@router.get('/{id}/users')
async def get_folder_users(
    request: Request, id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    await check_folder_read_access(request, id, user, db)
    counts = await Chats.get_participant_counts_by_folder_id(id, db=db)
    users = await Users.get_users_by_user_ids(list(counts), db=db) if counts else []
    names = {u.id: u.name for u in users}
    return sorted(
        [{'id': user_id, 'name': names.get(user_id) or 'Unknown', 'count': count} for user_id, count in counts.items()],
        key=lambda entry: (entry['id'] != user.id, entry['name'].casefold()),
    )


@router.get('/{id}/tags')
async def get_folder_tags(
    request: Request, id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    await check_folder_read_access(request, id, user, db)
    return await Chats.get_tag_counts_by_folder_id(id, db=db)


class FolderChatStatusForm(BaseModel):
    # null clears the status.
    status: str | None = Field(default=None, min_length=1, max_length=64)


@router.patch('/{id}/chats/{chat_id}/status')
async def update_folder_chat_status(
    request: Request,
    id: str,
    chat_id: str,
    form_data: FolderChatStatusForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    folder = await check_folder_read_access(request, id, user, db)
    if form_data.status is not None and form_data.status not in folder_status_ids(folder.meta):
        raise HTTPException(status_code=422, detail='Invalid status')
    # Folder editors may set status on any chat in the folder; others only on their own.
    has_write = (
        user.role == 'admin' or folder.user_id == user.id or await _has_folder_access(user.id, folder, 'write', db)
    )
    if not await Chats.update_chat_folder_status_by_id(
        chat_id, id, None if has_write else user.id, form_data.status, db=db
    ):
        raise HTTPException(status_code=403, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
    await publish_event(
        request,
        EVENTS.CHAT_UPDATED,
        actor=user,
        subject_id=chat_id,
        data={'folder_id': id, 'folder_status': form_data.status},
    )
    return {'id': chat_id, 'status': form_data.status}


class FolderChatPriorityForm(BaseModel):
    # null clears the priority.
    priority: Literal['urgent', 'high', 'medium', 'low'] | None = None


@router.patch('/{id}/chats/{chat_id}/priority')
async def update_folder_chat_priority(
    request: Request,
    id: str,
    chat_id: str,
    form_data: FolderChatPriorityForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    folder = await check_folder_read_access(request, id, user, db)
    # Folder editors may set priority on any chat in the folder; others only on their own.
    has_write = (
        user.role == 'admin' or folder.user_id == user.id or await _has_folder_access(user.id, folder, 'write', db)
    )
    if not await Chats.update_chat_folder_priority_by_id(
        chat_id, id, None if has_write else user.id, form_data.priority, db=db
    ):
        raise HTTPException(status_code=403, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
    await publish_event(
        request,
        EVENTS.CHAT_UPDATED,
        actor=user,
        subject_id=chat_id,
        data={'folder_id': id, 'folder_priority': form_data.priority},
    )
    return {'id': chat_id, 'priority': form_data.priority}


# Delete Folder By Id


@router.delete('/{id}')
async def delete_folder_by_id(
    request: Request,
    id: str,
    delete_contents: Optional[bool] = True,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    await check_folders_permission(request, user, db=db)
    folder = await Folders.get_folder_by_id_and_user_id(id, user.id, db=db)

    if not folder:
        # Deletion cascades into the owner's data, so only the owner or an admin may delete
        folder = await Folders.get_folder_by_id(id, db=db)
        if not folder:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=ERROR_MESSAGES.NOT_FOUND,
            )
        if user.role != 'admin':
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
            )

    folder_owner_id = folder.user_id

    folder_ids = await Folders.get_folder_ids_by_id_and_user_id_in_subtree(id, folder_owner_id, db=db)
    if delete_contents and await Chats.count_chats_by_folder_ids_and_user_id(folder_ids, folder_owner_id, db=db):
        chat_delete_permission = await has_permission(
            user.id, 'chat.delete', await Config.get('user.permissions'), db=db
        )
        if user.role != 'admin' and not chat_delete_permission:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
            )

    # Tasks live only in folders, so they go with the folder whatever happens to its chats and notes.
    await Tasks.delete_tasks_by_folder_ids(folder_ids, db=db)

    folders = []
    folders.append(folder)
    while folders:
        folder = folders.pop()
        if folder:
            try:
                folder_ids = await Folders.delete_folder_by_id_and_user_id(folder.id, folder_owner_id, db=db)
                await delete_resource_pins('folder', folder_ids, db)
                await FolderViewStates.delete_by_folder_ids(folder_ids, db)
                for memory_user_id, memory_ids in (
                    await Memories.delete_memories_by_folder_ids(folder_ids, db=db)
                ).items():
                    await ASYNC_VECTOR_DB_CLIENT.delete(collection_name=f'user-memory-{memory_user_id}', ids=memory_ids)

                for folder_id in folder_ids:
                    if delete_contents:
                        chat_ids = await Chats.get_chat_ids_by_user_id_and_folder_id(folder_owner_id, folder_id, db=db)
                        for chat_id in list(chat_ids):
                            chat_ids += await Chats.get_internal_chat_ids_by_parent_id(chat_id, folder_owner_id)
                        # Delete first so stopped sub-agents have no chat to report back to.
                        await Chats.delete_chats_by_user_id_and_folder_id(folder_owner_id, folder_id, db=db)
                        for chat_id in chat_ids:
                            await stop_item_runs(request.app.state.redis, chat_id)
                        for note in await Notes.get_notes_by_folder_id_and_user_id(folder_id, folder_owner_id, db=db):
                            await Notes.delete_note_by_id(note.id, db=db)
                            for chat_id in await Chats.get_internal_chat_ids_by_note_id(note.id, db=db):
                                await Chats.delete_chat_by_id(chat_id, db=db)
                            await close_note(note)
                        for canvas in await Canvases.get_canvases_by_folder_id_and_user_id(
                            folder_id, folder_owner_id, db=db
                        ):
                            await Canvases.delete_canvas_by_id(canvas.id, db=db)
                            await close_canvas(canvas.id)
                        for artifact in await Artifacts.get_artifacts_by_folder_id_and_user_id(
                            folder_id, folder_owner_id, db=db
                        ):
                            await delete_artifact(artifact)

                    await Chats.move_chats_by_folder_id(folder_id, None, db=db)
                    await Notes.move_notes_by_folder_id(folder_id, None, db=db)
                    await Canvases.move_canvases_by_folder_id(folder_id, None, db=db)
                    await Artifacts.move_artifacts_by_folder_id(folder_id, None, db=db)

                    # Clean up access grants for this folder
                    await AccessGrants.revoke_all_access('folder', folder_id, db=db)

                await Automations.clear_folder_ids(folder_owner_id, folder_ids, db=db)

                await publish_event(
                    request,
                    EVENTS.FOLDER_DELETED,
                    actor=user,
                    subject_id=id,
                    data={'folder_ids': folder_ids, 'delete_contents': delete_contents},
                )
                return True
            except Exception as e:
                log.exception(e)
                log.error(f'Error deleting folder: {id}')
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=ERROR_MESSAGES.DEFAULT('Error deleting folder'),
                )
            finally:
                # Get all subfolders
                subfolders = await Folders.get_folders_by_parent_id_and_user_id(folder.id, folder_owner_id, db=db)
                folders.extend(subfolders)

    else:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )
