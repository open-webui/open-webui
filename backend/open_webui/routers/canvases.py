import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from open_webui.config import BYPASS_ADMIN_ACCESS_CONTROL
from open_webui.constants import ERROR_MESSAGES
from open_webui.internal.db import get_async_session
from open_webui.models.access_grants import AccessGrants, has_public_write_access_grant
from open_webui.models.canvases import Canvases, CanvasForm, CanvasListResponse, CanvasModel, CanvasUpdateForm
from open_webui.models.config import Config
from open_webui.models.groups import Groups
from open_webui.models.users import UserModel
from open_webui.socket.main import close_canvas, leave_room_for_users, refresh_canvas_access, sio
from open_webui.utils.access_control import filter_allowed_access_grants, has_permission, validate_access_grants
from open_webui.utils.access_control.canvases import has_canvas_access
from open_webui.utils.access_control.folders import has_folder_move_access, has_folder_write_access
from open_webui.utils.auth import get_verified_user
from open_webui.utils.canvases import read_canvas_data, resolve_refs
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger(__name__)

router = APIRouter()


async def check_canvas_enabled(user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    config = await Config.get_many('canvas.enable', 'user.permissions', db=db)
    if not config.get('canvas.enable'):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.FEATURE_DISABLED('Canvas'))
    if user.role != 'admin' and not await has_permission(
        user.id, 'features.canvas', config.get('user.permissions'), db=db
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.UNAUTHORIZED)


async def get_canvas_with_access(id: str, user: UserModel, permission: str, db: AsyncSession) -> CanvasModel:
    canvas = await Canvases.get_canvas_by_id(id, db=db)
    if not canvas:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ERROR_MESSAGES.NOT_FOUND)
    if user.role != 'admin' and not await has_canvas_access(user.id, canvas, permission, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
    return canvas


@router.get('/search', response_model=CanvasListResponse, dependencies=[Depends(check_canvas_enabled)])
async def search_canvases(
    query: str | None = None,
    view_option: str | None = None,
    permission: str | None = None,
    order_by: str | None = None,
    direction: str | None = None,
    page: int | None = 1,
    folder_id: str | None = None,
    owner_ids: list[str] = Query(default=[]),
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    if len(owner_ids) > 50:
        raise HTTPException(status_code=422, detail='Too many filters')

    limit = None
    skip = None
    if page is not None:
        limit = 60
        skip = (page - 1) * limit

    filter = {}
    if query:
        filter['query'] = query
    if folder_id:
        filter['folder_id'] = folder_id
    if owner_ids:
        filter['owner_ids'] = owner_ids
    if view_option:
        filter['view_option'] = view_option
    if permission:
        filter['permission'] = permission
    if order_by:
        filter['order_by'] = order_by
    if direction:
        filter['direction'] = direction

    if not user.role == 'admin' or not BYPASS_ADMIN_ACCESS_CONTROL:
        groups = await Groups.get_groups_by_member_id(user.id, db=db, include_inherited=True)
        if groups:
            filter['group_ids'] = [group.id for group in groups]

        filter['user_id'] = user.id

    result = await Canvases.search_canvases(user.id, filter, skip=skip, limit=limit, db=db)
    # A list shows titles, owners and a small preview; the elements come with the canvas itself.
    for canvas in result.items:
        canvas.data = {'preview': (canvas.data or {}).get('preview')}
    return result


@router.get('/owners', response_model=list[dict], dependencies=[Depends(check_canvas_enabled)])
async def get_canvas_owners(user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    """Who owns the canvases the list shows, you first, for its owner filter."""
    filter = {}
    if not user.role == 'admin' or not BYPASS_ADMIN_ACCESS_CONTROL:
        groups = await Groups.get_groups_by_member_id(user.id, db=db, include_inherited=True)
        if groups:
            filter['group_ids'] = [group.id for group in groups]

        filter['user_id'] = user.id

    owners = await Canvases.get_owners(filter, db=db)
    return sorted(owners, key=lambda owner: owner['id'] != user.id)


@router.post('/create', response_model=CanvasModel, dependencies=[Depends(check_canvas_enabled)])
async def create_canvas(
    form_data: CanvasForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    if form_data.folder_id is not None and not await has_folder_write_access(user.id, form_data.folder_id, db=db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ERROR_MESSAGES.NOT_FOUND)
    form_data.access_grants = await filter_allowed_access_grants(
        await Config.get('user.permissions'), user.id, user.role, form_data.access_grants, resource_type='canvas', db=db
    )
    return await Canvases.insert_new_canvas(user.id, form_data, db=db)


class CanvasResponse(CanvasModel):
    write_access: bool = False


@router.get('/{id}', response_model=CanvasResponse, dependencies=[Depends(check_canvas_enabled)])
async def get_canvas_by_id(id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    canvas = await get_canvas_with_access(id, user, 'read', db)
    write_access = (
        user.role == 'admin'
        or await has_canvas_access(user.id, canvas, 'write', db)
        or has_public_write_access_grant(canvas.access_grants)
    )
    return CanvasResponse(**canvas.model_dump(), write_access=write_access)


@router.get('/{id}/refs', response_model=dict, dependencies=[Depends(check_canvas_enabled)])
async def get_canvas_refs(id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    """The live state of the tasks, notes, chats and people the canvas points at, as this user may see them."""
    canvas = await get_canvas_with_access(id, user, 'read', db)
    return await resolve_refs((await read_canvas_data(canvas))['nodes'], user)


@router.post('/{id}/update', response_model=CanvasModel, dependencies=[Depends(check_canvas_enabled)])
async def update_canvas_by_id(
    id: str,
    form_data: CanvasUpdateForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    # Elements change through the live document; this renames the canvas.
    await get_canvas_with_access(id, user, 'write', db)
    if not form_data.title or not form_data.title.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=ERROR_MESSAGES.DEFAULT('Title is required'))
    return await Canvases.update_canvas_by_id(id, title=form_data.title.strip(), db=db)


class CanvasFolderIdForm(BaseModel):
    folder_id: str | None = None


@router.post('/{id}/folder', response_model=CanvasModel, dependencies=[Depends(check_canvas_enabled)])
async def update_canvas_folder_id_by_id(
    id: str,
    form_data: CanvasFolderIdForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    canvas = await get_canvas_with_access(id, user, 'read', db)
    if canvas.user_id != user.id and not await has_folder_move_access(
        user.id, canvas.folder_id, form_data.folder_id, db=db
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
    # None is allowed: it moves the canvas out of any folder.
    if form_data.folder_id is not None and not await has_folder_write_access(user.id, form_data.folder_id, db=db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ERROR_MESSAGES.NOT_FOUND)
    canvas = await Canvases.update_canvas_folder_id_by_id(id, form_data.folder_id, db=db)
    await refresh_canvas_access(id)
    return canvas


class CanvasAccessGrantsForm(BaseModel):
    access_grants: list[dict]


@router.post('/{id}/access/update', response_model=CanvasModel, dependencies=[Depends(check_canvas_enabled)])
async def update_canvas_access_by_id(
    id: str,
    form_data: CanvasAccessGrantsForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    canvas = await get_canvas_with_access(id, user, 'write', db)
    grants = await validate_access_grants(
        await Config.get('user.permissions'), user.id, user.role, form_data.access_grants, resource_type='canvas'
    )
    await AccessGrants.set_access_grants('canvas', id, grants, db=db)
    revoked = await AccessGrants.get_revoked_user_ids_by_resource('canvas', id, canvas.access_grants, db=db)
    canvas = await Canvases.get_canvas_by_id(id, db=db)
    # Open boards check again what their user may do.
    await sio.emit('events', {'data': {'type': 'canvas:access:updated', 'data': {'id': id}}}, room=f'doc_canvas:{id}')
    # Whoever lost access leaves the open canvas.
    revoked.discard(canvas.user_id)
    from open_webui.models.users import Users

    left = [
        other.id
        for other in await Users.get_users_by_user_ids(list(revoked), db=db)
        if other.role != 'admin' and not await has_canvas_access(other.id, canvas, 'read', db)
    ]
    if left:
        await leave_room_for_users(f'doc_canvas:{id}', left)
    return canvas


@router.delete('/{id}/delete', response_model=bool, dependencies=[Depends(check_canvas_enabled)])
async def delete_canvas_by_id(id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    canvas = await get_canvas_with_access(id, user, 'write', db)
    if user.role != 'admin' and canvas.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
    await Canvases.delete_canvas_by_id(id, db=db)
    await close_canvas(id)
    return True
