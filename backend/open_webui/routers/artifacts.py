import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from open_webui.config import BYPASS_ADMIN_ACCESS_CONTROL
from open_webui.constants import ERROR_MESSAGES
from open_webui.internal.db import get_async_session
from open_webui.models.access_grants import AccessGrants, has_public_write_access_grant
from open_webui.models.artifact_history import ArtifactHistories, ArtifactHistoryResponse
from open_webui.models.artifacts import ArtifactListResponse, ArtifactModel, ArtifactResponse, Artifacts
from open_webui.models.config import Config
from open_webui.models.groups import Groups
from open_webui.models.users import UserModel, UserResponse, Users
from open_webui.socket.main import leave_room_for_users, refresh_artifact_access
from open_webui.utils.access_control import filter_allowed_access_grants, validate_access_grants
from open_webui.utils.access_control.artifacts import has_artifact_access
from open_webui.utils.access_control.folders import has_folder_move_access, has_folder_write_access
from open_webui.utils.artifacts import (
    ArtifactOperationError,
    artifact_response,
    call_artifact_tool,
    can_use_artifacts,
    create_artifact,
    create_artifact_view,
    delete_artifact,
    delete_artifact_version,
    emit_to_artifact,
    get_artifact_page,
    get_artifact_preview,
    set_artifact_preview,
    set_artifact_state,
    set_artifact_version,
    update_artifact,
)
from open_webui.utils.auth import get_verified_user
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger(__name__)

router = APIRouter()


async def check_artifacts_enabled(user=Depends(get_verified_user)):
    if not await can_use_artifacts(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.FEATURE_DISABLED('Artifacts'))


async def get_artifact_with_access(id: str, user: UserModel, permission: str, db: AsyncSession) -> ArtifactModel:
    artifact = await Artifacts.get_artifact_by_id(id, db=db)
    if not artifact:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ERROR_MESSAGES.NOT_FOUND)
    if user.role != 'admin' and not await has_artifact_access(user.id, artifact, permission, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
    return artifact


async def get_list_filter(user, db: AsyncSession) -> dict:
    filter = {}
    if not user.role == 'admin' or not BYPASS_ADMIN_ACCESS_CONTROL:
        groups = await Groups.get_groups_by_member_id(user.id, db=db, include_inherited=True)
        if groups:
            filter['group_ids'] = [group.id for group in groups]
        filter['user_id'] = user.id
    return filter


# The page itself: the token in the address is the sign-in (utils/artifacts.py).


@router.get('/view/{token}/{path:path}')
async def get_artifact_view_file(token: str, path: str):
    return await get_artifact_page(token, path)


# Artifacts


@router.get('/search', response_model=ArtifactListResponse, dependencies=[Depends(check_artifacts_enabled)])
async def search_artifacts(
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

    filter = {
        **await get_list_filter(user, db),
        'query': query,
        'folder_id': folder_id,
        'owner_ids': owner_ids,
        'view_option': view_option,
        'permission': permission,
        'order_by': order_by,
        'direction': direction,
    }
    return await Artifacts.search_artifacts(user.id, filter, skip=skip, limit=limit, db=db)


@router.get('/owners', response_model=list[dict], dependencies=[Depends(check_artifacts_enabled)])
async def get_artifact_owners(user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    """Who owns the artifacts the list shows, you first, for its owner filter."""
    owners = await Artifacts.get_owners(await get_list_filter(user, db), db=db)
    return sorted(owners, key=lambda owner: owner['id'] != user.id)


class ArtifactForm(BaseModel):
    title: str
    operations: list[dict]
    tools: list[str] = []
    folder_id: str | None = None
    access_grants: list[dict] | None = None
    commit_message: str | None = None


@router.post('/create', response_model=ArtifactResponse, dependencies=[Depends(check_artifacts_enabled)])
async def create_new_artifact(
    request: Request,
    form_data: ArtifactForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    if not form_data.title.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=ERROR_MESSAGES.DEFAULT('Title is required'))
    if form_data.folder_id is not None and not await has_folder_write_access(user.id, form_data.folder_id, db=db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ERROR_MESSAGES.NOT_FOUND)
    grants = await filter_allowed_access_grants(
        await Config.get('user.permissions'),
        user.id,
        user.role,
        form_data.access_grants,
        resource_type='artifact',
        db=db,
    )
    try:
        artifact = await create_artifact(
            request,
            user,
            form_data.title.strip(),
            form_data.operations,
            form_data.tools,
            folder_id=form_data.folder_id,
            access_grants=grants,
            commit_message=form_data.commit_message,
        )
    except ArtifactOperationError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    return artifact_response(artifact, True)


@router.get('/{id}', response_model=ArtifactResponse, dependencies=[Depends(check_artifacts_enabled)])
async def get_artifact_by_id(id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    artifact = await get_artifact_with_access(id, user, 'read', db)
    write_access = (
        user.role == 'admin'
        or await has_artifact_access(user.id, artifact, 'write', db)
        or has_public_write_access_grant(artifact.access_grants)
    )
    response = artifact_response(artifact, write_access)
    owner = await Users.get_user_by_id(artifact.user_id, db=db)
    response.user = UserResponse(**owner.model_dump()) if owner else None
    return response


class ArtifactUpdateForm(BaseModel):
    expected_version_id: str
    title: str | None = None
    operations: list[dict] | None = None
    tools: list[str] | None = None
    commit_message: str | None = None


@router.post('/{id}/update', response_model=ArtifactResponse, dependencies=[Depends(check_artifacts_enabled)])
async def update_artifact_by_id(
    request: Request,
    id: str,
    form_data: ArtifactUpdateForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    artifact = await get_artifact_with_access(id, user, 'write', db)
    title = form_data.title.strip() if form_data.title is not None else None
    if title == '':
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=ERROR_MESSAGES.DEFAULT('Title is required'))
    try:
        updated = await update_artifact(
            request, user, artifact, **{**form_data.model_dump(exclude={'title'}), 'title': title}
        )
    except ArtifactOperationError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    return artifact_response(updated, True)


class ArtifactFolderIdForm(BaseModel):
    folder_id: str | None = None


@router.post('/{id}/folder', response_model=ArtifactResponse, dependencies=[Depends(check_artifacts_enabled)])
async def update_artifact_folder_id_by_id(
    id: str,
    form_data: ArtifactFolderIdForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    artifact = await get_artifact_with_access(id, user, 'read', db)
    if artifact.user_id != user.id and not await has_folder_move_access(
        user.id, artifact.folder_id, form_data.folder_id, db=db
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
    # None is allowed: it moves the artifact out of any folder.
    if form_data.folder_id is not None and not await has_folder_write_access(user.id, form_data.folder_id, db=db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ERROR_MESSAGES.NOT_FOUND)
    artifact = await Artifacts.update_artifact_folder_id_by_id(id, form_data.folder_id, db=db)
    await refresh_artifact_access(id)
    return artifact_response(artifact, True)


class ArtifactAccessGrantsForm(BaseModel):
    access_grants: list[dict]


@router.post('/{id}/access/update', response_model=ArtifactResponse, dependencies=[Depends(check_artifacts_enabled)])
async def update_artifact_access_by_id(
    id: str,
    form_data: ArtifactAccessGrantsForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    artifact = await get_artifact_with_access(id, user, 'write', db)
    grants = await validate_access_grants(
        await Config.get('user.permissions'), user.id, user.role, form_data.access_grants, resource_type='artifact'
    )
    await AccessGrants.set_access_grants('artifact', id, grants, db=db)
    revoked = await AccessGrants.get_revoked_user_ids_by_resource('artifact', id, artifact.access_grants, db=db)
    artifact = await Artifacts.get_artifact_by_id(id, db=db)
    # Open pages check again what their user may do.
    await emit_to_artifact(id, 'artifact:access:updated', {})
    # Whoever lost access stops hearing about changes.
    revoked.discard(artifact.user_id)
    left = [
        other.id
        for other in await Users.get_users_by_user_ids(list(revoked), db=db)
        if other.role != 'admin' and not await has_artifact_access(other.id, artifact, 'read', db)
    ]
    if left:
        await leave_room_for_users(f'artifact:{id}', left)
    return artifact_response(artifact, True)


@router.delete('/{id}/delete', response_model=bool, dependencies=[Depends(check_artifacts_enabled)])
async def delete_artifact_by_id(
    id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    artifact = await get_artifact_with_access(id, user, 'write', db)
    if user.role != 'admin' and artifact.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
    await delete_artifact(artifact)
    return True


# What an open page uses


class ArtifactViewForm(BaseModel):
    origin: str
    version_id: str | None = None


@router.post('/{id}/view', response_model=dict, dependencies=[Depends(check_artifacts_enabled)])
async def view_artifact(
    id: str,
    form_data: ArtifactViewForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    artifact = await get_artifact_with_access(id, user, 'read', db)
    return {
        **await create_artifact_view(user, artifact, form_data.version_id, form_data.origin),
        'state': artifact.state or {},
    }


@router.get('/{id}/state', response_model=dict, dependencies=[Depends(check_artifacts_enabled)])
async def get_artifact_state(id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    return (await get_artifact_with_access(id, user, 'read', db)).state or {}


class ArtifactStateForm(BaseModel):
    changes: dict
    client_id: str | None = None


@router.post('/{id}/state/update', response_model=bool, dependencies=[Depends(check_artifacts_enabled)])
async def update_artifact_state(
    id: str,
    form_data: ArtifactStateForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    await get_artifact_with_access(id, user, 'write', db)
    await set_artifact_state(id, form_data.changes, form_data.client_id)
    return True


class ArtifactCallForm(BaseModel):
    name: str
    arguments: dict = {}


@router.post('/{id}/call', dependencies=[Depends(check_artifacts_enabled)])
async def call_tool(
    request: Request,
    id: str,
    form_data: ArtifactCallForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    artifact = await get_artifact_with_access(id, user, 'read', db)
    try:
        return {'result': await call_artifact_tool(request, user, artifact, form_data.name, form_data.arguments)}
    except HTTPException:
        raise
    except Exception as e:
        log.warning('Artifact %s could not call %s: %s', id, form_data.name, e)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e) or type(e).__name__) from e


@router.get('/{id}/preview', dependencies=[Depends(check_artifacts_enabled)])
async def get_preview(id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    return await get_artifact_preview(await get_artifact_with_access(id, user, 'read', db))


@router.post('/{id}/preview', response_model=bool, dependencies=[Depends(check_artifacts_enabled)])
async def set_preview(
    id: str,
    version_id: str = Form(...),
    file: UploadFile = File(...),
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    artifact = await get_artifact_with_access(id, user, 'write', db)
    return await set_artifact_preview(artifact, version_id, await file.read())


# History


@router.get(
    '/{id}/history',
    response_model=list[ArtifactHistoryResponse],
    dependencies=[Depends(check_artifacts_enabled)],
)
async def get_artifact_history(
    id: str, page: int = 1, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    await get_artifact_with_access(id, user, 'read', db)
    return await ArtifactHistories.get_history_by_artifact_id(id, page, db)


@router.get(
    '/{id}/history/{history_id}',
    response_model=ArtifactHistoryResponse,
    dependencies=[Depends(check_artifacts_enabled)],
)
async def get_artifact_history_entry(
    id: str, history_id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    await get_artifact_with_access(id, user, 'read', db)
    entry = await ArtifactHistories.get_history_by_id(id, history_id, db)
    if not entry:
        raise HTTPException(404, 'Version not found')
    author = await Users.get_user_by_id(entry.user_id, db=db)
    entry.user = {'name': author.name} if author else None
    return entry


@router.delete('/{id}/history/{history_id}', response_model=bool, dependencies=[Depends(check_artifacts_enabled)])
async def delete_artifact_history_entry(
    id: str, history_id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    artifact = await get_artifact_with_access(id, user, 'write', db)
    if not await delete_artifact_version(artifact, history_id):
        raise HTTPException(404, 'Version not found')
    return True


class ArtifactVersionUpdateForm(BaseModel):
    version_id: str
    expected_version_id: str


@router.post('/{id}/update/version', response_model=ArtifactResponse, dependencies=[Depends(check_artifacts_enabled)])
async def set_version(
    id: str,
    form_data: ArtifactVersionUpdateForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    artifact = await get_artifact_with_access(id, user, 'write', db)
    return artifact_response(
        await set_artifact_version(artifact, form_data.version_id, form_data.expected_version_id), True
    )
