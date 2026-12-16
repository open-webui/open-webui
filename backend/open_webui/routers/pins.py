from fastapi import APIRouter, Depends, HTTPException, Request
from open_webui.events import EVENTS, publish_event
from open_webui.internal.db import get_async_session
from open_webui.models.groups import Groups
from open_webui.models.pins import PinModel, Pins, ResourceType
from open_webui.routers.artifacts import check_artifacts_enabled, get_artifact_with_access
from open_webui.routers.canvases import check_canvas_enabled, get_canvas_with_access
from open_webui.routers.folders import check_folder_read_access, check_folders_permission
from open_webui.routers.notes import check_notes_access, get_readable_note
from open_webui.utils.auth import get_verified_user
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter()


async def check_resource_enabled(request: Request, resource_type: ResourceType, user, db: AsyncSession):
    if resource_type == 'folder':
        await check_folders_permission(request, user, db=db)
    elif resource_type == 'note':
        await check_notes_access(user, db=db)
    elif resource_type == 'canvas':
        await check_canvas_enabled(user, db)
    elif resource_type == 'artifact':
        await check_artifacts_enabled(user)


# Get Pins


@router.get('/', response_model=list[PinModel])
async def get_pins(
    request: Request,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    """What the user pinned and can still open. Pinned chats come with the chats."""
    resource_types = []
    for resource_type in ('folder', 'note', 'canvas', 'artifact'):
        try:
            await check_resource_enabled(request, resource_type, user, db)
            resource_types.append(resource_type)
        except HTTPException:
            pass

    filter = {}
    if user.role != 'admin':
        groups = await Groups.get_groups_by_member_id(user.id, db=db, include_inherited=True)
        filter = {'user_id': user.id, 'group_ids': [group.id for group in groups]}

    return await Pins.get_pins(user.id, resource_types, filter, db=db)


# Pin


class PinForm(BaseModel):
    resource_type: ResourceType
    resource_id: str


@router.post('/', response_model=bool)
async def pin_resource(
    request: Request,
    form_data: PinForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    resource_type, resource_id = form_data.resource_type, form_data.resource_id
    await check_resource_enabled(request, resource_type, user, db)
    if resource_type == 'folder':
        await check_folder_read_access(request, resource_id, user, db)
    elif resource_type == 'note':
        await get_readable_note(resource_id, user, db)
    elif resource_type == 'canvas':
        await get_canvas_with_access(resource_id, user, 'read', db)
    elif resource_type == 'artifact':
        await get_artifact_with_access(resource_id, user, 'read', db)

    if await Pins.insert_pin(user.id, resource_type, resource_id, db=db) and resource_type == 'note':
        await publish_event(request, EVENTS.NOTE_PINNED, actor=user, subject_id=resource_id, subject_type='note')
    return True


# Unpin


@router.delete('/{resource_type}/{resource_id}', response_model=bool)
async def unpin_resource(
    request: Request,
    resource_type: ResourceType,
    resource_id: str,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    # No access check, so a pin can always be removed.
    if await Pins.delete_pin(user.id, resource_type, resource_id, db=db) and resource_type == 'note':
        await publish_event(request, EVENTS.NOTE_UNPINNED, actor=user, subject_id=resource_id, subject_type='note')
    return True
