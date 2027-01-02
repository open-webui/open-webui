import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from open_webui.constants import ERROR_MESSAGES
from open_webui.events import EVENTS, publish_event
from open_webui.internal.db import get_async_session
from open_webui.models.access_grants import AccessGrant
from open_webui.models.config import Config
from open_webui.models.folders import Folder, sanitize_folder_data
from open_webui.models.knowledge import Knowledge
from open_webui.models.models import Model
from open_webui.models.prompts import Prompt
from open_webui.models.skills import Skill
from open_webui.models.teams import (
    TeamForm,
    TeamInfoResponse,
    TeamMember,
    TeamMemberListResponse,
    TeamMembershipError,
    TeamResponse,
    TeamRole,
    Teams,
    descendant_teams,
    team_chain_ids,
    team_permission,
)
from open_webui.models.tools import Tool
from open_webui.utils.access_control import has_permission
from open_webui.utils.auth import get_admin_user, get_verified_user
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger(__name__)

router = APIRouter()


async def check_teams_enabled():
    if not await Config.get('teams.enable'):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ERROR_MESSAGES.NOT_FOUND)


async def require_team(
    id: str,
    user,
    db,
    *,
    owner: bool = False,
    permission: Optional[str] = None,
    visible: bool = False,
    writable: bool = False,
) -> TeamResponse:
    """Return the team for a member or owner; owners of a parent team and admins act as owners.
    A permission (TeamPermissions) takes an owner unless the owners opened it to all members.
    With visible, anyone who can see the team (a public one) gets it too. Others get a 404."""
    team = await Teams.get_team_response(id, user.id, db=db)
    if team is not None and permission:
        owner = team_permission(team, permission) == 'owner'
    allowed = team is not None and (user.role == 'admin' or (team.role == 'owner' if owner else team.role is not None))
    if not allowed and visible and team is not None and not owner:
        allowed = await Teams.can_see_team(id, user.id, db=db)
    if not allowed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ERROR_MESSAGES.NOT_FOUND)
    if writable and team.archived_at:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail='This team is archived. Restore it to make changes.'
        )
    return team


async def require_parent_owner(parent_id: Optional[str], user, db) -> None:
    """Placing a team under a parent takes owning that parent too."""
    if parent_id:
        await require_team(parent_id, user, db, owner=True, writable=True)


async def require_member_management(id: Optional[str], user_ids: set[str], user, db: AsyncSession) -> None:
    """Adding people takes member management in every private team they newly join."""
    for team_id in await team_chain_ids(db, id):
        team = await Teams.get_team_by_id(team_id, db=db)
        if team.is_private and user_ids - await Teams.get_user_ids_by_team_ids([team_id], db=db):
            await require_team(team_id, user, db, permission='manage_members')


class UserIdsForm(BaseModel):
    user_ids: list[str] = []


class MemberRoleForm(UserIdsForm):
    role: TeamRole


@router.get('/', response_model=list[TeamResponse], dependencies=[Depends(check_teams_enabled)])
async def get_teams(
    archived: bool = False, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    return await Teams.get_teams_by_member_id(user.id, db=db, archived=archived)


@router.post('/create', response_model=TeamResponse, dependencies=[Depends(check_teams_enabled)])
async def create_team(
    request: Request,
    form_data: TeamForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    if user.role != 'admin' and not await has_permission(
        user.id, 'features.teams', await Config.get('user.permissions'), db=db
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.UNAUTHORIZED)

    await require_parent_owner(form_data.parent_id, user, db)
    try:
        team = await Teams.insert_new_team(user.id, form_data, db=db)
    except TeamMembershipError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    await publish_event(request, EVENTS.TEAM_CREATED, actor=user, subject_id=team.id, data={'name': team.name})
    return await Teams.get_team_response(team.id, user.id, db=db)


@router.get('/all', response_model=list[TeamResponse], dependencies=[Depends(check_teams_enabled)])
async def get_all_teams(user=Depends(get_admin_user), db: AsyncSession = Depends(get_async_session)):
    return await Teams.get_all_teams(db=db)


@router.get('/joinable', response_model=list[TeamResponse], dependencies=[Depends(check_teams_enabled)])
async def get_joinable_teams(user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    return await Teams.get_joinable_teams(user.id, db=db)


@router.get('/id/{id}', response_model=TeamResponse, dependencies=[Depends(check_teams_enabled)])
async def get_team_by_id(id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    return await require_team(id, user, db, visible=True)


@router.get('/id/{id}/info', response_model=TeamInfoResponse, dependencies=[Depends(check_teams_enabled)])
async def get_team_info_by_id(id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    team = await Teams.get_team_by_id(id, db=db)
    if not team:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ERROR_MESSAGES.NOT_FOUND)
    return TeamInfoResponse(id=team.id, name=team.name, meta=team.meta)


@router.get('/id/{id}/members', response_model=TeamMemberListResponse, dependencies=[Depends(check_teams_enabled)])
async def get_team_members(
    id: str,
    query: str = '',
    page: int = Query(default=1, ge=1),
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    await require_team(id, user, db, visible=True)
    return await Teams.get_team_members(id, query=query, page=page, db=db)


# What is shared with a team, by resource type: (table, extra columns returned with id and name).
TEAM_ITEM_TYPES = {
    'folder': (Folder, {'icon': lambda row: (sanitize_folder_data(row.meta) or {}).get('icon')}),
    'model': (Model, {'profile_image_url': lambda row: (row.meta or {}).get('profile_image_url')}),
    'knowledge': (Knowledge, {}),
    'prompt': (Prompt, {'command': lambda row: row.command}),
    'tool': (Tool, {}),
    'skill': (Skill, {}),
}


@router.get('/id/{id}/items', dependencies=[Depends(check_teams_enabled)])
async def get_team_items(id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)):
    current = await require_team(id, user, db)
    grants = (
        await db.execute(
            select(AccessGrant.resource_type, AccessGrant.resource_id)
            .where(AccessGrant.principal_type == 'team', AccessGrant.principal_id == id)
            .distinct()
        )
    ).all()

    items = {}
    for resource_type, (table, extra) in TEAM_ITEM_TYPES.items():
        ids = [resource_id for grant_type, resource_id in grants if grant_type == resource_type]
        rows = (
            (await db.execute(select(table).where(table.id.in_(ids)).order_by(table.name))).scalars().all()
            if ids
            else []
        )
        items[resource_type] = [
            {'id': row.id, 'name': row.name, **{key: get(row) for key, get in extra.items()}} for row in rows
        ]
    # Pins in the owners' order, keeping only those still shared with the team.
    team = await Teams.get_team_by_id(id, db=db)
    shared = {(kind, item['id']): item for kind in TEAM_ITEM_TYPES for item in items[kind]}
    items['pinned'] = [
        {**shared[(pin['type'], pin['id'])], 'type': pin['type']}
        for pin in ((team.data or {}).get('pinned') or [])
        if (pin.get('type'), pin.get('id')) in shared
    ]
    # Sub-teams are listed, not merged: their items stay on their own pages.
    member_team_ids = await Teams.get_team_ids_by_member_id(user.id, db=db)
    items['team'] = [
        {'id': team.id, 'name': team.name, 'meta': team.meta, 'member_count': team.member_count}
        for team in await Teams.get_sub_teams(id, db=db)
        if not team.is_private or team.id in member_team_ids or user.role == 'admin' or current.role == 'owner'
    ]
    return items


@router.post('/id/{id}/update', response_model=TeamResponse, dependencies=[Depends(check_teams_enabled)])
async def update_team_by_id(
    request: Request,
    id: str,
    form_data: TeamForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    current = await require_team(id, user, db, writable=True)
    moved = 'parent_id' in form_data.model_fields_set and form_data.parent_id != current.parent_id
    if user.role != 'admin' and current.role != 'owner':
        # Members change only what the owners opened to them; moving and permissions stay with owners.
        settings_changed = (
            form_data.name != current.name
            or (form_data.description or '') != (current.description or '')
            or ('identifier' in form_data.model_fields_set and form_data.identifier != current.identifier)
            or (form_data.meta is not None and form_data.meta.get('icon') != (current.meta or {}).get('icon'))
        )
        pins_changed = 'data' in form_data.model_fields_set and form_data.data != current.data
        changes = {'manage_team': settings_changed, 'manage_pins': pins_changed}
        if (
            moved
            or (form_data.is_private is not None and form_data.is_private != current.is_private)
            or form_data.permissions is not None
            or any(changed and team_permission(current, key) != 'member' for key, changed in changes.items())
        ):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
    if moved:
        await require_parent_owner(form_data.parent_id, user, db)
        members = await Teams.get_user_ids_by_team_ids([id], db=db)
        await require_member_management(form_data.parent_id, members, user, db)
    try:
        team = await Teams.update_team_by_id(id, form_data, db=db)
    except TeamMembershipError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    await publish_event(
        request,
        EVENTS.TEAM_UPDATED,
        actor=user,
        subject_id=id,
        data={'name': team.name, 'parent_id': team.parent_id},
    )
    return await Teams.get_team_response(id, user.id, db=db)


@router.post('/id/{id}/members/add', response_model=TeamResponse, dependencies=[Depends(check_teams_enabled)])
async def add_team_members(
    request: Request,
    id: str,
    form_data: UserIdsForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    await require_team(id, user, db, permission='manage_members', writable=True)
    await require_member_management(id, set(form_data.user_ids), user, db)
    added = await Teams.add_members(id, form_data.user_ids, invited_by=user.id, db=db)
    if added:
        await publish_event(request, EVENTS.TEAM_MEMBER_ADDED, actor=user, subject_id=id, data={'user_ids': added})
    return await Teams.get_team_response(id, user.id, db=db)


@router.post('/id/{id}/join', response_model=TeamResponse, dependencies=[Depends(check_teams_enabled)])
async def join_team_by_id(
    request: Request, id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    # Anyone who can see a team can join it; joining also joins the teams above it.
    team = await require_team(id, user, db, visible=True, writable=True)
    if team.role is None and await Teams.add_members(id, [user.id], db=db):
        await publish_event(request, EVENTS.TEAM_MEMBER_ADDED, actor=user, subject_id=id, data={'user_ids': [user.id]})
    return await Teams.get_team_response(id, user.id, db=db)


@router.post(
    '/id/{id}/members/remove', response_model=Optional[TeamResponse], dependencies=[Depends(check_teams_enabled)]
)
async def remove_team_members(
    request: Request,
    id: str,
    form_data: UserIdsForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    # Any member may remove themselves (leave). Removing others takes member management,
    # and only owners remove owners.
    leaving = form_data.user_ids == [user.id]
    team = await require_team(id, user, db, permission=None if leaving else 'manage_members', writable=True)
    if not leaving and user.role != 'admin' and team.role != 'owner':
        for user_id in form_data.user_ids:
            if await Teams.is_team_owner(id, user_id, db=db):
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=ERROR_MESSAGES.ACCESS_PROHIBITED)
        if form_data.user_ids:
            below = descendant_teams([id])
            rows = (
                await db.execute(
                    select(TeamMember.team_id, TeamMember.role)
                    .where(
                        TeamMember.team_id.in_(select(below.c.team_id)),
                        TeamMember.team_id != id,
                        TeamMember.user_id.in_(form_data.user_ids),
                    )
                    .distinct()
                )
            ).all()
            for sub_team_id, role in rows:
                if role == 'owner':
                    await require_team(sub_team_id, user, db, owner=True)
                else:
                    await require_team(sub_team_id, user, db, permission='manage_members')
    try:
        removed = await Teams.remove_members(id, form_data.user_ids, db=db)
    except TeamMembershipError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    if removed:
        await publish_event(request, EVENTS.TEAM_MEMBER_REMOVED, actor=user, subject_id=id, data={'user_ids': removed})
    return await Teams.get_team_response(id, user.id, db=db)


@router.post('/id/{id}/members/role', response_model=TeamResponse, dependencies=[Depends(check_teams_enabled)])
async def update_team_member_role(
    request: Request,
    id: str,
    form_data: MemberRoleForm,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    await require_team(id, user, db, owner=True, writable=True)
    try:
        changed = await Teams.set_member_role(id, form_data.user_ids, form_data.role, db=db)
    except TeamMembershipError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    if changed:
        await publish_event(
            request,
            EVENTS.TEAM_MEMBER_ROLE_UPDATED,
            actor=user,
            subject_id=id,
            data={'user_ids': changed, 'role': form_data.role},
        )
    return await Teams.get_team_response(id, user.id, db=db)


async def set_team_archived(request: Request, id: str, user, db, archived: bool):
    await require_team(id, user, db, owner=True)
    try:
        team = await Teams.set_archived(id, user.id if archived else None, db=db)
    except TeamMembershipError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    await publish_event(
        request,
        EVENTS.TEAM_ARCHIVED if archived else EVENTS.TEAM_RESTORED,
        actor=user,
        subject_id=id,
        data={'name': team.name},
    )
    return await Teams.get_team_response(id, user.id, db=db)


@router.post('/id/{id}/archive', response_model=TeamResponse, dependencies=[Depends(check_teams_enabled)])
async def archive_team_by_id(
    request: Request, id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    return await set_team_archived(request, id, user, db, archived=True)


@router.post('/id/{id}/restore', response_model=TeamResponse, dependencies=[Depends(check_teams_enabled)])
async def restore_team_by_id(
    request: Request, id: str, user=Depends(get_verified_user), db: AsyncSession = Depends(get_async_session)
):
    return await set_team_archived(request, id, user, db, archived=False)


@router.delete('/id/{id}/delete', response_model=bool, dependencies=[Depends(check_teams_enabled)])
async def delete_team_by_id(
    request: Request,
    id: str,
    user=Depends(get_verified_user),
    db: AsyncSession = Depends(get_async_session),
):
    team = await require_team(id, user, db, owner=True)
    result = await Teams.delete_team_by_id(id, db=db)
    if result:
        await publish_event(request, EVENTS.TEAM_DELETED, actor=user, subject_id=id, data={'name': team.name})
    return result
