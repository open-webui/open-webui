"""User models, Pydantic schemas, and database access layer."""

from __future__ import annotations

import datetime
import hashlib
import logging
import time
import unicodedata
import uuid
from typing import Literal, Optional
from open_webui.env import DATABASE_USER_ACTIVE_STATUS_UPDATE_INTERVAL
from open_webui.internal.db import Base, JSONField, get_async_db_context
from open_webui.utils.misc import throttle
from open_webui.utils.validate import validate_image_url
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    Date,
    String,
    Text,
    and_,
    case,
    cast,
    delete,
    exists,
    func,
    or_,
    select,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger(__name__)

# User DB Schema
# Let every name entrusted to these records find its place,
# and let no one be forgotten among the many.


class InterfaceTitleSettings(BaseModel):
    model_config = ConfigDict(extra='forbid')

    auto: bool | None = None


class InterfaceImageCompressionSize(BaseModel):
    model_config = ConfigDict(extra='forbid')

    width: int | float | Literal[''] | None = None
    height: int | float | Literal[''] | None = None


class InterfaceFloatingActionButton(BaseModel):
    model_config = ConfigDict(extra='forbid')

    id: str
    label: str
    input: bool
    prompt: str


class InterfaceSettings(BaseModel):
    """Fields owned by the Interface settings panel; not the entire user UI dict."""

    model_config = ConfigDict(extra='forbid')

    autoTags: bool | None = None
    autoFollowUps: bool | None = None
    highContrastMode: bool | None = None
    detectArtifacts: bool | None = None
    responseAutoCopy: bool | None = None
    showUsername: bool | None = None
    showUpdateToast: bool | None = None
    showChangelog: bool | None = None
    showEmojiInCall: bool | None = None
    voiceInterruption: bool | None = None
    displayMultiModelResponsesInTabs: bool | None = None
    chatFadeStreamingText: bool | None = None
    richTextInput: bool | None = None
    showFormattingToolbar: bool | None = None
    showInputSelections: bool | None = None
    insertPromptAsRichText: bool | None = None
    promptAutocomplete: bool | None = None
    insertSuggestionPrompt: bool | None = None
    keepFollowUpPrompts: bool | None = None
    insertFollowUpPrompt: bool | None = None
    regenerateMenu: bool | None = None
    enableMessageQueue: bool | None = None
    largeTextAsFile: bool | None = None
    copyFormatted: bool | None = None
    collapseCodeBlocks: bool | None = None
    renderMarkdownInUserMessages: bool | None = None
    renderMarkdownInAssistantMessages: bool | None = None
    expandDetails: bool | None = None
    collapseIntermediateSteps: bool | None = None
    chatHoverPreview: bool | None = None
    renderMarkdownInPreviews: bool | None = None
    chatBubble: bool | None = None
    widescreenMode: bool | None = None
    splitLargeChunks: bool | None = None
    scrollOnBranchChange: bool | None = None
    scrollOnResponseGeneration: bool | None = None
    temporaryChatByDefault: bool | None = None
    userLocation: bool | None = None
    showChatTitleInTab: bool | None = None
    iframeSandboxAllowScripts: bool | None = None
    iframeSandboxAllowSameOrigin: bool | None = None
    iframeSandboxAllowForms: bool | None = None
    iframeSandboxAllowDownloads: bool | None = None
    stylizedPdfExport: bool | None = None
    hapticFeedback: bool | None = None
    ctrlEnterToSend: bool | None = None
    showFloatingActionButtons: bool | None = None
    imageCompression: bool | None = None
    imageCompressionInChannels: bool | None = None

    landingPageMode: Literal['', 'chat'] | None = None
    chatDirection: Literal['LTR', 'RTL', 'auto'] | None = None
    machineFileDisplay: Literal['sidebar', 'inline'] | None = None
    defaultUploadContext: Literal['full', 'focused'] | None = None
    webSearch: Literal['always'] | None = None
    models: list[str] | None = None
    backgroundImageUrl: str | None = None
    fontFamily: str | None = None
    textScale: float | None = None
    title: InterfaceTitleSettings | None = None
    imageCompressionSize: InterfaceImageCompressionSize | None = None
    floatingActionButtons: list[InterfaceFloatingActionButton] | None = None

    @model_validator(mode='before')
    @classmethod
    def _former_machine_keys(cls, data):
        # Settings named before Terminals became Machines.
        if isinstance(data, dict) and 'terminalFileDisplay' in data:
            data = {**data}
            data.setdefault('machineFileDisplay', data.pop('terminalFileDisplay'))
        return data


class UserSettings(BaseModel):
    ui: dict | None = {}
    model_config = ConfigDict(extra='allow')
    pass


class User(Base):  # identity & profile
    """One row per registered account — profile, role, and settings."""

    __tablename__: str = 'user'  # Identity & Credentials
    id = Column(String, primary_key=True, unique=True)  # unique user id
    email = Column(String, unique=True)  # user email address
    username = Column(String(50), nullable=True)  # custom handle
    role = Column(String, default='pending')  # permissions role
    name = Column(String, nullable=False)  # display name

    # Profile
    profile_image_url = Column(Text)  # data-uri, path, or external URL
    profile_banner_image_url = Column(Text, nullable=True)
    bio = Column(Text, nullable=True)
    gender = Column(Text, nullable=True)
    date_of_birth = Column(Date, nullable=True)
    timezone = Column(String, nullable=True)

    # Online status
    presence_state = Column(String, nullable=True)
    status_emoji = Column(String, nullable=True)
    status_message = Column(Text, nullable=True)
    status_expires_at = Column(BigInteger, nullable=True)

    # Metadata
    info = Column(JSON, nullable=True)
    variables = Column(JSON, nullable=True)
    settings = Column(JSON, nullable=True)
    oauth = Column(JSON, nullable=True)
    scim = Column(JSON, nullable=True)

    # An archived user can't sign in, holds no seat and is hidden from user lists until restored.
    archived_at = Column(BigInteger, nullable=True)
    archived_by = Column(Text, nullable=True)

    # Timestamps (epoch seconds)
    last_active_at = Column(BigInteger)
    updated_at = Column(BigInteger)
    created_at = Column(BigInteger)


_DEFAULT_PROFILE_IMAGE_URL = '/api/v1/users/{user_id}/profile/image'


class UserModel(BaseModel):
    id: str

    email: str
    username: str | None = None
    role: str = 'pending'

    name: str

    profile_image_url: str | None = None
    profile_banner_image_url: str | None = None

    bio: str | None = None
    gender: str | None = None
    date_of_birth: datetime.date | None = None
    timezone: str | None = None

    presence_state: str | None = None
    status_emoji: str | None = None
    status_message: str | None = None
    status_expires_at: int | None = None

    info: dict | None = None
    variables: dict = Field(default_factory=dict, exclude=True)
    settings: UserSettings | None = None

    oauth: dict | None = None
    scim: dict | None = None

    archived_at: int | None = None
    archived_by: str | None = None

    last_active_at: int  # timestamp in epoch
    updated_at: int  # timestamp in epoch
    created_at: int  # timestamp in epoch

    model_config = ConfigDict(
        from_attributes=True,
    )

    # validation schema logic
    # Model validators
    @model_validator(mode='after')
    def _ensure_profile_image(self) -> 'UserModel':
        """Assign a generated avatar when no profile image is provided."""
        self.profile_image_url = self.profile_image_url or _DEFAULT_PROFILE_IMAGE_URL.format(user_id=self.id)
        return self

    @field_validator('variables', mode='before')
    @classmethod
    def normalize_variables(cls, value):
        return value if isinstance(value, dict) else {}


class UserStatusModel(UserModel):
    is_active: bool = False

    model_config = ConfigDict(from_attributes=True)


class ApiKey(Base):
    __tablename__ = 'api_key'

    id = Column(Text, primary_key=True, unique=True)
    user_id = Column(Text, nullable=False)
    key = Column(Text, unique=True, nullable=False)
    data = Column(JSON, nullable=True)
    expires_at = Column(BigInteger, nullable=True)
    last_used_at = Column(BigInteger, nullable=True)
    created_at = Column(BigInteger, nullable=False)
    updated_at = Column(BigInteger, nullable=False)


class ApiKeyModel(BaseModel):
    id: str
    user_id: str
    key: str
    data: dict | None = None
    expires_at: int | None = None
    last_used_at: int | None = None
    created_at: int  # timestamp in epoch
    updated_at: int  # timestamp in epoch

    model_config = ConfigDict(from_attributes=True)


MAX_API_KEYS_PER_USER = 50


def format_api_key_prefix(raw_key: str) -> str:
    """Return a masked API key preview showing only the last 4 characters."""
    if not raw_key or len(raw_key) < 7:
        return 'sk-...****'
    return f'sk-...{raw_key[-4:]}'


def _api_key_response_kwargs(row: ApiKey, now: int) -> dict:
    """Map an ApiKey ORM row to ApiKeyResponse fields without exposing the raw secret."""
    data = row.data if isinstance(row.data, dict) else {}
    raw_name = data.get('name')
    name = str(raw_name) if raw_name not in (None, '') else 'Default'
    hint = data.get('hint')
    if isinstance(hint, str) and hint:
        key_prefix = hint.replace('…', '...')
    elif isinstance(row.key, str) and row.key.startswith('sk-'):
        key_prefix = format_api_key_prefix(row.key)
    else:
        key_prefix = 'sk-...****'
    is_expired = row.expires_at is not None and row.expires_at <= now
    return {
        'id': row.id,
        'name': name,
        'key_prefix': key_prefix,
        'expires_at': row.expires_at,
        'last_used_at': row.last_used_at,
        'created_at': row.created_at,
        'updated_at': row.updated_at,
        'is_expired': is_expired,
    }


class ApiKeyCreateForm(BaseModel):
    name: str
    expires_at: int | None = None

    @field_validator('name')
    @classmethod
    def validate_name(cls, v: str) -> str:
        v = unicodedata.normalize('NFC', v)
        if any(unicodedata.category(ch) in {'Cc', 'Cf', 'Cn', 'Co', 'Cs'} for ch in v):
            raise ValueError('API key name must not contain control or format characters')
        v = v.strip()
        if not 1 <= len(v) <= 100:
            raise ValueError('API key name must be between 1 and 100 characters')
        return v

    @field_validator('expires_at')
    @classmethod
    def validate_expires_at(cls, v: int | None) -> int | None:
        if v is not None and v > 253402300799:
            raise ValueError('API key expiration timestamp exceeds maximum supported date')
        return v


class ApiKeyResponse(BaseModel):
    id: str
    name: str
    key_prefix: str
    expires_at: int | None = None
    last_used_at: int | None = None
    created_at: int
    updated_at: int
    is_expired: bool


class ApiKeyCreatedResponse(ApiKeyResponse):
    api_key: str


# Forms


class UpdateProfileForm(BaseModel):
    profile_image_url: str
    name: str
    bio: str | None = None
    gender: str | None = None
    date_of_birth: datetime.date | None = None

    @field_validator('date_of_birth')
    @classmethod
    def check_date_of_birth(cls, v: datetime.date | None) -> datetime.date | None:
        if v is not None and v > datetime.datetime.now(datetime.timezone.utc).date():
            raise ValueError('Birth date cannot be in the future')
        return v

    @field_validator('profile_image_url')
    @classmethod
    def check_profile_image_url(cls, v: str) -> str:
        return validate_image_url(v)


class UserGroupIdsModel(UserModel):
    group_ids: list[str] = []
    team_ids: list[str] = []


class UserModelResponse(UserModel):
    model_config = ConfigDict(extra='allow')


class UserListResponse(BaseModel):
    users: list[UserModelResponse]
    total: int


class UserGroupIdsListResponse(BaseModel):
    users: list[UserGroupIdsModel]
    total: int


class UserStatus(BaseModel):
    status_emoji: str | None = None
    status_message: str | None = None
    status_expires_at: int | None = None


class UserInfoResponse(UserStatus):
    id: str
    name: str
    email: str
    role: str
    profile_banner_image_url: str | None = None
    bio: str | None = None
    last_active_at: int | None = None
    timezone: str | None = None
    groups: list | None = []
    is_active: bool = False
    archived_at: int | None = None


class UserIdNameResponse(BaseModel):
    id: str
    name: str


class UserIdNameStatusResponse(UserStatus):
    id: str
    name: str
    is_active: bool | None = None
    archived_at: int | None = None


class UserInfoListResponse(BaseModel):
    users: list[UserInfoResponse]
    total: int


class UserIdNameListResponse(BaseModel):
    users: list[UserIdNameResponse]
    total: int


class UserNameResponse(BaseModel):
    id: str
    name: str
    role: str


class UserResponse(UserNameResponse):
    email: str


class UserProfileImageResponse(UserNameResponse):
    email: str
    profile_image_url: str


class UserRoleUpdateForm(BaseModel):
    id: str
    role: str


class UserUpdateForm(BaseModel):
    role: str | None = None
    name: str | None = None
    email: str | None = None
    profile_image_url: str | None = None
    password: str | None = None

    @field_validator('email')
    @classmethod
    def strip_email(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator('profile_image_url', mode='before')
    @classmethod
    def check_profile_image_url(cls, v: str | None) -> str | None:
        if v is None:
            return v
        return validate_image_url(v)


class UsersTable:
    async def insert_new_user(
        self,
        id: str,
        name: str,
        email: str,
        profile_image_url: str = '/user.png',
        role: str = 'pending',
        username: str | None = None,
        oauth: dict | None = None,
        db: AsyncSession | None = None,
    ) -> UserModel | None:
        try:
            profile_image_url = validate_image_url(profile_image_url)
        except ValueError:
            profile_image_url = '/user.png'

        async with get_async_db_context(db) as session:
            user = UserModel(
                **{
                    'id': id,
                    'email': email,
                    'name': name,
                    'role': role,
                    'profile_image_url': profile_image_url,
                    'last_active_at': int(time.time()),
                    'created_at': int(time.time()),
                    'updated_at': int(time.time()),
                    'username': username,
                    'oauth': oauth,
                }
            )
            result = User(**user.model_dump())
            session.add(result)
            await session.commit()
            return user if result else None

    # database read methods
    # Read / lookup operations
    async def get_user_by_id(
        self,
        id: str,
        db: AsyncSession | None = None,
    ) -> UserModel | None:
        """Fetch a single user by primary key."""
        async with get_async_db_context(db) as session:
            user = await session.get(User, id)
            return UserModel.model_validate(user) if user else None

    # api key auth helper
    async def get_user_by_api_key(
        self,
        api_key: str,
        db: AsyncSession | None = None,
    ) -> UserModel | None:
        """Resolve a user from an unexpired API key and update last_used_at at most once per 60s."""
        now = int(time.time())
        api_key_hash = hashlib.sha256(api_key.encode()).hexdigest()
        async with get_async_db_context(db) as session:
            result = await session.execute(
                select(User, ApiKey.id, ApiKey.last_used_at)
                .join(ApiKey, User.id == ApiKey.user_id)
                .where(
                    ApiKey.key == api_key_hash,
                    or_(ApiKey.expires_at.is_(None), ApiKey.expires_at > now),
                ),
            )
            row = result.first()
            if not row:
                return None

            user, key_id, last_used_at = row
            user_model = UserModel.model_validate(user)
            if last_used_at is None or last_used_at <= now - 60:
                try:
                    await session.execute(
                        update(ApiKey)
                        .where(
                            ApiKey.id == key_id,
                            ApiKey.key == api_key_hash,
                            or_(ApiKey.last_used_at.is_(None), ApiKey.last_used_at <= now - 60),
                        )
                        .values(last_used_at=now)
                    )
                    await session.commit()
                except Exception as e:
                    await session.rollback()
                    log.debug('Failed to update API key last_used_at: %s', e)
            return user_model

    async def get_user_by_email(
        self,
        email: str,
        db: AsyncSession | None = None,
    ) -> UserModel | None:
        """Case-insensitive email lookup using SQL lower()."""
        async with get_async_db_context(db) as session:
            email_filter = func.lower(User.email) == email.lower()
            query = select(User).where(email_filter)
            match = (await session.execute(query)).scalars().first()
            if match is None:
                return
            return UserModel.model_validate(match)
        # Context manager above always returns
        return

    # OAuth & integrations
    async def get_user_by_oauth_sub(
        self,
        provider: str,
        sub: str,
        db: AsyncSession | None = None,
    ) -> UserModel | None:
        """Look up a user by OAuth provider + subject claim."""
        sub = str(sub)
        async with get_async_db_context(db) as session:
            # Subscript, never contains(): on a JSON column contains() degrades to a substring LIKE.
            sub_expr = User.oauth[provider]['sub'].as_string()
            query = select(User).where(sub_expr == sub)
            # SQLite preserves JSON numeric type here; Postgres ->> already compares numeric JSON as text.
            if session.get_bind().dialect.name == 'sqlite' and sub.isdecimal():
                sub_int = int(sub)
                if str(sub_int) == sub and sub_int <= 2**63 - 1:
                    query = select(User).where(or_(sub_expr == sub, sub_expr == sub_int))
            row = (await session.execute(query)).scalars().first()
            return UserModel.model_validate(row) if row else None

    async def get_user_by_scim_external_id(
        self,
        provider: str,
        external_id: str,
        db: AsyncSession | None = None,
    ) -> UserModel | None:
        """Look up a user by SCIM provider + external ID."""
        async with get_async_db_context(db) as session:
            # Subscript, never contains(): on a JSON column contains() degrades to a substring LIKE.
            query = select(User).where(User.scim[provider]['external_id'].as_string() == external_id)
            row = (await session.execute(query)).scalars().first()
            return UserModel.model_validate(row) if row else None

    async def get_scim_users(
        self,
        filter: dict | None = None,
        sort: dict | None = None,
        skip: int | None = None,
        limit: int | None = None,
        db: AsyncSession | None = None,
    ) -> dict:
        async with get_async_db_context(db) as session:
            stmt = select(User).where(or_(User.oauth.cast(String) != 'null', User.scim.cast(String) != 'null'))

            if filter:
                user_id = filter.get('id')
                if user_id:
                    stmt = stmt.where(User.id == user_id)

                email = filter.get('email')
                if email is not None:
                    stmt = stmt.where(func.lower(User.email) == email.lower())

            order_by = sort.get('order_by') if sort else None
            direction = sort.get('direction') if sort else None

            if order_by == 'created_at':
                stmt = stmt.order_by(User.created_at.asc() if direction == 'asc' else User.created_at.desc())

            stmt = stmt.order_by(User.id)

            count_result = await session.execute(select(func.count()).select_from(stmt.subquery()))
            total = count_result.scalar()

            if skip is not None:
                stmt = stmt.offset(skip)
            if limit is not None:
                stmt = stmt.limit(limit)

            result = await session.execute(stmt)
            users = result.scalars().all()
            return {
                'users': [UserModel.model_validate(user) for user in users],
                'total': total,
            }

    async def get_scim_user_by_id(
        self,
        id: str,
        db: AsyncSession | None = None,
    ) -> UserModel | None:
        async with get_async_db_context(db) as session:
            stmt = select(User).where(
                User.id == id,
                or_(User.oauth.cast(String) != 'null', User.scim.cast(String) != 'null'),
            )
            user = (await session.execute(stmt)).scalars().first()
            return UserModel.model_validate(user) if user else None

    async def get_users(
        self,
        filter: dict | None = None,
        sort: dict | None = None,
        skip: int | None = None,
        limit: int | None = None,
        db: AsyncSession | None = None,
    ) -> dict:
        """Paginated user listing with optional filters and sort."""
        async with get_async_db_context(db) as session:
            # Deferred imports to avoid circular dependencies
            from open_webui.models.channels import ChannelMember
            from open_webui.models.groups import GroupMember, group_user_memberships

            # Join GroupMember so we can order by group_id when requested
            stmt = select(User)

            if filter:
                query_key = filter.get('query')
                if query_key:
                    stmt = stmt.filter(
                        or_(
                            User.name.icontains(query_key, autoescape=True),
                            User.email.icontains(query_key, autoescape=True),
                        )
                    )

                channel_id = filter.get('channel_id')
                if channel_id:
                    stmt = stmt.filter(
                        exists(
                            select(ChannelMember.id).where(
                                ChannelMember.user_id == User.id,
                                ChannelMember.channel_id == channel_id,
                            )
                        )
                    )

                user_ids = filter.get('user_ids')
                group_ids = filter.get('group_ids')

                if isinstance(user_ids, list) and isinstance(group_ids, list):
                    # If both are empty lists, return no users
                    if not user_ids and not group_ids:
                        return {'users': [], 'total': 0}

                if user_ids:
                    stmt = stmt.filter(User.id.in_(user_ids))

                if group_ids:
                    memberships = group_user_memberships(group_ids, True)
                    stmt = stmt.filter(User.id.in_(select(memberships.c.user_id)))

                archived = filter.get('archived')
                if archived is not None:
                    stmt = stmt.filter(User.archived_at.isnot(None) if archived else User.archived_at.is_(None))

                roles = filter.get('roles')
                if roles:
                    include_roles = [role for role in roles if not role.startswith('!')]
                    exclude_roles = [role[1:] for role in roles if role.startswith('!')]

                    if include_roles:
                        stmt = stmt.filter(User.role.in_(include_roles))
                    if exclude_roles:
                        stmt = stmt.filter(~User.role.in_(exclude_roles))

            order_by = sort.get('order_by') if sort else None
            direction = sort.get('direction') if sort else None

            if order_by and order_by.startswith('group_id:'):
                group_id = order_by.split(':', 1)[1]

                # Subquery that checks if the user belongs to the group
                membership_exists = exists(
                    select(GroupMember.id).where(
                        GroupMember.user_id == User.id,
                        GroupMember.group_id == group_id,
                    )
                )

                # CASE: user in group → 1, user not in group → 0
                group_sort = case((membership_exists, 1), else_=0)

                if direction == 'asc':
                    stmt = stmt.order_by(group_sort.asc(), User.name.asc())
                else:
                    stmt = stmt.order_by(group_sort.desc(), User.name.asc())

            elif order_by == 'name':
                if direction == 'asc':
                    stmt = stmt.order_by(User.name.asc())
                else:
                    stmt = stmt.order_by(User.name.desc())

            elif order_by == 'email':
                if direction == 'asc':
                    stmt = stmt.order_by(User.email.asc())
                else:
                    stmt = stmt.order_by(User.email.desc())

            elif order_by == 'created_at':
                if direction == 'asc':
                    stmt = stmt.order_by(User.created_at.asc())
                else:
                    stmt = stmt.order_by(User.created_at.desc())

            elif order_by == 'last_active_at':
                if direction == 'asc':
                    stmt = stmt.order_by(User.last_active_at.asc())
                else:
                    stmt = stmt.order_by(User.last_active_at.desc())

            elif order_by == 'updated_at':
                if direction == 'asc':
                    stmt = stmt.order_by(User.updated_at.asc())
                else:
                    stmt = stmt.order_by(User.updated_at.desc())
            elif order_by == 'role':
                if direction == 'asc':
                    stmt = stmt.order_by(User.role.asc())
                else:
                    stmt = stmt.order_by(User.role.desc())
            elif not filter:
                stmt = stmt.order_by(User.created_at.desc())

            stmt = stmt.order_by(User.id)

            # Count BEFORE pagination
            count_result = await session.execute(select(func.count()).select_from(stmt.subquery()))
            total = count_result.scalar()

            # correct pagination logic
            if skip is not None:
                stmt = stmt.offset(skip)
            if limit is not None:
                stmt = stmt.limit(limit)

            result = await session.execute(stmt)
            users = result.scalars().all()
            return {
                'users': [UserModel.model_validate(user) for user in users],
                'total': total,
            }

    async def get_users_by_group_id(self, group_id: str, db: AsyncSession | None = None) -> list[UserModel]:
        async with get_async_db_context(db) as session:
            from open_webui.models.groups import GroupMember

            result = await session.execute(
                select(User).join(GroupMember, User.id == GroupMember.user_id).filter(GroupMember.group_id == group_id)
            )
            users = result.scalars().all()
            return [UserModel.model_validate(user) for user in users]

    async def get_users_by_user_ids(self, user_ids: list[str], db: AsyncSession | None = None) -> list[UserStatusModel]:
        async with get_async_db_context(db) as session:
            result = await session.execute(select(User).filter(User.id.in_(user_ids)))
            users = result.scalars().all()
            return [UserModel.model_validate(user) for user in users]

    # count registered accounts: archived ones hold no seat
    async def get_num_users(self, db: AsyncSession | None = None, *, include_archived: bool = False) -> int | None:
        async with get_async_db_context(db) as session:
            stmt = select(func.count()).select_from(User)
            if not include_archived:
                stmt = stmt.where(User.archived_at.is_(None))
            result = await session.execute(stmt)
            return result.scalar()

    # check user existence
    async def has_users(self, db: AsyncSession | None = None) -> bool:
        async with get_async_db_context(db) as session:
            result = await session.execute(select(exists(select(User))))
            return result.scalar()

    async def get_first_user(self, db: AsyncSession | None = None) -> UserModel | None:
        """Return the earliest-created user (bootstrap admin detection)."""
        async with get_async_db_context(db) as session:
            # created_at has 1s resolution; admin wins ties
            admin_first = case((User.role == 'admin', 0), else_=1)
            stmt = select(User).order_by(User.created_at, admin_first, User.id).limit(1)
            row = (await session.execute(stmt)).scalars().first()
            return UserModel.model_validate(row) if row else None

    async def get_num_users_active_today(self, db: AsyncSession | None = None) -> int | None:
        async with get_async_db_context(db) as session:
            current_timestamp = int(time.time())
            today_midnight_timestamp = current_timestamp - (current_timestamp % 86400)
            result = await session.execute(
                select(func.count())
                .select_from(User)
                .where(User.archived_at.is_(None), User.last_active_at > today_midnight_timestamp)
            )
            return result.scalar()

    async def update_user_role_by_id(self, id: str, role: str, db: AsyncSession | None = None) -> UserModel | None:
        async with get_async_db_context(db) as session:
            user = await session.get(User, id)
            if not user:
                return None
            user.role = role
            await session.commit()
            return UserModel.model_validate(user)

    async def update_user_status_by_id(
        self, id: str, form_data: UserStatus, db: AsyncSession | None = None
    ) -> UserModel | None:
        async with get_async_db_context(db) as session:
            user = await session.get(User, id)
            if not user:
                return None
            for key, value in form_data.model_dump(exclude_none=True).items():
                setattr(user, key, value)
            await session.commit()
            return UserModel.model_validate(user)

    async def update_user_profile_image_url_by_id(
        self,
        id: str,
        profile_image_url: str,
        db: AsyncSession | None = None,
    ) -> UserModel | None:
        try:
            profile_image_url = validate_image_url(profile_image_url)
        except ValueError:
            profile_image_url = '/user.png'

        async with get_async_db_context(db) as session:
            user = await session.get(User, id)
            if user is None:
                return None
            user.profile_image_url = profile_image_url
            await session.commit()
            return UserModel.model_validate(user)

    @throttle(DATABASE_USER_ACTIVE_STATUS_UPDATE_INTERVAL)
    async def update_last_active_by_id(self, id: str, db: AsyncSession | None = None) -> None:
        async with get_async_db_context(db) as session:
            await session.execute(update(User).where(User.id == id).values(last_active_at=int(time.time())))
            await session.commit()

    async def update_user_oauth_by_id(
        self, id: str, provider: str, sub: str, db: AsyncSession | None = None
    ) -> UserModel | None:
        """Update or insert an OAuth provider/sub pair into the user's oauth JSON field."""
        async with get_async_db_context(db) as session:
            user = await session.get(User, id)
            if not user:
                return None
            oauth = dict(user.oauth or {})
            provider_oauth = oauth.get(provider)
            provider_oauth = dict(provider_oauth) if isinstance(provider_oauth, dict) else {}
            provider_oauth['sub'] = str(sub)
            oauth[provider] = provider_oauth
            user.oauth = oauth
            await session.commit()
            return UserModel.model_validate(user)

    async def update_user_scim_by_id(
        self,
        id: str,
        provider: str,
        external_id: str | None,
        db: AsyncSession | None = None,
    ) -> UserModel | None:
        """Update or insert a SCIM provider/external_id pair into the user's scim JSON field."""
        async with get_async_db_context(db) as session:
            user = await session.get(User, id)
            if not user:
                return None
            scim = dict(user.scim or {})
            scim[provider] = {'external_id': external_id}
            if scim != user.scim:
                user.scim = scim
                user.updated_at = int(time.time())
            await session.commit()
            return UserModel.model_validate(user)

    async def update_user_by_id(self, id: str, updated: dict, db: AsyncSession | None = None) -> UserModel | None:
        async with get_async_db_context(db) as session:
            user = await session.get(User, id)
            if not user:
                return None
            for key, value in updated.items():
                setattr(user, key, value)
            if 'email' in updated:
                from open_webui.models.auths import Auth

                await session.execute(update(Auth).where(Auth.id == id).values(email=updated['email']))
            await session.commit()
            return UserModel.model_validate(user)

    # settings update helper
    async def update_user_settings_by_id(
        self, id: str, updated: dict, db: AsyncSession | None = None
    ) -> UserModel | None:
        async with get_async_db_context(db) as session:
            user = await session.get(User, id)
            if not user:
                return None
            user_settings = dict(user.settings or {})
            updated = dict(updated)
            ui_settings = updated.pop('ui', None)
            user_settings.update(updated)
            if ui_settings is not None:
                # UI updates are field-level patches: omission keeps a value; null resets it.
                current_ui_settings = dict(user_settings.get('ui') or {})
                for key, value in ui_settings.items():
                    if value is None:
                        current_ui_settings.pop(key, None)
                    else:
                        current_ui_settings[key] = value
                user_settings['ui'] = current_ui_settings
            user.settings = user_settings
            await session.commit()
            return UserModel.model_validate(user)

    async def set_archived(self, id: str, archived_by: str | None, db: AsyncSession | None = None) -> UserModel | None:
        """Archive a user (archived_by set) or restore them (None). Sign-in and session checks refuse an archived
        user, and a new session stamp keeps their old sessions dead after a restore."""
        async with get_async_db_context(db) as session:
            user = await session.get(User, id)
            if not user:
                return None
            if (user.archived_at is not None) == bool(archived_by):
                return UserModel.model_validate(user)
            if archived_by:
                from open_webui.models.auths import Auths
                from open_webui.models.oauth_sessions import OAuthSession

                await Auths.revoke_sessions_by_user_id(id, db=session)
                await session.execute(delete(OAuthSession).where(OAuthSession.user_id == id))
            now = int(time.time())
            user.archived_at = now if archived_by else None
            user.archived_by = archived_by
            user.updated_at = now
            await session.commit()
            return UserModel.model_validate(user)

    async def delete_user_by_id(self, id: str, db: AsyncSession | None = None) -> bool:
        from open_webui.models.chats import Chats
        from open_webui.models.groups import Groups
        from open_webui.models.teams import Teams

        # Remove User from Groups and Teams
        await Groups.remove_user_from_all_groups(id)
        await Teams.remove_user_from_all_teams(id)

        # Delete User Chats
        async with get_async_db_context(db) as session:
            deleted_chats = await Chats.delete_chats_by_user_id(id, db=session)
            if not deleted_chats:
                return False  # chats deletion failed
            from open_webui.models.comments import cleanup_comments_for_deleted_user

            await cleanup_comments_for_deleted_user(session, id)
            from open_webui.models.notifications import delete_user_notifications

            await delete_user_notifications(id, db=session)
            from open_webui.models.chat_views import ChatViewState

            await session.execute(delete(ChatViewState).where(ChatViewState.user_id == id))
            from open_webui.models.folder_views import FolderViewState

            await session.execute(delete(FolderViewState).where(FolderViewState.user_id == id))
            from open_webui.models.pins import ResourcePin

            await session.execute(delete(ResourcePin).where(ResourcePin.user_id == id))
            from open_webui.models.access_grants import AccessGrant

            await session.execute(delete(AccessGrant).filter_by(principal_type='user', principal_id=id))
            from open_webui.models.tasks import Task

            await session.execute(update(Task).where(Task.assignee_id == id).values(assignee_id=None))
            await session.execute(delete(User).where(User.id == id))
            await session.commit()
            return True

    async def get_user_api_key_hint_by_id(self, id: str, db: AsyncSession | None = None) -> str | None:
        now = int(time.time())
        async with get_async_db_context(db) as session:
            stmt = (
                select(ApiKey)
                .where(
                    ApiKey.user_id == id,
                    ApiKey.id == f'key_{id}',
                    or_(ApiKey.expires_at.is_(None), ApiKey.expires_at > now),
                )
                .limit(1)
            )
            api_key = (await session.execute(stmt)).scalars().first()
            return (api_key.data or {}).get('hint') if api_key else None

    async def update_user_api_key_by_id(self, id: str, api_key: str, db: AsyncSession | None = None) -> bool:
        async with get_async_db_context(db) as session:
            await session.execute(delete(ApiKey).where(ApiKey.user_id == id, ApiKey.id == f'key_{id}'))
            now_ts = int(time.time())
            new_key = ApiKey(
                id=f'key_{id}',
                user_id=id,
                key=hashlib.sha256(api_key.encode()).hexdigest(),
                data={'name': 'Default', 'hint': f'{api_key[:3]}…{api_key[-4:]}'},
                created_at=now_ts,
                updated_at=now_ts,
            )
            session.add(new_key)
            await session.commit()
            return True

    async def delete_user_api_key_by_id(self, id: str, db: AsyncSession | None = None) -> bool:
        async with get_async_db_context(db) as session:
            await session.execute(delete(ApiKey).where(ApiKey.user_id == id))
            await session.commit()
            return True

    async def create_user_api_key(
        self,
        user_id: str,
        key: str,
        name: str,
        expires_at: int | None = None,
        max_keys: int = MAX_API_KEYS_PER_USER,
        db: AsyncSession | None = None,
    ) -> ApiKeyCreatedResponse:
        """Create a named API key for a user while enforcing the per-user key cap."""
        async with get_async_db_context(db) as session:
            # Serialize creations per user so the cap check and insert are atomic under READ COMMITTED.
            await session.execute(select(User.id).where(User.id == user_id).with_for_update())
            now_ts = int(time.time())
            if expires_at is not None and expires_at <= now_ts:
                raise ValueError('Expiration timestamp must be in the future.')
            await session.execute(
                delete(ApiKey).where(
                    ApiKey.user_id == user_id,
                    ApiKey.id != f'key_{user_id}',
                    ApiKey.expires_at.is_not(None),
                    ApiKey.expires_at < now_ts - 30 * 86400,
                )
            )
            count = await session.scalar(
                select(func.count())
                .select_from(ApiKey)
                .where(
                    ApiKey.user_id == user_id,
                    ApiKey.id != f'key_{user_id}',
                    or_(ApiKey.expires_at.is_(None), ApiKey.expires_at > now_ts),
                )
            )
            if (count or 0) >= max_keys:
                raise ValueError('API key limit reached')

            hint = f'{key[:3]}…{key[-4:]}' if key and len(key) >= 7 else 'sk-…****'
            new_key = ApiKey(
                id=str(uuid.uuid4()),
                user_id=user_id,
                key=hashlib.sha256(key.encode()).hexdigest(),
                data={'name': name, 'hint': hint},
                expires_at=expires_at,
                created_at=now_ts,
                updated_at=now_ts,
            )
            session.add(new_key)
            await session.flush()

            count = await session.scalar(
                select(func.count())
                .select_from(ApiKey)
                .where(
                    ApiKey.user_id == user_id,
                    ApiKey.id != f'key_{user_id}',
                    or_(ApiKey.expires_at.is_(None), ApiKey.expires_at > now_ts),
                )
            )
            if (count or 0) > max_keys:
                await session.rollback()
                raise ValueError('API key limit reached')

            await session.commit()
            return ApiKeyCreatedResponse(
                **_api_key_response_kwargs(new_key, now=now_ts),
                api_key=key,
            )

    async def get_user_api_keys_by_user_id(
        self,
        user_id: str,
        db: AsyncSession | None = None,
    ) -> list[ApiKeyResponse]:
        """List a user's API keys ordered newest-first with masked prefixes."""
        async with get_async_db_context(db) as session:
            now_ts = int(time.time())
            rows = (
                (
                    await session.execute(
                        select(ApiKey)
                        .where(ApiKey.user_id == user_id)
                        .order_by(
                            # Active keys first so expired history can never hide a revocable key.
                            case((and_(ApiKey.expires_at.is_not(None), ApiKey.expires_at <= now_ts), 1), else_=0),
                            ApiKey.created_at.desc(),
                        )
                        .limit(200)
                    )
                )
                .scalars()
                .all()
            )
            return [ApiKeyResponse(**_api_key_response_kwargs(row, now=now_ts)) for row in rows]

    async def delete_user_api_key_by_key_id(
        self,
        key_id: str,
        user_id: str,
        db: AsyncSession | None = None,
        *,
        expected_key_prefix: str | None = None,
    ) -> bool:
        """Delete a specific API key only when owned by user_id (and matching expected_key_prefix when supplied)."""
        async with get_async_db_context(db) as session:
            if expected_key_prefix is not None:
                row = (
                    (
                        await session.execute(
                            select(ApiKey).where(ApiKey.id == key_id, ApiKey.user_id == user_id).with_for_update()
                        )
                    )
                    .scalars()
                    .first()
                )
                if row is None:
                    return False
                current_prefix = _api_key_response_kwargs(row, now=int(time.time()))['key_prefix']
                if current_prefix != expected_key_prefix:
                    raise ValueError('API key changed before revocation. Refresh and try again.')
                del_res = await session.execute(
                    delete(ApiKey).where(
                        ApiKey.id == key_id,
                        ApiKey.user_id == user_id,
                        ApiKey.key == row.key,
                    )
                )
                await session.commit()
                if not del_res.rowcount or del_res.rowcount <= 0:
                    raise ValueError('API key changed before revocation. Refresh and try again.')
                return True
            result = await session.execute(delete(ApiKey).where(ApiKey.id == key_id, ApiKey.user_id == user_id))
            await session.commit()
            return bool(result.rowcount and result.rowcount > 0)

    async def get_valid_user_ids(self, user_ids: list[str], db: AsyncSession | None = None) -> list[str]:
        async with get_async_db_context(db) as session:
            result = await session.execute(select(User.id).where(User.id.in_(user_ids)))
            return list(result.scalars().all())

    async def get_super_admin_user(self, db: AsyncSession | None = None) -> UserModel | None:
        async with get_async_db_context(db) as session:
            stmt = select(User).where(User.role == 'admin', User.archived_at.is_(None)).limit(1)
            row = (await session.execute(stmt)).scalars().first()
            return UserModel.model_validate(row) if row else None

    async def get_active_user_count(self, db: AsyncSession | None = None) -> int:
        async with get_async_db_context(db) as session:
            # Consider user active if last_active_at within the last 3 minutes
            three_minutes_ago = int(time.time()) - 180
            result = await session.execute(
                select(func.count())
                .select_from(User)
                .where(User.archived_at.is_(None), User.last_active_at >= three_minutes_ago)
            )
            return result.scalar()

    @staticmethod
    def is_active(user: UserModel) -> bool:
        """Compute active status from an already-loaded UserModel (no DB hit)."""
        if not user.archived_at and user.last_active_at:
            three_minutes_ago = int(time.time()) - 180
            return user.last_active_at >= three_minutes_ago
        return False

    async def is_user_active(self, user_id: str, db: AsyncSession | None = None) -> bool:
        async with get_async_db_context(db) as session:
            last_active_at = await session.scalar(
                select(User.last_active_at).where(User.id == user_id, User.archived_at.is_(None))
            )
            if last_active_at:
                # Consider user active if last_active_at within the last 3 minutes
                three_minutes_ago = int(time.time()) - 180
                return last_active_at >= three_minutes_ago
            return False


Users = UsersTable()  # singleton user repository
