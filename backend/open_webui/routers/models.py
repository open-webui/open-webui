from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import logging
import posixpath
from copy import deepcopy
from pathlib import Path
from typing import Optional
from urllib.parse import unquote

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse, RedirectResponse
from open_webui.config import BYPASS_ADMIN_ACCESS_CONTROL
from open_webui.constants import ERROR_MESSAGES
from open_webui.env import (
    BYPASS_MODEL_ACCESS_CONTROL,
    ENABLE_PROFILE_IMAGE_URL_FORWARDING,
    PROFILE_IMAGE_ALLOWED_MIME_TYPES,
)
from open_webui.events import EVENTS, publish_event
from open_webui.internal.db import get_async_session
from open_webui.models.access_grants import AccessGrants
from open_webui.models.config import Config
from open_webui.models.files import Files
from open_webui.models.groups import Groups
from open_webui.models.model_history import ModelHistories, ModelHistoryModel, ModelHistoryResponse
from open_webui.models.models import (
    ModelAccessListResponse,
    ModelAccessResponse,
    ModelForm,
    ModelListResponse,
    ModelMeta,
    ModelModel,
    ModelParams,
    ModelResponse,
    Models,
)
from open_webui.models.users import UserModel, Users
from open_webui.storage.provider import Storage
from open_webui.utils.access_control import (
    filter_allowed_access_grants,
    has_permission,
    validate_access_grants,
)
from open_webui.utils.access_control.files import has_access_to_file
from open_webui.utils.access_control.notes import has_note_access
from open_webui.utils.auth import get_admin_user, get_verified_user
from open_webui.utils.chat_variables import get_chat_variables_schema
from open_webui.utils.models import get_all_models
from open_webui.utils.validate import BACKGROUND_IMAGE_MAX_BYTES, validate_background_image
from open_webui.utils.voice_avatar import (
    ANIMATION_MAX_BYTES,
    AVATAR_MAX_BYTES,
    validate_voice_animation,
    validate_voice_avatar,
)
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import Headers

log = logging.getLogger(__name__)

router = APIRouter()


def model_response(model):
    return model.model_dump() if model is not None else None


async def _check_model_controls(form, previous, user, request):
    old = previous.params.model_dump().get('model_controls', {}) if previous else {}
    if 'model_controls' not in form.params.model_fields_set:
        if old:
            form.params.model_controls = previous.params.model_controls
        return
    controls = form.params.model_dump().get('model_controls', {})
    if controls:
        if not request.app.state.MODELS:
            await get_all_models(request, user=user)
        base = request.app.state.MODELS.get(form.base_model_id or form.id, {})
        if 'pipe' in base or base.get('owned_by') == 'router':
            raise HTTPException(400, 'Model controls require a server-managed provider model.')


def add_chat_variables_schema(model_dict: dict) -> dict:
    system = (model_dict.get('params') or {}).get('system') if isinstance(model_dict.get('params'), dict) else None
    schema = get_chat_variables_schema(system)
    if schema:
        model_dict.setdefault('meta', {})['chat_variables_schema'] = schema
    elif isinstance(model_dict.get('meta'), dict):
        model_dict['meta'].pop('chat_variables_schema', None)
    return model_dict


def _safe_static_redirect_path(url: str) -> str | None:
    """
    If url is a same-origin static asset path, return a normalized path safe for
    RedirectResponse Location. Otherwise None (caller should fall back to default).
    Rejects traversal (..), encoded dots, query/fragment, and non-/static targets.
    """
    if not url or not isinstance(url, str):
        return None
    path = url.split('?', 1)[0].split('#', 1)[0].strip()
    for _ in range(2):
        decoded = unquote(path)
        if decoded == path:
            break
        path = decoded
    # Fail closed: a value still encoded after the cap would be decoded further downstream.
    if unquote(path) != path:
        return None
    if '\x00' in path or '\\' in path:
        return None
    if not path.startswith('/'):
        return None
    normalized = posixpath.normpath(path)
    if normalized in ('.', '/'):
        return None
    if not (normalized == '/static' or normalized.startswith('/static/')):
        return None
    if normalized == '/static':
        return '/static/'
    return normalized


def is_valid_model_id(model_id: str) -> bool:
    return model_id and len(model_id) <= 256 and not any(char.isspace() for char in model_id)


async def _verify_image_access(url: str, user, db):
    file_id = url.split('/')[-2]
    file = await Files.get_file_by_id(file_id, db=db)
    if not file or not (
        user.role == 'admin' or file.user_id == user.id or await has_access_to_file(file_id, 'read', user, db=db)
    ):
        raise HTTPException(status_code=403, detail='Image is not accessible.')
    return file


async def _copy_file(request, file, owner_id, file_extension: str, db):
    """Give the model's owner their own copy: a model grants access only to files its owner owns."""
    from open_webui.routers.files import upload_file_handler

    if file.user_id == owner_id:
        return file
    owner = await Users.get_user_by_id(owner_id, db=db)
    if not owner:
        raise HTTPException(status_code=404, detail='Model owner not found.')
    content_type = (file.meta or {}).get('content_type')
    headers = Headers({'content-type': content_type}) if isinstance(content_type, str) else None
    with open(await asyncio.to_thread(Storage.get_file, file.path), 'rb') as source:
        upload = UploadFile(
            source, filename=f'{posixpath.splitext(file.filename)[0]}.{file_extension}', headers=headers
        )
        return await upload_file_handler(request, upload, metadata=None, process=False, user=owner, db=db)


async def _verify_images(request, meta: ModelMeta, user, owner_id, db, previous: ModelMeta | None = None) -> None:
    url = meta.profile_image_url
    if url and url.startswith('/api/v1/files/') and not (previous and url == previous.profile_image_url):
        file = await _verify_image_access(url, user, db)
        content_type = (file.meta or {}).get('content_type')
        if not isinstance(content_type, str) or content_type not in PROFILE_IMAGE_ALLOWED_MIME_TYPES:
            raise HTTPException(status_code=400, detail='Profile image must be a supported image.')
        file = await _copy_file(request, file, owner_id, content_type.split('/')[-1], db)
        meta.profile_image_url = f'/api/v1/files/{file.id}/content'

    url = meta.background_image_url
    if not url or (previous and url == previous.background_image_url):
        return
    file = await _verify_image_access(url, user, db)
    try:
        path = await asyncio.to_thread(Storage.get_file, file.path)
        with open(path, 'rb') as image:
            data = await asyncio.to_thread(image.read, BACKGROUND_IMAGE_MAX_BYTES + 1)
        content_type = await asyncio.to_thread(validate_background_image, data)
    except (ValueError, OSError) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    file = await _copy_file(request, file, owner_id, content_type.split('/')[-1], db)
    meta.background_image_url = f'/api/v1/files/{file.id}/content'
    if (file.meta or {}).get('content_type') != content_type:
        if not await Files.update_file_metadata_by_id(file.id, {'content_type': content_type}, db=db):
            raise HTTPException(status_code=500, detail='Could not validate background image.')


async def _verify_voice_avatar(request, avatar, user, owner_id, db, previous=None) -> None:
    if not avatar:
        return
    assets = {avatar.file_id: (AVATAR_MAX_BYTES, validate_voice_avatar, 'vrm')}
    for asset in [*avatar.states.values(), *avatar.gestures]:
        if asset.file_id == avatar.file_id:
            raise HTTPException(status_code=400, detail='An animation must be a VRMA file, not the avatar.')
        assets[asset.file_id] = (ANIMATION_MAX_BYTES, validate_voice_animation, 'vrma')
    previous_assets = (
        (
            {previous.file_id: validate_voice_avatar}
            | {asset.file_id: validate_voice_animation for asset in [*previous.states.values(), *previous.gestures]}
        )
        if previous
        else {}
    )
    for file_id, (limit, validate, file_extension) in assets.items():
        if previous_assets.get(file_id) is validate:
            continue
        file = await Files.get_file_by_id(file_id, db=db)
        if not file or not (
            user.role == 'admin' or file.user_id == user.id or await has_access_to_file(file_id, 'read', user, db=db)
        ):
            raise HTTPException(status_code=403, detail='Avatar or animation file is not accessible. Upload it again.')
        try:
            path = await asyncio.to_thread(Storage.get_file, file.path)
            with open(path, 'rb') as source:
                data = await asyncio.to_thread(source.read, limit + 1)
            await asyncio.to_thread(validate, data)
        except (ValueError, OSError) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        file = await _copy_file(request, file, owner_id, file_extension, db)
        for asset in [avatar, *avatar.states.values(), *avatar.gestures]:
            if asset.file_id == file_id:
                asset.file_id = file.id


async def _verify_knowledge_file_access(
    knowledge_items: list | None,
    user,
    db: AsyncSession,
    previous: list | None = None,
) -> None:
    """Raise 403 if any newly added knowledge item references a file the caller cannot read."""
    if not knowledge_items or user.role == 'admin':
        return
    previous_file_ids = {
        item.get('id') for item in previous or [] if isinstance(item, dict) and item.get('type') == 'file'
    }
    for item in knowledge_items:
        if not isinstance(item, dict) or item.get('type') != 'file':
            continue
        file_id = item.get('id')
        if not file_id or file_id in previous_file_ids:
            continue
        if not await has_access_to_file(file_id, 'read', user, db=db):
            log.warning(
                'knowledge file access denied: user %s cannot read file %s',
                user.id,
                file_id,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
            )


# Get Models


PAGE_ITEM_COUNT = 30


@router.get(
    '/list',
    response_model=ModelAccessListResponse,
    response_model_exclude={'items': {'__all__': {'meta': {'profile_image_url'}}}},
)  # do NOT use "/" as path, conflicts with main.py
async def get_models(
    query: str | None = None,
    view_option: str | None = None,
    tag: list[str] = Query(default=[]),
    owner_ids: list[str] = Query(default=[]),
    permission: str | None = None,
    order_by: str | None = None,
    direction: str | None = None,
    page: int | None = 1,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    if len(tag) > 50 or len(owner_ids) > 50:
        raise HTTPException(status_code=422, detail='Too many filters')

    limit = PAGE_ITEM_COUNT

    page = max(1, page)
    skip = (page - 1) * limit

    filter = {}
    if query:
        filter['query'] = query
    if view_option:
        filter['view_option'] = view_option
    if tag:
        filter['tags'] = tag
    if owner_ids:
        filter['owner_ids'] = owner_ids
    if permission in ('write', 'read_only'):
        filter['permission'] = permission
    if order_by:
        filter['order_by'] = order_by
    if direction:
        filter['direction'] = direction

    # Pre-fetch user group IDs once - used for both filter and write_access check
    groups = await Groups.get_groups_by_member_id(user.id, db=db, include_inherited=True)
    user_group_ids = {group.id for group in groups}

    if not user.role == 'admin' or not BYPASS_ADMIN_ACCESS_CONTROL:
        if groups:
            filter['group_ids'] = [group.id for group in groups]

        filter['user_id'] = user.id

    result = await Models.search_models(user.id, filter=filter, skip=skip, limit=limit, db=db)

    # Batch-fetch writable model IDs in a single query instead of N has_access calls
    model_ids = [model.id for model in result.items]
    writable_model_ids = await AccessGrants.get_accessible_resource_ids(
        user_id=user.id,
        resource_type='model',
        resource_ids=model_ids,
        permission='write',
        user_group_ids=user_group_ids,
        db=db,
    )

    # Strip profile_image_url from meta — images are served via /model/profile/image.
    items = []
    for model in result.items:
        data = add_chat_variables_schema(model_response(model))
        if data.get('meta'):
            data['meta'].pop('profile_image_url', None)
        write_access = (
            (user.role == 'admin' and BYPASS_ADMIN_ACCESS_CONTROL)
            or user.id == model.user_id
            or model.id in writable_model_ids
        )
        # Strip params (system prompt and other curated config) for read-only
        # callers, mirroring the per-id endpoint.
        if not write_access:
            data['params'] = {}
        items.append(ModelAccessResponse(**data, write_access=write_access))

    return ModelAccessListResponse(
        items=items,
        total=result.total,
    )


# Get Base Models


@router.get('/all', response_model=list[ModelResponse])
async def get_all_model_records(user=Depends(get_admin_user), db: AsyncSession = Depends(get_async_session)):
    return await Models.get_all_models(db=db)


@router.get('/base/tags', response_model=list[str])
async def get_base_model_tags(user=Depends(get_admin_user), db: AsyncSession = Depends(get_async_session)):
    tags = await Models.get_all_tags(user_id=user.id, is_admin=True, is_base_model=True, db=db)
    return sorted(tags)


@router.get('/base', response_model=list[ModelResponse])
async def get_base_models(
    tag: str | None = None,
    user=Depends(get_admin_user),
    db: AsyncSession = Depends(get_async_session),
):
    return await Models.get_base_models(tag=tag, db=db)


# Get Model Tags


@router.get('/tags', response_model=list[str])
async def get_model_tags(user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    tags = await Models.get_all_tags(
        user_id=user.id,
        is_admin=(user.role == 'admin' and BYPASS_ADMIN_ACCESS_CONTROL),
        db=db,
    )
    return sorted(tags)


@router.get('/owners', response_model=list[dict])
async def get_model_owners(user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    """Who owns the models the workspace list shows, you first, for its owner filter."""
    filter = {}
    if not user.role == 'admin' or not BYPASS_ADMIN_ACCESS_CONTROL:
        groups = await Groups.get_groups_by_member_id(user.id, db=db, include_inherited=True)
        if groups:
            filter['group_ids'] = [group.id for group in groups]

        filter['user_id'] = user.id

    owners = await Models.get_owners(filter, db=db)
    return sorted(owners, key=lambda owner: owner['id'] != user.id)


# Create New Model


@router.post('/create', response_model=ModelModel | None)
async def create_new_model(
    request: Request,
    form_data: ModelForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    """Create a new workspace model entry."""
    if user.role != 'admin' and not await has_permission(
        user.id, 'workspace.models', await Config.get('user.permissions'), db=db
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.UNAUTHORIZED,
        )

    if not is_valid_model_id(form_data.id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=ERROR_MESSAGES.MODEL_ID_TOO_LONG,
        )
    if form_data.base_model_id == form_data.id:
        # Should never be stored: a model cannot be based on itself.
        form_data.base_model_id = None

    model = await Models.get_model_by_id(form_data.id, db=db)
    if model:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.MODEL_ID_TAKEN,
        )

    if user.role != 'admin':
        if not form_data.base_model_id:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=ERROR_MESSAGES.UNAUTHORIZED,
            )

        if not request.app.state.MODELS:
            await get_all_models(request, user=user)
        for base_model in request.app.state.MODELS.values():
            base_model_id = base_model.get('id')
            if base_model.get('preset') or not base_model_id:
                continue

            if form_data.id == base_model_id or (
                base_model.get('owned_by') == 'ollama' and form_data.id == base_model_id.split(':', 1)[0]
            ):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=ERROR_MESSAGES.MODEL_ID_TAKEN,
                )

    await _verify_knowledge_file_access(
        getattr(form_data.meta, 'knowledge', None) if form_data.meta else None,
        user,
        db,
    )
    await _verify_new_dependencies(form_data, user, db)

    await _verify_images(request, form_data.meta, user, user.id, db)
    await _verify_voice_avatar(request, form_data.meta.voice_avatar, user, user.id, db)

    form_data.access_grants = await filter_allowed_access_grants(
        await Config.get('user.permissions'),
        user.id,
        user.role,
        form_data.access_grants,
        resource_type='model',
    )

    await _check_model_controls(form_data, None, user, request)
    model = await Models.insert_new_model(form_data, user.id, db=db)
    if not model:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.DEFAULT(),
        )

    await publish_event(
        request,
        EVENTS.MODEL_CREATED,
        actor=user,
        subject_id=model.id,
        data={'name': model.name},
    )
    return model_response(model)


# Export Models


class ModelExportResponse(ModelModel):
    background_image_data: str | None = None


@router.get('/export', response_model=list[ModelExportResponse])
async def export_models(
    request: Request,
    ids: list[str] | None = Query(None),
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    if user.role != 'admin' and not await has_permission(
        user.id,
        'workspace.models_export',
        await Config.get('user.permissions'),
        db=db,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.UNAUTHORIZED,
        )

    if user.role == 'admin' and BYPASS_ADMIN_ACCESS_CONTROL:
        models = await Models.get_models(db=db, ids=ids)
    else:
        models = await Models.get_models(writable_by_user_id=user.id, db=db, ids=ids)
    if ids is not None:
        requested = set(ids)
        if requested != {model.id for model in models}:
            raise HTTPException(status_code=403, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
    exported = []
    for model in models:
        data = model_response(model)
        url = model.meta.background_image_url
        if url:
            try:
                file = await Files.get_file_by_id(url.split('/')[-2], db=db)
                if not file:
                    raise ValueError('Image file is missing')
                path = await asyncio.to_thread(Storage.get_file, file.path)
                with open(path, 'rb') as image:
                    image_data = await asyncio.to_thread(image.read, BACKGROUND_IMAGE_MAX_BYTES + 1)
                content_type = await asyncio.to_thread(validate_background_image, image_data)
                data['background_image_data'] = f'data:{content_type};base64,' + base64.b64encode(image_data).decode(
                    'ascii'
                )
                data['meta']['background_image_url'] = None
            except Exception as error:
                raise HTTPException(
                    status_code=400, detail=f'Could not export background for model {model.id}.'
                ) from error
        url = model.meta.profile_image_url
        if url and url.startswith('/api/v1/files/'):
            try:
                file = await Files.get_file_by_id(url.split('/')[-2], db=db)
                if file.meta['content_type'] not in PROFILE_IMAGE_ALLOWED_MIME_TYPES:
                    raise ValueError('Profile image is not an allowed image type')
                path = await asyncio.to_thread(Storage.get_file, file.path)
                image_data = base64.b64encode(await asyncio.to_thread(Path(path).read_bytes)).decode('ascii')
                data['meta']['profile_image_url'] = f'data:{file.meta["content_type"]};base64,{image_data}'
            except Exception:
                log.warning('Could not export profile image for model %s', model.id)
                data['meta']['profile_image_url'] = None
        exported.append(data)
    return exported


# Import Models


class ModelsImportForm(BaseModel):
    models: list[dict]


@router.post('/import', response_model=bool)
async def import_models(
    request: Request,
    user=Depends(get_verified_user),
    form_data: ModelsImportForm = (...),
    db: AsyncSession = Depends(get_async_session),
):
    if user.role != 'admin' and not await has_permission(
        user.id,
        'workspace.models_import',
        await Config.get('user.permissions'),
        db=db,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.UNAUTHORIZED,
        )
    try:
        data = form_data.models
        if isinstance(data, list):
            # Batch-fetch all existing models in one query to avoid N+1
            model_ids = [
                model_data.get('id')
                for model_data in data
                if model_data.get('id') and is_valid_model_id(model_data.get('id'))
            ]
            existing_models = {
                model.id: model for model in (await Models.get_models_by_ids(model_ids, db=db) if model_ids else [])
            }

            # Batch-resolve write permissions in one query instead of
            # per-model has_access calls (N+1 avoidance).
            existing_model_ids = list(existing_models.keys())
            if user.role != 'admin' and existing_model_ids:
                groups = await Groups.get_groups_by_member_id(user.id, db=db, include_inherited=True)
                user_group_ids = {group.id for group in groups}
                writable_model_ids = await AccessGrants.get_accessible_resource_ids(
                    user_id=user.id,
                    resource_type='model',
                    resource_ids=existing_model_ids,
                    permission='write',
                    user_group_ids=user_group_ids,
                    db=db,
                )
            else:
                writable_model_ids = set(existing_model_ids)

            base_model_ids = None
            imported_ids = []
            for model_data in data:
                model_id = model_data.get('id')

                if model_id and is_valid_model_id(model_id):
                    if model_data.get('base_model_id') == model_id:
                        # Should never be stored: heal bad exports/API payloads.
                        model_data['base_model_id'] = None

                    existing_model = existing_models.get(model_id)
                    if existing_model:
                        # Enforce ownership/write-access before allowing overwrite
                        if (
                            user.role != 'admin'
                            and existing_model.user_id != user.id
                            and model_id not in writable_model_ids
                        ):
                            raise HTTPException(
                                status_code=status.HTTP_401_UNAUTHORIZED,
                                detail=ERROR_MESSAGES.MODEL_ID_TAKEN,
                            )

                        if (
                            (user.role != 'admin' or existing_model.user_id != user.id)
                            and existing_model.base_model_id
                            and not model_data.get('base_model_id', existing_model.base_model_id)
                        ):
                            raise HTTPException(
                                status_code=status.HTTP_401_UNAUTHORIZED,
                                detail=ERROR_MESSAGES.UNAUTHORIZED,
                            )

                        # Update existing model
                        model_data['meta'] = {
                            **existing_model.meta.model_dump(),
                            **(model_data.get('meta') or {}),
                        }
                        model_data['params'] = model_data.get('params', {})

                        updated_model = ModelForm(**{**existing_model.model_dump(), **model_data})
                        imported_model = updated_model
                    else:
                        # Insert new model
                        model_data['meta'] = model_data.get('meta', {})
                        model_data['params'] = model_data.get('params', {})
                        new_model = ModelForm(**model_data)

                        if user.role != 'admin':
                            if not new_model.base_model_id:
                                raise HTTPException(
                                    status_code=status.HTTP_401_UNAUTHORIZED,
                                    detail=ERROR_MESSAGES.UNAUTHORIZED,
                                )

                            if base_model_ids is None:
                                base_model_ids = set()
                                if not request.app.state.MODELS:
                                    await get_all_models(request, user=user)
                                for base_model in request.app.state.MODELS.values():
                                    base_model_id = base_model.get('id')
                                    if base_model.get('preset') or not base_model_id:
                                        continue

                                    base_model_ids.add(base_model_id)
                                    if base_model.get('owned_by') == 'ollama':
                                        base_model_ids.add(base_model_id.split(':', 1)[0])

                            if model_id in base_model_ids:
                                raise HTTPException(
                                    status_code=status.HTTP_401_UNAUTHORIZED,
                                    detail=ERROR_MESSAGES.MODEL_ID_TAKEN,
                                )

                        new_model.access_grants = await filter_allowed_access_grants(
                            await Config.get('user.permissions'),
                            user.id,
                            user.role,
                            new_model.access_grants,
                            resource_type='model',
                        )
                        imported_model = new_model

                    await _verify_knowledge_file_access(
                        imported_model.meta.knowledge,
                        user,
                        db,
                        existing_model.meta.knowledge if existing_model else None,
                    )
                    await _verify_new_dependencies(imported_model, user, db, existing_model)
                    await _check_model_controls(imported_model, existing_model, user, request)
                    uploaded = None
                    save_attempted = False
                    try:
                        encoded = model_data.pop('background_image_data', None)
                        if encoded is not None:
                            if (
                                not isinstance(encoded, str)
                                or len(encoded) > 4 * ((BACKGROUND_IMAGE_MAX_BYTES + 2) // 3) + 64
                            ):
                                raise ValueError('Background image must be at most 5 MiB.')
                            header, payload = encoded.split(',', 1)
                            image_data = base64.b64decode(payload, validate=True)
                            content_type = await asyncio.to_thread(validate_background_image, image_data)
                            if header != f'data:{content_type};base64':
                                raise ValueError('Invalid background image data URI.')
                            from open_webui.routers.files import upload_file_handler

                            uploaded = await upload_file_handler(
                                request,
                                file=UploadFile(
                                    file=io.BytesIO(image_data),
                                    filename='background.' + content_type.split('/')[1],
                                ),
                                metadata=None,
                                process=False,
                                user=user,
                                db=db,
                            )
                            imported_model.meta.background_image_url = f'/api/v1/files/{uploaded.id}/content'
                        owner_id = existing_model.user_id if existing_model else user.id
                        await _verify_images(
                            request,
                            imported_model.meta,
                            user,
                            owner_id,
                            db,
                            existing_model.meta if existing_model else None,
                        )
                        if existing_model and 'voice_avatar' not in imported_model.meta.model_fields_set:
                            imported_model.meta.voice_avatar = existing_model.meta.voice_avatar
                        await _verify_voice_avatar(
                            request,
                            imported_model.meta.voice_avatar,
                            user,
                            owner_id,
                            db,
                            existing_model.meta.voice_avatar if existing_model else None,
                        )
                        save_attempted = True
                        saved = (
                            await Models.update_model_by_id(model_id, imported_model, db=db, user_id=user.id)
                            if existing_model
                            else await Models.insert_new_model(user_id=user.id, form_data=imported_model, db=db)
                        )
                        if not saved:
                            raise HTTPException(status_code=500, detail=f'Could not import model {model_id}.')
                    except Exception:
                        # A failed response can follow a commit; history may retain this upload.
                        if uploaded and not save_attempted:
                            try:
                                await Files.delete_file_by_id(uploaded.id, db=db)
                                await asyncio.to_thread(Storage.delete_file, uploaded.path)
                            except Exception:
                                log.exception('Could not clean up failed model background upload')
                        raise

                    imported_ids.append(model_id)
            await publish_event(
                request,
                EVENTS.MODEL_IMPORTED,
                actor=user,
                subject_type='model',
                data={'count': len(imported_ids), 'model_ids': imported_ids},
            )
            return True
        else:
            raise HTTPException(status_code=400, detail='Invalid JSON format')
    except HTTPException:
        raise
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except Exception as e:
        log.exception(e)
        raise HTTPException(status_code=500, detail=str(e))


# Sync Models


class SyncModelsForm(BaseModel):
    models: list[ModelModel] = []


@router.post('/sync', response_model=list[ModelModel])
async def sync_models(
    request: Request,
    form_data: SyncModelsForm,
    user=Depends(get_admin_user),
    db: AsyncSession = Depends(get_async_session),
):
    existing = {model.id: model for model in await Models.get_models_by_ids([m.id for m in form_data.models], db=db)}
    for model in form_data.models:
        previous = existing.get(model.id)
        if previous and previous.user_id != user.id and previous.base_model_id and not model.base_model_id:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=ERROR_MESSAGES.UNAUTHORIZED,
            )
        await _verify_new_dependencies(model, user, db, previous)
        await _check_model_controls(model, previous, user, request)
        if previous and 'voice_avatar' not in model.meta.model_fields_set:
            model.meta.voice_avatar = previous.meta.voice_avatar
        owner_id = previous.user_id if previous else user.id
        await _verify_voice_avatar(
            request, model.meta.voice_avatar, user, owner_id, db, previous.meta.voice_avatar if previous else None
        )
        if previous and 'background_image_url' not in model.meta.model_fields_set:
            model.meta.background_image_url = previous.meta.background_image_url
        await _verify_images(request, model.meta, user, owner_id, db, previous.meta if previous else None)
    models = await Models.sync_models(user.id, form_data.models, db=db)
    await publish_event(
        request,
        EVENTS.MODEL_SYNCED,
        actor=user,
        subject_type='model',
        data={'count': len(models), 'model_ids': [model.id for model in models]},
    )
    return models


# Get Model By Id


class ModelIdForm(BaseModel):
    id: str


# Note: We're not using the typical url path param here, but instead using a query parameter to allow '/' in the id
@router.get('/model', response_model=ModelAccessResponse | None)
async def get_model_by_id(id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    model = await Models.get_model_by_id(id, db=db)
    if model:
        write_access = (
            (user.role == 'admin' and BYPASS_ADMIN_ACCESS_CONTROL)
            or user.id == model.user_id
            or await AccessGrants.has_access(
                user_id=user.id,
                resource_type='model',
                resource_id=model.id,
                permission='write',
                db=db,
            )
        )

        if write_access or await AccessGrants.has_access(
            user_id=user.id,
            resource_type='model',
            resource_id=model.id,
            permission='read',
            db=db,
        ):
            model_dict = model_response(model)
            model_dict = add_chat_variables_schema(model_dict)
            # Strip params (system prompt and other admin-curated config)
            # for read-only callers — matches the params strip already
            # enforced on /api/models in utils/models.py.  Owners, admins
            # under BYPASS_ADMIN_ACCESS_CONTROL, and write-grant holders
            # still receive the full object so the workspace edit UI keeps
            # working for users who legitimately curate the model.
            if not write_access:
                model_dict['params'] = {}
            return ModelAccessResponse(
                **model_dict,
                write_access=write_access,
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
            )
    else:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )


# Get Model By Id


async def authorized_model_history(id, user, db):
    model = await Models.get_model_by_id(id, db=db)
    if not model:
        raise HTTPException(404, ERROR_MESSAGES.NOT_FOUND)
    if not (
        user.id == model.user_id
        or (user.role == 'admin' and BYPASS_ADMIN_ACCESS_CONTROL)
        or await AccessGrants.has_access(
            user_id=user.id, resource_type='model', resource_id=id, permission='write', db=db
        )
    ):
        raise HTTPException(403, ERROR_MESSAGES.ACCESS_PROHIBITED)
    return model


@router.get('/model/history', response_model=list[ModelHistoryResponse])
async def get_model_history(
    id: str,
    page: int = 1,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    await authorized_model_history(id, user, db)
    return await ModelHistories.get_history_by_model_id(id, page, db=db)


@router.get('/model/history/{history_id}', response_model=ModelHistoryModel)
async def get_model_history_entry(
    id: str,
    history_id: str,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    await authorized_model_history(id, user, db)
    entry = await ModelHistories.get_history_by_id(id, history_id, db=db)
    if not entry:
        raise HTTPException(404, 'Model version not found')
    return entry


@router.delete('/model/history/{history_id}', response_model=bool)
async def delete_model_history_entry(
    id: str,
    history_id: str,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    await authorized_model_history(id, user, db)
    if not await ModelHistories.delete_history_entry(id, history_id, db):
        raise HTTPException(404, 'Model version not found')
    return True


def _get_dependencies(model: ModelForm | ModelModel) -> set[tuple[str, str]]:
    """(type, id) of the models, skills, tools, knowledge and notes a model names."""
    meta = model.meta.model_dump()
    dependencies = [('model', model.base_model_id)]
    dependencies += [('model', model_id) for model_id in (meta.get('subagents') or {}).get('model_ids') or []]
    dependencies += [('skill', skill_id) for skill_id in meta.get('skillIds') or []]
    dependencies += [('tool', tool_id) for tool_id in meta.get('toolIds') or []]
    dependencies += [
        ('knowledge' if item['type'] == 'collection' else item['type'], item.get('id'))
        for item in meta.get('knowledge') or []
        if isinstance(item, dict) and item.get('type') not in (None, 'file')
    ]
    return {(resource_type, resource_id) for resource_type, resource_id in dependencies if resource_id}


async def _verify_new_dependencies(
    form: ModelForm | ModelModel, user: UserModel, db: AsyncSession, previous: ModelModel | None = None
) -> None:
    """Raise 403 if the model names something new that is closed to the user."""
    if user.role == 'admin' and BYPASS_ADMIN_ACCESS_CONTROL:
        return
    dependencies = _get_dependencies(form) - (_get_dependencies(previous) if previous else set())
    if not dependencies:
        return
    from open_webui.models.knowledge import Knowledges
    from open_webui.models.notes import Notes
    from open_webui.models.skills import Skills
    from open_webui.models.tools import Tools

    getters = {
        'model': Models.get_model_by_id,
        'skill': Skills.get_skill_by_id,
        'tool': Tools.get_tool_by_id,
        'knowledge': Knowledges.get_knowledge_by_id,
        'note': Notes.get_note_by_id,
    }
    # The editor copies the default tools into new models.
    default_tool_ids = (await Config.get('models.default_metadata', {}, db=db) or {}).get('toolIds') or []
    for resource_type, resource_id in dependencies - {('tool', tool_id) for tool_id in default_tool_ids}:
        if resource_type == 'model' and BYPASS_MODEL_ACCESS_CONTROL:
            continue
        if resource_type in getters:
            resource = await getters[resource_type](resource_id, db=db)
            # Models from other servers may name what this one does not have.
            if not resource or resource.user_id == user.id:
                continue
            if resource_type == 'note':
                if await has_note_access(user.id, resource, 'read', db):
                    continue
            elif await AccessGrants.has_access(
                user_id=user.id, resource_type=resource_type, resource_id=resource_id, permission='read', db=db
            ):
                continue
        raise HTTPException(403, f'Referenced {resource_type} is not accessible: {resource_id}')


async def _verify_version_dependencies(request, form, user, db, previous: list | None = None):
    from open_webui.models.functions import Functions
    from open_webui.models.knowledge import Knowledges
    from open_webui.models.notes import Notes
    from open_webui.models.skills import Skills
    from open_webui.routers.machines import list_machines
    from open_webui.routers.tools import get_tools

    async def require_resource(resource_type, resource_id, resource):
        if not resource or getattr(resource, 'is_active', True) is False:
            raise HTTPException(400, f'Referenced {resource_type} is unavailable: {resource_id}')
        if not (user.role == 'admin' and BYPASS_ADMIN_ACCESS_CONTROL) and resource.user_id != user.id:
            if not (
                await has_note_access(user.id, resource, 'read', db)
                if resource_type == 'note'
                else await AccessGrants.has_access(
                    user_id=user.id, resource_type=resource_type, resource_id=resource_id, permission='read', db=db
                )
            ):
                raise HTTPException(403, f'Referenced {resource_type} is not accessible: {resource_id}')

    if form.base_model_id:
        available = await get_all_models(request, user=user)
        if not any(model['id'] == form.base_model_id for model in available):
            raise HTTPException(400, 'The base model is unavailable.')
    previous_file_ids = {
        item.get('id') for item in previous or [] if isinstance(item, dict) and item.get('type') == 'file'
    }
    for item in form.meta.knowledge or []:
        if not isinstance(item, dict) or not item.get('id') or (item.get('legacy') and item.get('type') != 'file'):
            continue
        if item.get('type') == 'file':
            if item['id'] in previous_file_ids:
                continue
            file = await Files.get_file_by_id(item['id'], db=db)
            if not file or not (user.role == 'admin' or await has_access_to_file(file.id, 'read', user, db=db)):
                raise HTTPException(400, 'A referenced knowledge file is missing or inaccessible.')
        elif item.get('type') == 'note':
            await require_resource('note', item['id'], await Notes.get_note_by_id(item['id'], db=db))
        else:
            await require_resource('knowledge', item['id'], await Knowledges.get_knowledge_by_id(item['id'], db=db))
    for skill_id in getattr(form.meta, 'skillIds', None) or []:
        await require_resource('skill', skill_id, await Skills.get_skill_by_id(skill_id, db=db))
    tool_ids = set(getattr(form.meta, 'toolIds', None) or [])
    if tool_ids:
        available_tools = {tool.id for tool in await get_tools(request, user=user, db=db)}
        if not tool_ids.issubset(available_tools):
            raise HTTPException(400, 'A referenced tool is missing or inaccessible.')
    for key in ('filterIds', 'defaultFilterIds', 'actionIds'):
        for function_id in getattr(form.meta, key, None) or []:
            function = await Functions.get_function_by_id(function_id, db=db)
            if not function or not function.is_active:
                raise HTTPException(400, f'A referenced function is unavailable: {function_id}')
    machine_id = getattr(form.meta, 'machineId', None) or getattr(form.meta, 'terminalId', None)
    if machine_id and machine_id not in {t['id'] for t in await list_machines(request, user=user)}:
        raise HTTPException(400, 'The referenced machine is missing or inaccessible.')


class ModelVersionForm(BaseModel):
    version_id: str


@router.post('/model/update/version', response_model=ModelModel)
async def set_model_version(
    request: Request,
    id: str,
    form_data: ModelVersionForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    model = await authorized_model_history(id, user, db)
    entry = await ModelHistories.get_history_by_id(id, form_data.version_id, db=db)
    if not entry:
        raise HTTPException(404, 'Model version not found')
    form = ModelForm(id=id, **deepcopy(entry.snapshot))
    # A missing historical controls key means an empty configuration, not "preserve current".
    form.params.model_fields_set.add('model_controls')
    if (user.role != 'admin' or model.user_id != user.id) and model.base_model_id and not form.base_model_id:
        raise HTTPException(403, ERROR_MESSAGES.ACCESS_PROHIBITED)
    await _check_model_controls(form, model, user, request)
    await _verify_version_dependencies(request, form, user, db, model.meta.knowledge)
    await _verify_new_dependencies(form, user, db, model)
    await _verify_images(request, form.meta, user, model.user_id, db)
    await _verify_voice_avatar(request, form.meta.voice_avatar, user, model.user_id, db)
    result = await Models.update_model_by_id(id, form, db=db, user_id=user.id, production_version_id=entry.id)
    if result is None:
        raise HTTPException(404, ERROR_MESSAGES.NOT_FOUND)
    await publish_event(
        request,
        EVENTS.MODEL_UPDATED,
        actor=user,
        subject_id=id,
        data={'name': result.name, 'version_id': result.version_id},
    )
    return model_response(result)


async def get_connection_profile_image(request: Request, model_id: str) -> str | None:
    """Default image set on the connection a model is served from, if any."""
    models = request.app.state.MODELS or {}
    model = models.get(model_id)
    # Workspace models are served through their base model's connection.
    base_model_id = ((model or {}).get('info') or {}).get('base_model_id')
    if base_model_id:
        model = models.get(base_model_id, model)
    if not model:
        return None

    if model.get('owned_by') == 'openai' and 'urlIdx' in model:
        api_configs = await Config.get('openai.api_configs', {}) or {}
        indices = [model['urlIdx']]
    elif model.get('owned_by') == 'ollama':
        api_configs = await Config.get('ollama.api_configs', {}) or {}
        # The same Ollama model can be served by several connections; the first with an image wins.
        indices = (model.get('ollama') or {}).get('urls', [])
    else:
        return None

    for idx in indices:
        url = (api_configs.get(str(idx)) or {}).get('profile_image_url')
        if url:
            return url
    return None


@router.get('/model/profile/image')
async def get_model_profile_image(
    request: Request,
    id: str,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    profile_image_url = None

    bypass_access_control = BYPASS_MODEL_ACCESS_CONTROL or (user.role == 'admin' and BYPASS_ADMIN_ACCESS_CONTROL)

    # First, check the database for regular models
    model_meta = await Models.get_model_meta_by_id(id, db=db)
    # As in the model list, a model without a row is visible to admins only.
    read_access = bypass_access_control or (not model_meta and user.role == 'admin')
    if model_meta:
        meta, model_user_id, _ = model_meta
        # Denied callers get the default image rather than an error, so model ids stay unprobeable.
        if (
            bypass_access_control
            or user.id == model_user_id
            or await AccessGrants.has_access(
                user_id=user.id,
                resource_type='model',
                resource_id=id,
                permission='read',
                db=db,
            )
        ):
            read_access = True
            profile_image_url = (meta or {}).get('profile_image_url')

    # Fallback: check router models stored in config (not in the DB)
    if not profile_image_url:
        router_models = await Config.get('router.models', []) or []
        for router_model in router_models:
            if router_model.get('id') == id:
                router_meta = router_model.get('meta', {})
                if read_access:
                    profile_image_url = router_meta.get('profile_image_url')
                break

    # Fallback: the connection's default image. The model editor stores the logo as the default,
    # so a stored logo counts as no image of its own.
    if read_access and (not profile_image_url or profile_image_url.endswith('/static/favicon.png')):
        profile_image_url = await get_connection_profile_image(request, id) or profile_image_url

    if profile_image_url:
        if profile_image_url.startswith('http'):
            if ENABLE_PROFILE_IMAGE_URL_FORWARDING:
                return Response(
                    status_code=status.HTTP_302_FOUND,
                    headers={'Location': profile_image_url},
                )
            # When forwarding is disabled, fall through to the
            # default image to prevent client-side IP/UA/Referer
            # leaks via 302 redirect to external origins.
        elif profile_image_url.startswith('data:image'):
            try:
                header, base64_data = profile_image_url.split(',', 1)
                media_type = header.split(';')[0].lstrip('data:').lower()

                # only serve known-safe raster types inline; reject SVG/unknown (can run script on our origin)
                if media_type not in PROFILE_IMAGE_ALLOWED_MIME_TYPES:
                    # LICENSE covers this Open WebUI fallback logo.
                    # Do not alter, remove, obscure, or replace it except as LICENSE permits:
                    # https://docs.openwebui.com/license.
                    return RedirectResponse(
                        url='/static/favicon.png',
                        status_code=status.HTTP_302_FOUND,
                    )

                cache_control = 'private, no-cache'
                etag = f'"{hashlib.sha256(profile_image_url.encode()).hexdigest()}"'
                if request.headers.get('If-None-Match') == etag:
                    return Response(
                        status_code=status.HTTP_304_NOT_MODIFIED,
                        headers={'ETag': etag, 'Cache-Control': cache_control},
                    )

                image_data = base64.b64decode(base64_data)
                return Response(
                    content=image_data,
                    media_type=media_type,
                    headers={
                        'Content-Disposition': 'inline',
                        'X-Content-Type-Options': 'nosniff',
                        'Cache-Control': cache_control,
                        'ETag': etag,
                    },
                )
            except Exception:
                pass
        elif profile_image_url.startswith('/api/v1/files/'):
            file = await Files.get_file_by_id(profile_image_url.split('/')[-2], db=db)
            media_type = (file.meta or {}).get('content_type') if file else None
            if media_type in PROFILE_IMAGE_ALLOWED_MIME_TYPES:
                cache_control = 'private, no-cache'
                etag = f'"{file.id}"'
                if request.headers.get('If-None-Match') == etag:
                    return Response(
                        status_code=status.HTTP_304_NOT_MODIFIED,
                        headers={'ETag': etag, 'Cache-Control': cache_control},
                    )
                return FileResponse(
                    await asyncio.to_thread(Storage.get_file, file.path),
                    media_type=media_type,
                    headers={
                        'X-Content-Type-Options': 'nosniff',
                        'Cache-Control': cache_control,
                        'ETag': etag,
                    },
                )
        else:
            safe_static = _safe_static_redirect_path(profile_image_url)
            if safe_static:
                return RedirectResponse(
                    url=safe_static,
                    status_code=status.HTTP_302_FOUND,
                )

    # LICENSE covers this Open WebUI fallback logo.
    # Do not alter, remove, obscure, or replace it except as LICENSE permits:
    # https://docs.openwebui.com/license.
    return RedirectResponse(
        url='/static/favicon.png',
        status_code=status.HTTP_302_FOUND,
    )


# Toggle Model By Id


@router.post('/model/toggle', response_model=ModelResponse | None)
async def toggle_model_by_id(
    request: Request, id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    model = await Models.get_model_by_id(id, db=db)
    if model:
        if (
            user.role == 'admin'
            or model.user_id == user.id
            or await AccessGrants.has_access(
                user_id=user.id,
                resource_type='model',
                resource_id=model.id,
                permission='write',
                db=db,
            )
        ):
            model = await Models.toggle_model_by_id(id, db=db)

            if model:
                await publish_event(
                    request,
                    EVENTS.MODEL_ENABLED if model.is_active else EVENTS.MODEL_DISABLED,
                    actor=user,
                    subject_id=model.id,
                    subject_type='model',
                    data={'name': model.name},
                )
                return model_response(model)
            else:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=ERROR_MESSAGES.DEFAULT('Error updating function'),
                )
        else:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=ERROR_MESSAGES.UNAUTHORIZED,
            )
    else:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )


# Update Model By Id


@router.post('/model/update', response_model=ModelModel | None)
async def update_model_by_id(
    request: Request,
    form_data: ModelForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    """Update a workspace model's configuration."""
    model = await Models.get_model_by_id(form_data.id, db=db)
    if not model:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )

    if (
        model.user_id != user.id
        and not await AccessGrants.has_access(
            user_id=user.id,
            resource_type='model',
            resource_id=model.id,
            permission='write',
            db=db,
        )
        and user.role != 'admin'
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )

    await _verify_knowledge_file_access(
        getattr(form_data.meta, 'knowledge', None) if form_data.meta else None,
        user,
        db,
        model.meta.knowledge,
    )

    if 'base_model_id' not in form_data.model_fields_set:
        form_data.base_model_id = model.base_model_id
    if form_data.base_model_id == form_data.id:
        # Should never be stored: a model cannot be based on itself.
        form_data.base_model_id = None

    if (user.role != 'admin' or model.user_id != user.id) and model.base_model_id and not form_data.base_model_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.UNAUTHORIZED,
        )
    await _verify_new_dependencies(form_data, user, db, model)

    if 'profile_image_url' not in form_data.meta.model_fields_set:
        form_data.meta.profile_image_url = model.meta.profile_image_url

    if 'voice_avatar' not in form_data.meta.model_fields_set:
        form_data.meta.voice_avatar = model.meta.voice_avatar
    await _verify_voice_avatar(request, form_data.meta.voice_avatar, user, model.user_id, db, model.meta.voice_avatar)
    if 'background_image_url' not in form_data.meta.model_fields_set:
        form_data.meta.background_image_url = model.meta.background_image_url
    await _verify_images(request, form_data.meta, user, model.user_id, db, model.meta)

    await _check_model_controls(form_data, model, user, request)
    model = await Models.update_model_by_id(form_data.id, form_data, db=db, user_id=user.id)
    if model:
        await publish_event(
            request,
            EVENTS.MODEL_UPDATED,
            actor=user,
            subject_id=model.id,
            data={'name': model.name},
        )
    return model_response(model)


# Update Model Access By Id


class ModelAccessGrantsForm(BaseModel):
    id: str = Field(pattern=r'^\S+$')
    name: str | None = None
    access_grants: list[dict]


@router.post('/model/access/update', response_model=ModelModel | None)
async def update_model_access_by_id(
    request: Request,
    form_data: ModelAccessGrantsForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    model = await Models.get_model_by_id(form_data.id, db=db)

    # Non-preset models (e.g. direct Ollama/OpenAI models) may not have a DB
    # entry yet. Create a minimal one so access grants can be stored.
    if not model:
        if user.role != 'admin':
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
            )
        model = await Models.insert_new_model(
            ModelForm(
                id=form_data.id,
                name=form_data.name or form_data.id,
                meta=ModelMeta(),
                params=ModelParams(),
            ),
            user.id,
            db=db,
        )
        if not model:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=ERROR_MESSAGES.DEFAULT('Error creating model entry'),
            )

    if (
        model.user_id != user.id
        and not await AccessGrants.has_access(
            user_id=user.id,
            resource_type='model',
            resource_id=model.id,
            permission='write',
            db=db,
        )
        and user.role != 'admin'
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=ERROR_MESSAGES.ACCESS_PROHIBITED,
        )

    form_data.access_grants = await validate_access_grants(
        await Config.get('user.permissions'),
        user.id,
        user.role,
        form_data.access_grants,
        resource_type='model',
    )

    await AccessGrants.set_access_grants('model', form_data.id, form_data.access_grants, db=db)

    await Models.update_model_updated_at_by_id(form_data.id, db=db)

    model = await Models.get_model_by_id(form_data.id, db=db)
    await publish_event(
        request,
        EVENTS.MODEL_ACCESS_UPDATED,
        actor=user,
        subject_id=form_data.id,
    )
    return model_response(model)


# Delete Model By Id


@router.post('/model/delete', response_model=bool)
async def delete_model_by_id(
    request: Request,
    form_data: ModelIdForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    model = await Models.get_model_by_id(form_data.id, db=db)
    if not model:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.NOT_FOUND,
        )

    if (
        user.role != 'admin'
        and model.user_id != user.id
        and not await AccessGrants.has_access(
            user_id=user.id,
            resource_type='model',
            resource_id=model.id,
            permission='write',
            db=db,
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=ERROR_MESSAGES.UNAUTHORIZED,
        )

    result = await Models.delete_model_by_id(form_data.id, db=db)
    if result:
        await publish_event(
            request,
            EVENTS.MODEL_DELETED,
            actor=user,
            subject_id=form_data.id,
            data={'name': model.name},
        )
    return result


@router.delete('/delete/all', response_model=bool)
async def delete_all_models(
    request: Request, user=Depends(get_admin_user), db: AsyncSession = Depends(get_async_session)
):
    result = await Models.delete_all_models(db=db)
    if result:
        await publish_event(request, EVENTS.MODEL_DELETED, actor=user, subject_type='model')
    return result
