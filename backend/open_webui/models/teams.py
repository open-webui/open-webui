import re
import time
import uuid
from typing import Literal, Optional

from open_webui.internal.db import Base, get_async_db_context
from open_webui.models.access_grants import AccessGrant
from open_webui.models.groups import hierarchy_transaction, refresh_group_sessions
from open_webui.models.users import User
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
    and_,
    delete,
    func,
    or_,
    select,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession

# Team DB Schema


class Team(Base):
    __tablename__ = 'team'

    id = Column(Text, primary_key=True)
    parent_id = Column(
        Text, ForeignKey('team.id', name='fk_team_parent', ondelete='SET NULL'), nullable=True, index=True
    )
    user_id = Column(Text, nullable=False)

    name = Column(Text, nullable=False)
    # A short key like OWUI, unique across teams (see IDENTIFIER_PATTERN).
    identifier = Column(Text, nullable=True, unique=True)
    description = Column(Text, nullable=True)

    # A private team is invite-only; a public one can be found and joined (see is_visible).
    is_private = Column(Boolean, nullable=False, default=True)
    # The lowest team role allowed for each action owners can open to members (TeamPermissions).
    permissions = Column(JSON, nullable=True)
    data = Column(JSON, nullable=True)
    meta = Column(JSON, nullable=True)

    created_at = Column(BigInteger, nullable=False)
    updated_at = Column(BigInteger, nullable=False)

    # An archived team is read-only and hidden from team lists until restored.
    archived_at = Column(BigInteger, nullable=True)
    archived_by = Column(Text, nullable=True)

    # Deletes are immediate for now; these are set once deleted teams get a grace period.
    deleted_at = Column(BigInteger, nullable=True)
    deleted_by = Column(Text, nullable=True)


class TeamModel(BaseModel):
    id: str
    parent_id: Optional[str] = None
    user_id: str

    name: str
    identifier: Optional[str] = None
    description: Optional[str] = None

    is_private: bool = True
    permissions: Optional[dict] = None
    data: Optional[dict] = None
    meta: Optional[dict] = None

    created_at: int  # timestamp in epoch
    updated_at: int  # timestamp in epoch

    archived_at: Optional[int] = None
    archived_by: Optional[str] = None
    deleted_at: Optional[int] = None
    deleted_by: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class TeamMember(Base):
    __tablename__ = 'team_member'
    __table_args__ = (
        UniqueConstraint('team_id', 'user_id', name='uq_team_member_team_user'),
        Index('ix_team_member_user_id_team_id', 'user_id', 'team_id'),
    )

    id = Column(Text, primary_key=True)
    team_id = Column(Text, ForeignKey('team.id', ondelete='CASCADE'), nullable=False)
    user_id = Column(Text, nullable=False)
    role = Column(Text, nullable=False, default='member')
    # 'joined' or 'invited', as on channel_member. Every write sets 'joined'; there is no invite flow yet.
    status = Column(Text, nullable=True, default='joined')
    invited_at = Column(BigInteger, nullable=True)
    invited_by = Column(Text, nullable=True)
    created_at = Column(BigInteger, nullable=False)
    updated_at = Column(BigInteger, nullable=False)


class TeamMemberModel(BaseModel):
    id: str
    team_id: str
    user_id: str
    role: str
    status: Optional[str] = None
    invited_at: Optional[int] = None
    invited_by: Optional[str] = None
    created_at: int
    updated_at: int

    model_config = ConfigDict(from_attributes=True)


# Invited rows never count: not for access, roles, lists or counts.
JOINED = or_(TeamMember.status.is_(None), TeamMember.status != 'invited')

ACTIVE_USER = and_(User.archived_at.is_(None), User.role != 'pending')

# Forms

TeamRole = Literal['member', 'owner']

# What can be pinned to a team's Overview: the kinds of item that can be shared with a team.
PIN_TYPES = ('folder', 'model', 'knowledge', 'prompt', 'tool', 'skill')


class TeamPermissions(BaseModel):
    """What owners may open to all members, each set to the lowest team role allowed, as Linear's team
    securitySettings are. Unset means owners only; archiving, deleting, moving and roles stay with owners."""

    manage_team: Optional[TeamRole] = None
    manage_pins: Optional[TeamRole] = None
    manage_members: Optional[TeamRole] = None


def team_permission(team: TeamModel, permission: str) -> TeamRole:
    return (team.permissions or {}).get(permission) or 'owner'


# Linear doesn't publish its team identifier rules, so these follow Jira's project keys: an uppercase
# letter, then uppercase letters, digits or underscores, 2 to 10 characters in all.
IDENTIFIER_PATTERN = re.compile(r'[A-Z][A-Z0-9_]{1,9}')


class TeamForm(BaseModel):
    name: str
    identifier: Optional[str] = None
    description: Optional[str] = None
    parent_id: Optional[str] = None
    is_private: Optional[bool] = None
    # Updates change only the permissions sent; the others keep their value.
    permissions: Optional[TeamPermissions] = None
    data: Optional[dict] = None
    meta: Optional[dict] = None

    @field_validator('name')
    @classmethod
    def validate_name(cls, name: str) -> str:
        name = name.strip()
        if not name:
            raise ValueError('Team name cannot be empty.')
        return name

    @field_validator('identifier')
    @classmethod
    def validate_identifier(cls, identifier: Optional[str]) -> Optional[str]:
        # The format is checked with uniqueness (check_identifier), so both errors read as plain messages.
        return (identifier or '').strip().upper() or None

    @field_validator('data')
    @classmethod
    def validate_data(cls, data: Optional[dict]) -> Optional[dict]:
        # Team settings; for now only the Overview's pins, as an ordered list of {type, id}.
        if data is None:
            return None
        pinned, seen = [], set()
        for pin in data.get('pinned') or []:
            if not isinstance(pin, dict) or pin.get('type') not in PIN_TYPES or not isinstance(pin.get('id'), str):
                continue
            key = (pin['type'], pin['id'])
            if key not in seen:
                seen.add(key)
                pinned.append({'type': pin['type'], 'id': pin['id']})
        return {'pinned': pinned}

    @field_validator('meta')
    @classmethod
    def validate_meta(cls, meta: Optional[dict]) -> Optional[dict]:
        # Only the icon is stored; anything else a client sends is dropped.
        if meta is None:
            return None
        icon = meta.get('icon')
        return {'icon': icon if isinstance(icon, str) and icon else None}


class TeamResponse(TeamModel):
    member_count: int = 0
    # The caller's role: 'owner' also when they own an ancestor team; None when they are not a member.
    role: Optional[str] = None


class TeamInfoResponse(BaseModel):
    id: str
    name: str
    meta: Optional[dict] = None


class TeamMemberUserResponse(BaseModel):
    id: str
    name: str
    email: str
    role: str
    archived_at: Optional[int] = None


class TeamMemberListResponse(BaseModel):
    items: list[TeamMemberUserResponse] = []
    total: int = 0


class TeamMembershipError(ValueError):
    pass


def member_count():
    return (
        select(func.count(TeamMember.id))
        .join(User, User.id == TeamMember.user_id)
        .where(TeamMember.team_id == Team.id, JOINED, User.archived_at.is_(None))
        .correlate(Team)
        .scalar_subquery()
        .label('member_count')
    )


def ancestor_teams(team_ids):
    """These teams and every team above them. UNION also terminates on externally introduced cycles."""
    chain = select(Team.id.label('team_id')).where(Team.id.in_(team_ids)).cte(recursive=True)
    return chain.union(select(Team.parent_id).join(chain, Team.id == chain.c.team_id).where(Team.parent_id.isnot(None)))


def descendant_teams(team_ids):
    """These teams and every team below them."""
    chain = select(Team.id.label('team_id')).where(Team.id.in_(team_ids)).cte(recursive=True)
    return chain.union(select(Team.id).join(chain, Team.parent_id == chain.c.team_id))


def active_owners(team_ids: list[str]):
    return (
        select(TeamMember.team_id, TeamMember.user_id)
        .join(User, User.id == TeamMember.user_id)
        .where(TeamMember.team_id.in_(team_ids), TeamMember.role == 'owner', JOINED, ACTIVE_USER)
    )


async def check_owner_remains(
    db, team_id: str, removed: frozenset[str] = frozenset(), demoted: frozenset[str] = frozenset()
) -> None:
    """Raise before writing when this would leave a top-level team without an owner.
    A sub-team is owned through its parent, so it may have no owner of its own."""
    team = await db.get(Team, team_id)
    if team is None or team.parent_id:
        return
    owners = {user_id for _, user_id in await db.execute(active_owners([team_id]))}
    if owners and owners <= (removed | demoted):
        raise TeamMembershipError('A team needs at least one owner. Make someone else an owner first.')


async def add_to_teams(
    db, team_ids, user_ids: set[str], now: int, role: str = 'member', invited_by: Optional[str] = None
) -> set[str]:
    """Add users to these teams where they are missing. Returns the users added anywhere."""
    if not user_ids:
        return set()
    team_ids = list(team_ids)
    rows = (
        await db.execute(
            select(TeamMember.team_id, TeamMember.user_id, TeamMember.status).where(
                TeamMember.team_id.in_(team_ids), TeamMember.user_id.in_(user_ids)
            )
        )
    ).all()
    existing = {(tid, uid) for tid, uid, _ in rows}
    invited = [(tid, uid) for tid, uid, status in rows if status == 'invited']
    for tid, uid in invited:
        await db.execute(
            update(TeamMember)
            .where(TeamMember.team_id == tid, TeamMember.user_id == uid)
            .values(status='joined', updated_at=now)
        )
    missing = [(tid, uid) for tid in team_ids for uid in user_ids if (tid, uid) not in existing]
    db.add_all(
        [
            TeamMember(
                id=str(uuid.uuid4()),
                team_id=tid,
                user_id=uid,
                role=role,
                status='joined',
                invited_at=now if invited_by and uid != invited_by else None,
                invited_by=invited_by if invited_by and uid != invited_by else None,
                created_at=now,
                updated_at=now,
            )
            for tid, uid in missing
        ]
    )
    changed = missing + invited
    if changed:
        await db.execute(update(Team).where(Team.id.in_({tid for tid, _ in changed})).values(updated_at=now))
    return {uid for _, uid in changed}


async def team_chain_ids(db, team_id: str) -> list[str]:
    chain = ancestor_teams([team_id])
    return list((await db.execute(select(chain.c.team_id))).scalars())


def is_visible(team, teams_by_id: dict, member_team_ids: set[str]) -> bool:
    """Members see their team. Others see it while it and every team above it, up to one they are in, is public
    and active: a private team hides everything inside it."""
    seen = set()
    while team is not None and team.id not in seen:
        seen.add(team.id)
        if team.id in member_team_ids:
            return True
        if team.is_private or team.archived_at:
            return False
        team = teams_by_id.get(team.parent_id)
    return True


async def check_identifier(db, identifier: Optional[str], team_id: Optional[str] = None) -> None:
    if identifier is None:
        return
    if not IDENTIFIER_PATTERN.fullmatch(identifier):
        raise TeamMembershipError('An identifier starts with a letter and has 2 to 10 letters, digits or underscores.')
    taken = select(Team.id).where(Team.identifier == identifier)
    if team_id:
        taken = taken.where(Team.id != team_id)
    if (await db.execute(taken.limit(1))).first():
        raise TeamMembershipError(f'Another team already uses the identifier {identifier}.')


class TeamsTable:
    async def insert_new_team(self, user_id: str, form_data: TeamForm, db: Optional[AsyncSession] = None) -> TeamModel:
        """Create a team owned by its creator. Under a parent, the creator also joins every ancestor."""
        now = int(time.time())
        async with hierarchy_transaction() as db:
            if form_data.parent_id and not await db.get(Team, form_data.parent_id):
                raise TeamMembershipError('Parent team not found.')
            await check_identifier(db, form_data.identifier)
            team = Team(
                id=str(uuid.uuid4()),
                parent_id=form_data.parent_id,
                user_id=user_id,
                name=form_data.name,
                identifier=form_data.identifier,
                description=form_data.description,
                is_private=form_data.is_private is not False,
                permissions=form_data.permissions.model_dump(exclude_unset=True) if form_data.permissions else None,
                data=form_data.data,
                meta=form_data.meta,
                created_at=now,
                updated_at=now,
            )
            db.add(team)
            await db.flush()
            await add_to_teams(db, [team.id], {user_id}, now, role='owner')
            joined = (
                await add_to_teams(db, await team_chain_ids(db, form_data.parent_id), {user_id}, now)
                if form_data.parent_id
                else set()
            )
            result = TeamModel.model_validate(team)
        await refresh_group_sessions(joined)
        return result

    async def get_team_by_id(self, id: str, db: Optional[AsyncSession] = None) -> Optional[TeamModel]:
        async with get_async_db_context(db) as db:
            team = await db.get(Team, id)
            return TeamModel.model_validate(team) if team else None

    async def is_team_owner(self, team_id: str, user_id: str, db: Optional[AsyncSession] = None) -> bool:
        """Owners of a team are its own owners and the owners of every team above it."""
        async with get_async_db_context(db) as db:
            chain = ancestor_teams([team_id])
            return (
                await db.execute(
                    select(TeamMember.id)
                    .where(
                        TeamMember.user_id == user_id,
                        TeamMember.role == 'owner',
                        JOINED,
                        TeamMember.team_id.in_(select(chain.c.team_id)),
                    )
                    .limit(1)
                )
            ).first() is not None

    async def get_team_response(
        self, id: str, user_id: str, db: Optional[AsyncSession] = None
    ) -> Optional[TeamResponse]:
        async with get_async_db_context(db) as db:
            role = select(TeamMember.role).where(TeamMember.team_id == Team.id, TeamMember.user_id == user_id, JOINED)
            row = (
                await db.execute(
                    select(Team, member_count(), role.correlate(Team).scalar_subquery()).where(Team.id == id)
                )
            ).first()
            if not row:
                return None
            team, count, member_role = row
            if member_role != 'owner' and await self.is_team_owner(id, user_id, db=db):
                member_role = 'owner'
            return TeamResponse(**TeamModel.model_validate(team).model_dump(), member_count=count, role=member_role)

    async def get_teams_by_member_id(
        self, user_id: str, db: Optional[AsyncSession] = None, *, archived: bool = False
    ) -> list[TeamResponse]:
        """The user's teams: active ones, or only archived ones with archived=True."""
        async with get_async_db_context(db) as db:
            owned = descendant_teams(
                select(TeamMember.team_id).where(TeamMember.user_id == user_id, TeamMember.role == 'owner', JOINED)
            )
            owned_ids = set((await db.execute(select(owned.c.team_id))).scalars())
            rows = await db.execute(
                select(Team, member_count(), TeamMember.role)
                .join(TeamMember, TeamMember.team_id == Team.id)
                .where(
                    TeamMember.user_id == user_id,
                    JOINED,
                    Team.archived_at.isnot(None) if archived else Team.archived_at.is_(None),
                )
                .order_by(func.lower(Team.name), Team.id)
            )
            return [
                TeamResponse(
                    **TeamModel.model_validate(team).model_dump(),
                    member_count=count,
                    role='owner' if team.id in owned_ids else role,
                )
                for team, count, role in rows
            ]

    async def get_sub_teams(self, id: str, db: Optional[AsyncSession] = None) -> list[TeamResponse]:
        async with get_async_db_context(db) as db:
            rows = await db.execute(
                select(Team, member_count())
                .where(Team.parent_id == id, Team.archived_at.is_(None))
                .order_by(func.lower(Team.name), Team.id)
            )
            return [
                TeamResponse(**TeamModel.model_validate(team).model_dump(), member_count=count) for team, count in rows
            ]

    async def can_see_team(self, team_id: str, user_id: str, db: Optional[AsyncSession] = None) -> bool:
        async with get_async_db_context(db) as db:
            chain = ancestor_teams([team_id])
            teams_by_id = {
                team.id: team
                for team in (await db.execute(select(Team).where(Team.id.in_(select(chain.c.team_id))))).scalars()
            }
            if team_id not in teams_by_id:
                return False
            member_team_ids = await self.get_team_ids_by_member_id(user_id, db=db)
            return is_visible(teams_by_id[team_id], teams_by_id, member_team_ids)

    async def get_all_teams(self, db: Optional[AsyncSession] = None) -> list[TeamResponse]:
        """Every team, archived ones too, for the admin Teams page."""
        async with get_async_db_context(db) as db:
            rows = (await db.execute(select(Team, member_count()).order_by(func.lower(Team.name), Team.id))).all()
            return [
                TeamResponse(**TeamModel.model_validate(team).model_dump(), member_count=count) for team, count in rows
            ]

    async def get_joinable_teams(self, user_id: str, db: Optional[AsyncSession] = None) -> list[TeamResponse]:
        """Active teams the user can see but is not in, to browse and join."""
        async with get_async_db_context(db) as db:
            rows = (
                await db.execute(
                    select(Team, member_count())
                    .where(Team.archived_at.is_(None))
                    .order_by(func.lower(Team.name), Team.id)
                )
            ).all()
            teams_by_id = {team.id: team for team, _ in rows}
            member_team_ids = await self.get_team_ids_by_member_id(user_id, db=db)
            return [
                TeamResponse(**TeamModel.model_validate(team).model_dump(), member_count=count)
                for team, count in rows
                if team.id not in member_team_ids and is_visible(team, teams_by_id, member_team_ids)
            ]

    async def get_team_ids_by_member_id(self, user_id: str, db: Optional[AsyncSession] = None) -> set[str]:
        async with get_async_db_context(db) as db:
            return set(
                (await db.execute(select(TeamMember.team_id).where(TeamMember.user_id == user_id, JOINED)))
                .scalars()
                .all()
            )

    async def get_team_ids_by_member_ids(
        self, user_ids: list[str], db: Optional[AsyncSession] = None
    ) -> dict[str, list[str]]:
        """Each user's teams in one query, as Groups.get_groups_by_member_ids does for groups."""
        team_ids = {user_id: [] for user_id in user_ids}
        if not user_ids:
            return team_ids
        async with get_async_db_context(db) as db:
            rows = await db.execute(
                select(TeamMember.user_id, TeamMember.team_id).where(TeamMember.user_id.in_(user_ids), JOINED)
            )
            for user_id, team_id in rows:
                team_ids[user_id].append(team_id)
        return team_ids

    async def get_user_ids_by_team_ids(self, team_ids: list[str], db: Optional[AsyncSession] = None) -> set[str]:
        if not team_ids:
            return set()
        async with get_async_db_context(db) as db:
            return set(
                (await db.execute(select(TeamMember.user_id).where(TeamMember.team_id.in_(team_ids), JOINED)))
                .scalars()
                .all()
            )

    async def get_team_members(
        self,
        team_id: str,
        query: str = '',
        page: int = 1,
        db: Optional[AsyncSession] = None,
    ) -> TeamMemberListResponse:
        async with get_async_db_context(db) as db:
            stmt = select(User.id, User.name, User.email, TeamMember.role, User.archived_at).join(
                TeamMember, TeamMember.user_id == User.id
            )
            stmt = stmt.where(TeamMember.team_id == team_id, JOINED)
            if query:
                stmt = stmt.where(
                    or_(User.name.icontains(query, autoescape=True), User.email.icontains(query, autoescape=True))
                )
            total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
            rows = await db.execute(
                stmt.order_by(
                    User.archived_at.is_(None).desc(), (TeamMember.role == 'owner').desc(), User.name, User.id
                )
                .offset((page - 1) * 30)
                .limit(30)
            )
            return TeamMemberListResponse(
                items=[
                    TeamMemberUserResponse(id=id, name=name, email=email, role=role, archived_at=archived_at)
                    for id, name, email, role, archived_at in rows
                ],
                total=total,
            )

    async def add_members(
        self,
        team_id: str,
        user_ids: list[str],
        invited_by: Optional[str] = None,
        db: Optional[AsyncSession] = None,
    ) -> list[str]:
        """Add existing, non-pending users to this team and to every team above it they are not in.
        Returns the IDs newly added to this team."""
        now = int(time.time())
        async with get_async_db_context(db) as db:
            valid = set((await db.execute(select(User.id).where(User.id.in_(user_ids or []), ACTIVE_USER))).scalars())
            previous = set(
                (await db.execute(select(TeamMember.user_id).where(TeamMember.team_id == team_id, JOINED))).scalars()
            )
            joined = await add_to_teams(db, await team_chain_ids(db, team_id), valid, now, invited_by=invited_by)
            await db.commit()
        await refresh_group_sessions(joined)
        return sorted(valid - previous)

    async def remove_members(self, team_id: str, user_ids: list[str], db: Optional[AsyncSession] = None) -> list[str]:
        """Remove members from this team and every team below it. Returns the IDs removed from this team."""
        async with get_async_db_context(db) as db:
            removed = list(
                (
                    await db.execute(
                        select(TeamMember.user_id).where(
                            TeamMember.team_id == team_id, TeamMember.user_id.in_(user_ids or [])
                        )
                    )
                ).scalars()
            )
            await check_owner_remains(db, team_id, removed=frozenset(removed))
            below = descendant_teams([team_id])
            await db.execute(
                delete(TeamMember).where(
                    TeamMember.team_id.in_(select(below.c.team_id)), TeamMember.user_id.in_(removed)
                )
            )
            await db.execute(update(Team).where(Team.id == team_id).values(updated_at=int(time.time())))
            await db.commit()
        await refresh_group_sessions(removed)
        return removed

    async def set_member_role(
        self, team_id: str, user_ids: list[str], role: TeamRole, db: Optional[AsyncSession] = None
    ) -> list[str]:
        """Change the role of existing members. Returns the IDs whose role changed."""
        now = int(time.time())
        async with get_async_db_context(db) as db:
            members = (
                (
                    await db.execute(
                        select(TeamMember).where(
                            TeamMember.team_id == team_id,
                            TeamMember.user_id.in_(user_ids or []),
                            TeamMember.role != role,
                        )
                    )
                )
                .scalars()
                .all()
            )
            if not members:
                return []
            if role == 'owner':
                member_ids = {member.user_id for member in members}
                active_ids = set(
                    (await db.execute(select(User.id).where(User.id.in_(member_ids), ACTIVE_USER))).scalars()
                )
                if active_ids != member_ids:
                    raise TeamMembershipError('Archived or pending users cannot be team owners.')
            if role == 'member':
                await check_owner_remains(db, team_id, demoted=frozenset(member.user_id for member in members))
            for member in members:
                member.role = role
                member.updated_at = now
            await db.execute(update(Team).where(Team.id == team_id).values(updated_at=now))
            await db.commit()
            return [member.user_id for member in members]

    async def update_team_by_id(
        self, id: str, form_data: TeamForm, db: Optional[AsyncSession] = None
    ) -> Optional[TeamModel]:
        """Update a team. A new parent must not sit below it; its members join the parent's teams."""
        now = int(time.time())
        joined = set()
        async with hierarchy_transaction() as db:
            team = await db.get(Team, id)
            if team is None:
                return None
            fields = form_data.model_fields_set
            if 'parent_id' in fields and form_data.parent_id != team.parent_id:
                parent_id = form_data.parent_id
                if parent_id:
                    if not await db.get(Team, parent_id):
                        raise TeamMembershipError('Parent team not found.')
                    below = descendant_teams([id])
                    if (await db.execute(select(below.c.team_id).where(below.c.team_id == parent_id))).first():
                        raise TeamMembershipError('A team cannot be placed under itself or one of its sub-teams.')
                    members = set(
                        (await db.execute(select(TeamMember.user_id).where(TeamMember.team_id == id, JOINED))).scalars()
                    )
                    joined = await add_to_teams(db, await team_chain_ids(db, parent_id), members, now)
                else:
                    owner = (await db.execute(active_owners([id]).limit(1))).first()
                    if owner is None:
                        raise TeamMembershipError('Make someone an owner of this team before moving it to the top.')
                team.parent_id = parent_id
            team.name = form_data.name
            if 'identifier' in fields and form_data.identifier != team.identifier:
                await check_identifier(db, form_data.identifier, id)
                team.identifier = form_data.identifier
            team.description = form_data.description
            if form_data.is_private is not None:
                team.is_private = form_data.is_private
            if form_data.permissions is not None:
                team.permissions = {
                    **(team.permissions or {}),
                    **form_data.permissions.model_dump(exclude_unset=True),
                }
            if 'data' in fields:
                team.data = form_data.data
            if form_data.meta is not None:
                team.meta = form_data.meta
            team.updated_at = now
            await db.flush()
            result = TeamModel.model_validate(team)
        await refresh_group_sessions(joined)
        return result

    async def set_archived(
        self, id: str, archived_by: Optional[str], db: Optional[AsyncSession] = None
    ) -> Optional[TeamModel]:
        """Archive a team (archived_by set) or restore it (None). As in Linear, sub-teams are archived
        before their parent, and a parent is restored before its sub-teams."""
        async with get_async_db_context(db) as db:
            team = await db.get(Team, id)
            if team is None:
                return None
            if archived_by:
                active_child = (
                    await db.execute(select(Team.id).where(Team.parent_id == id, Team.archived_at.is_(None)).limit(1))
                ).first()
                if active_child:
                    raise TeamMembershipError('Archive its sub-teams first.')
            elif team.parent_id:
                parent = await db.get(Team, team.parent_id)
                if parent is not None and parent.archived_at:
                    raise TeamMembershipError('Restore its parent team first.')
            now = int(time.time())
            team.archived_at = now if archived_by else None
            team.archived_by = archived_by
            team.updated_at = now
            await db.commit()
            await db.refresh(team)
            return TeamModel.model_validate(team)

    async def delete_team_by_id(self, id: str, db: Optional[AsyncSession] = None) -> bool:
        """Delete a team; its sub-teams move up to its parent. Sub-teams that become top-level teams
        keep their owners: the deleted team's owners, who owned them through it, become their owners."""
        now = int(time.time())
        async with hierarchy_transaction() as db:
            team = await db.get(Team, id)
            if team is None:
                return False
            members = list(
                (await db.execute(select(TeamMember.user_id).where(TeamMember.team_id == id, JOINED))).scalars()
            )
            children = list((await db.execute(select(Team.id).where(Team.parent_id == id))).scalars())
            parent_id = None if team.parent_id in children else team.parent_id
            if children and parent_id is None:
                owners = {user_id for _, user_id in await db.execute(active_owners([id]))}
                if owners:
                    owned = {team_id for team_id, _ in await db.execute(active_owners(children))}
                    for child_id in set(children) - owned:
                        await db.execute(
                            update(TeamMember)
                            .where(TeamMember.team_id == child_id, TeamMember.user_id.in_(owners))
                            .values(role='owner', updated_at=now)
                        )
                        await add_to_teams(db, [child_id], owners, now, role='owner')
            await db.execute(update(Team).where(Team.parent_id == id).values(parent_id=parent_id, updated_at=now))
            await db.execute(delete(AccessGrant).filter_by(principal_type='team', principal_id=id))
            await db.execute(delete(TeamMember).where(TeamMember.team_id == id))
            await db.execute(delete(Team).where(Team.id == id))
        await refresh_group_sessions(members)
        return True

    async def remove_user_from_all_teams(self, user_id: str, db: Optional[AsyncSession] = None) -> None:
        # Unlike leaving, deleting a user may leave a team without an owner; admins act as owners.
        async with get_async_db_context(db) as db:
            await db.execute(delete(TeamMember).where(TeamMember.user_id == user_id))
            await db.commit()


Teams = TeamsTable()
