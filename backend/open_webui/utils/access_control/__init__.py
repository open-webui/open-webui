import logging
from copy import deepcopy
from typing import TYPE_CHECKING, Any

from fastapi import HTTPException
from open_webui.config import DEFAULT_USER_PERMISSIONS
from open_webui.env import BYPASS_MODEL_ACCESS_CONTROL
from open_webui.models.access_grants import (
    normalize_access_grants,
    strip_anyone_access_grants,
)
from open_webui.models.groups import Groups
from open_webui.models.users import UserModel
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import HTTPConnection

if TYPE_CHECKING:
    from open_webui.models.models import ModelModel

log = logging.getLogger(__name__)


def fill_missing_permissions(permissions: dict[str, Any], default_permissions: dict[str, Any]) -> dict[str, Any]:
    """
    Recursively fills in missing properties in the permissions dictionary
    using the default permissions as a template.
    """
    for key, value in default_permissions.items():
        if key not in permissions:
            permissions[key] = deepcopy(value)
        elif isinstance(value, dict) and isinstance(permissions[key], dict):  # Both are nested dictionaries
            permissions[key] = fill_missing_permissions(permissions[key], value)

    return permissions


def combine_permissions(permissions: dict[str, Any], group_permissions: dict[str, Any]) -> dict[str, Any]:
    """Combine permissions from multiple groups by taking the most permissive value."""
    for key, value in group_permissions.items():
        if isinstance(value, dict):
            if key not in permissions:
                permissions[key] = {}
            permissions[key] = combine_permissions(permissions[key], value)
        else:
            if key not in permissions:
                permissions[key] = value
            else:
                permissions[key] = permissions[key] or value  # Use the most permissive value (True > False)
    return permissions


async def get_permissions(
    user_id: str,
    default_permissions: dict[str, Any],
    db: AsyncSession | None = None,
) -> dict[str, Any]:
    """
    Get all permissions for a user by combining the permissions of all groups the user is a member of.
    If a permission is defined in multiple groups, the most permissive value is used (True > False).
    Permissions are nested in a dict with the permission key as the key and a boolean as the value.
    """

    user_groups = await Groups.get_groups_by_member_id(user_id, db=db, include_inherited=True)

    # Deep copy default permissions to avoid modifying the original dict
    permissions = fill_missing_permissions(deepcopy(default_permissions or {}), DEFAULT_USER_PERMISSIONS)

    # Combine permissions from all user groups
    for group in user_groups:
        permissions = combine_permissions(permissions, group.permissions or {})

    return permissions


async def has_permission(
    user_id: str,
    permission_key: str,
    default_permissions: dict[str, Any] = {},
    db: AsyncSession | None = None,
) -> bool:
    """
    Check if a user has a specific permission from the default permissions or any of their groups.
    Groups can only add permissions, so they are not queried when the defaults already allow it.

    Permission keys can be hierarchical and separated by dots ('.').
    """

    def get_permission(permissions: dict[str, Any], keys: list[str]) -> bool | None:
        """Traverse permissions dict using a list of keys (from dot-split permission_key)."""
        for key in keys:
            if key not in permissions:
                return None  # Not set at this level of the hierarchy
            permissions = permissions[key]  # Traverse one level deeper

        return bool(permissions)  # Return the boolean at the final level

    permission_hierarchy = permission_key.split('.')

    allowed = get_permission(default_permissions or {}, permission_hierarchy)
    if allowed is None:
        allowed = get_permission(DEFAULT_USER_PERMISSIONS, permission_hierarchy)
    if allowed:
        return True

    # Retrieve user group permissions
    user_groups = await Groups.get_groups_by_member_id(user_id, db=db, include_inherited=True)

    for group in user_groups:
        if get_permission(group.permissions or {}, permission_hierarchy):
            return True

    return False


async def has_access(
    user_id: str,
    permission: str = 'read',
    access_grants: list | None = None,
    user_group_ids: set[str] | None = None,
    db: AsyncSession | None = None,
) -> bool:
    """
    Check if a user has the specified permission using an in-memory access_grants list.

    Used for config-driven resources (router models, tool servers) that store
    access control as JSON config rather than in the access_grant DB table.

    Semantics:
    - None or []  → private (owner-only, deny all)
    - [{"principal_type": "user", "principal_id": "*", "permission": "read"}] → public read
    - Specific grants → check user/group membership
    """
    if not access_grants:
        return False

    if user_group_ids is None:
        user_groups = await Groups.get_groups_by_member_id(user_id, db=db, include_inherited=True)
        user_group_ids = {group.id for group in user_groups}

    for grant in access_grants:
        if not isinstance(grant, dict):
            continue
        if grant.get('permission') != permission:
            continue
        principal_type = grant.get('principal_type')
        principal_id = grant.get('principal_id')
        if principal_type == 'user' and (principal_id == '*' or principal_id == user_id):
            return True
        if principal_type == 'group' and user_group_ids and principal_id in user_group_ids:
            return True

    return False


async def has_connection_access(
    user: UserModel,
    connection: dict,
    user_group_ids: set[str] | None = None,
) -> bool:
    """
    Check if a user can access a server connection (tool server, terminal, etc.)
    based on ``config.access_grants`` within the connection dict.

    - Admin with BYPASS_ADMIN_ACCESS_CONTROL → always allowed
    - Missing, None, or empty access_grants → private, admin-only
    - access_grants has entries → delegates to ``has_access``
    """
    from open_webui.config import BYPASS_ADMIN_ACCESS_CONTROL

    if user.role == 'admin' and BYPASS_ADMIN_ACCESS_CONTROL:
        return True

    access_grants = (connection.get('config') or {}).get('access_grants', [])
    if not access_grants:
        # No grants configured → private, admin-only: admins must keep access
        # to connections only they can configure, even when they do not bypass
        # access control globally.
        return user.role == 'admin'

    if user_group_ids is None:
        user_group_ids = {group.id for group in await Groups.get_groups_by_member_id(user.id, include_inherited=True)}

    return await has_access(user.id, 'read', access_grants, user_group_ids)


def migrate_access_control(data: dict, ac_key: str = 'access_control', grants_key: str = 'access_grants') -> None:
    """
    Auto-migrate a config dict in-place from legacy access_control dict to access_grants list.

    If `grants_key` already exists, does nothing.
    If `ac_key` exists (old format), converts it and stores as `grants_key`, then removes `ac_key`.
    """
    if grants_key in data:
        return

    access_control = data.get(ac_key)
    if access_control is None and ac_key not in data:
        return

    grants: list[dict[str, str]] = []
    if access_control and isinstance(access_control, dict):
        for perm in ['read', 'write']:
            perm_data = access_control.get(perm, {})
            if not perm_data:
                continue
            for group_id in perm_data.get('group_ids', []):
                grants.append(
                    {
                        'principal_type': 'group',
                        'principal_id': group_id,
                        'permission': perm,
                    }
                )
            for uid in perm_data.get('user_ids', []):
                grants.append(
                    {
                        'principal_type': 'user',
                        'principal_id': uid,
                        'permission': perm,
                    }
                )

    data[grants_key] = grants
    data.pop(ac_key, None)


# General sharing, all authenticated users, and anonymous readers, respectively.
_SHARING_PERMISSION_KEYS = {
    'model': ('sharing.models', 'sharing.public_models', None),
    'knowledge': ('sharing.knowledge', 'sharing.public_knowledge', None),
    'prompt': ('sharing.prompts', 'sharing.public_prompts', None),
    'tool': ('sharing.tools', 'sharing.public_tools', None),
    'skill': ('sharing.skills', 'sharing.public_skills', None),
    'note': ('sharing.notes', 'sharing.public_notes', None),
    'canvas': ('sharing.canvas', 'sharing.public_canvas', None),
    'artifact': ('sharing.artifacts', 'sharing.public_artifacts', None),
    'folder': ('sharing.folders', None, None),
    'automation': ('sharing.automations', None, None),
    'channel': (None, 'sharing.public_channels', None),
    'calendar': (None, 'sharing.public_calendars', None),
    'shared_chat': (None, 'sharing.public_chats', 'sharing.open_chats'),
    'machine': (None, 'sharing.public_machines', None),  # not a grantable permission, so only admins can
    'terminal': (None, None, None),  # former name of 'machine'
}


async def filter_allowed_access_grants(
    default_permissions: dict[str, Any],
    user_id: str,
    user_role: str,
    access_grants: list | None,
    resource_type: str,
    *,
    db: AsyncSession | None = None,
) -> list | None:
    """Filter initial sharing by the resource policy when creating an item."""
    if resource_type not in _SHARING_PERMISSION_KEYS:
        raise ValueError(f'Unsupported sharing resource type: {resource_type}')
    sharing_permission_key, public_permission_key, anyone_permission_key = _SHARING_PERMISSION_KEYS[resource_type]

    if not access_grants:
        return access_grants

    access_grants = normalize_access_grants(access_grants)
    # Unsupported audiences are forbidden even for admins.
    if anyone_permission_key is None:
        access_grants = strip_anyone_access_grants(access_grants)
    if public_permission_key is None:
        access_grants = [
            grant for grant in access_grants if (grant['principal_type'], grant['principal_id']) != ('user', '*')
        ]
    # Machine templates are admin-configured and checked in memory against groups only.
    if resource_type in ('machine', 'terminal'):
        access_grants = [grant for grant in access_grants if grant['principal_type'] != 'team']

    if user_role == 'admin' or not access_grants:
        return access_grants

    permissions = await get_permissions(user_id, default_permissions, db=db)

    def allowed(key: str | None) -> bool:
        if key is None:
            return False
        section, name = key.split('.')
        return bool(permissions.get(section, {}).get(name, False))

    if sharing_permission_key and not allowed(sharing_permission_key):
        return []

    allowed_audiences = {
        'anyone': allowed(anyone_permission_key),
        'public': allowed(public_permission_key),
        'user': allowed('access_grants.allow_users'),
        'group': allowed('access_grants.allow_groups'),
        'team': allowed('access_grants.allow_teams'),
    }
    return [
        grant
        for grant in access_grants
        if allowed_audiences[
            'public' if (grant['principal_type'], grant['principal_id']) == ('user', '*') else grant['principal_type']
        ]
    ]


async def validate_access_grants(
    default_permissions: dict[str, Any],
    user_id: str,
    user_role: str,
    access_grants: list,
    resource_type: str,
    *,
    db: AsyncSession | None = None,
) -> list:
    """Reject unauthorized sharing changes before replacing any stored grants."""
    grants = normalize_access_grants(access_grants)
    if resource_type in ('machine', 'terminal') and any(grant['permission'] != 'read' for grant in grants):
        raise HTTPException(400, 'Template access grants must be read-only')
    allowed = await filter_allowed_access_grants(default_permissions, user_id, user_role, grants, resource_type, db=db)
    if len(allowed) != len(grants):
        raise HTTPException(403, 'You do not have permission to share with the requested audience')
    return allowed


async def get_model_info(request: HTTPConnection, model_id: str) -> 'ModelModel | None':
    """The saved model for an id, skipping a preset hidden by a base model with the same id."""
    from open_webui.models.models import Models
    from open_webui.utils.models import get_all_models

    model_info = await Models.get_model_by_id(model_id)
    if model_info and model_info.base_model_id:
        if not request.app.state.MODELS:
            await get_all_models(request, user=getattr(request.state, 'user', None))
        model = request.app.state.MODELS.get(model_id)
        if model and not model.get('preset'):
            return None
    return model_info


async def has_base_model_access(
    user_id: str,
    model_info,
    *,
    user_role: str | None = None,
    user_group_ids: set[str] | None = None,
    db=None,
) -> bool:
    """
    Walk the ``base_model_id`` chain and verify the caller has read access
    at every hop.

    A base model without a ``model`` table row is admin-only, matching how
    unregistered models are treated for direct use (``get_filtered_models``
    hides them from non-admins and ``check_model_access`` rejects them), so
    a shared preset cannot be used to reach a base model the caller could
    not use directly.  Returns ``False`` the moment any hop denies access.
    """
    from open_webui.models.access_grants import AccessGrants
    from open_webui.models.models import Models

    base_model_id = getattr(model_info, 'base_model_id', None)
    seen = {model_info.id}
    while base_model_id and base_model_id not in seen:
        seen.add(base_model_id)
        base_model_info = await Models.get_model_by_id(base_model_id, db=db)
        # Only a base model's own row grants access to it.
        if base_model_info is None or base_model_info.base_model_id:
            if user_role != 'admin':
                log.warning(
                    'Model access denied: user_id=%r model_id=%r base_model_id=%r reason=base_model_unregistered',
                    user_id,
                    model_info.id,
                    base_model_id,
                )
            return user_role == 'admin'
        if not (
            user_id == base_model_info.user_id
            or await AccessGrants.has_access(
                user_id=user_id,
                resource_type='model',
                resource_id=base_model_info.id,
                permission='read',
                user_group_ids=user_group_ids,
                db=db,
            )
        ):
            log.warning(
                'Model access denied: user_id=%r model_id=%r base_model_id=%r reason=base_model_read_denied',
                user_id,
                model_info.id,
                base_model_id,
            )
            return False
        base_model_id = getattr(base_model_info, 'base_model_id', None)
    return True


async def check_model_access(
    user: UserModel,
    model_info,
    bypass_filter: bool = False,
) -> None:
    """
    Enforce per-model read access for the given user.

    Raises HTTPException(403) if the user is not authorized.
    Skips the read access checks if bypass_filter is True.

    Args:
        user: The authenticated user.
        model_info: The model record from await Models.get_model_by_id(),
                    or None if the model is not registered.
        bypass_filter: If True, skip the read access checks (used by
                       internal callers and BYPASS_MODEL_ACCESS_CONTROL).
    """
    from fastapi import HTTPException

    if model_info:
        if not model_info.is_active:
            log.warning(
                'Model access denied: user_id=%r model_id=%r reason=model_inactive',
                user.id,
                model_info.id,
            )
            raise HTTPException(status_code=403, detail='Model not found')

        if model_info.base_model_id:
            from open_webui.models.models import Models

            base_model_info = await Models.get_model_by_id(model_info.base_model_id)
            # Only a base model's own row switches it off.
            if base_model_info and not base_model_info.base_model_id and not base_model_info.is_active:
                log.warning(
                    'Model access denied: user_id=%r model_id=%r base_model_id=%r reason=base_model_inactive',
                    user.id,
                    model_info.id,
                    model_info.base_model_id,
                )
                raise HTTPException(status_code=403, detail='Model not found')

    if bypass_filter:
        return

    if model_info:
        # Enforce for every non-admin role (including pending); never fail open.
        if user.role != 'admin':
            from open_webui.models.access_grants import AccessGrants

            user_group_ids = {
                group.id for group in await Groups.get_groups_by_member_id(user.id, include_inherited=True)
            }
            if not (
                user.id == model_info.user_id
                or await AccessGrants.has_access(
                    user_id=user.id,
                    resource_type='model',
                    resource_id=model_info.id,
                    permission='read',
                    user_group_ids=user_group_ids,
                )
            ):
                log.warning(
                    'Model access denied: user_id=%r model_id=%r reason=model_read_denied',
                    user.id,
                    model_info.id,
                )
                raise HTTPException(status_code=403, detail='Model not found')

            # Enforce access on chained base models
            if not await has_base_model_access(user.id, model_info, user_role=user.role, user_group_ids=user_group_ids):
                raise HTTPException(status_code=403, detail='Model not found')
    else:
        if user.role != 'admin':
            log.warning('Model access denied: user_id=%r reason=model_unregistered', user.id)
            raise HTTPException(status_code=403, detail='Model not found')


async def resolve_model_id(request: HTTPConnection, user: UserModel, model_id: str) -> str:
    """Enforce access to a model and return the id to request, which is the base model's for a workspace model."""
    model_info = await get_model_info(request, model_id)
    await check_model_access(user, model_info, BYPASS_MODEL_ACCESS_CONTROL)
    if model_info and model_info.base_model_id:
        return model_info.base_model_id
    return model_id
