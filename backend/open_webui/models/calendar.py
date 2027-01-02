import logging
import time
from typing import Optional
from uuid import uuid4

from open_webui.models.notifications import emit_changes
from open_webui.constants import ERROR_MESSAGES
from open_webui.internal.db import Base, get_async_db_context
from open_webui.models.access_grants import AccessGrantModel, AccessGrants
from open_webui.models.groups import Groups
from open_webui.models.users import User, UserModel, UserResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    Index,
    Numeric,
    Text,
    UniqueConstraint,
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
MIN_CALENDAR_RRULE_INTERVAL_SECONDS = 24 * 60 * 60


# Calendar DB Schema


class Calendar(Base):
    __tablename__ = 'calendar'

    id = Column(Text, primary_key=True)
    user_id = Column(Text, nullable=False)
    name = Column(Text, nullable=False)
    color = Column(Text, nullable=True)
    is_default = Column(Boolean, nullable=False, default=False)
    data = Column(JSON, nullable=True)
    meta = Column(JSON, nullable=True)

    created_at = Column(BigInteger, nullable=False)
    updated_at = Column(BigInteger, nullable=False)

    __table_args__ = (Index('ix_calendar_user', 'user_id'),)


class CalendarEvent(Base):
    __tablename__ = 'calendar_event'

    id = Column(Text, primary_key=True)
    calendar_id = Column(Text, nullable=False)
    user_id = Column(Text, nullable=False)
    title = Column(Text, nullable=False)
    description = Column(Text, nullable=True)
    start_at = Column(BigInteger, nullable=False)
    end_at = Column(BigInteger, nullable=True)
    all_day = Column(Boolean, nullable=False, default=False)
    rrule = Column(Text, nullable=True)
    color = Column(Text, nullable=True)
    location = Column(Text, nullable=True)
    data = Column(JSON, nullable=True)
    meta = Column(JSON, nullable=True)
    is_cancelled = Column(Boolean, nullable=False, default=False)
    # When the reminder is due; null once it is sent or when there is none. See event_alert_at.
    alert_at = Column(BigInteger, nullable=True)

    created_at = Column(BigInteger, nullable=False)
    updated_at = Column(BigInteger, nullable=False)

    __table_args__ = (
        Index('ix_calendar_event_calendar', 'calendar_id', 'start_at'),
        Index('ix_calendar_event_user_date', 'user_id', 'start_at'),
        Index('ix_calendar_event_alert_at', 'alert_at'),
    )


class CalendarEventAttendee(Base):
    __tablename__ = 'calendar_event_attendee'

    id = Column(Text, primary_key=True)
    event_id = Column(Text, nullable=False)
    user_id = Column(Text, nullable=False)
    status = Column(Text, nullable=False, default='pending')
    meta = Column(JSON, nullable=True)

    created_at = Column(BigInteger, nullable=False)
    updated_at = Column(BigInteger, nullable=False)

    __table_args__ = (
        UniqueConstraint('event_id', 'user_id', name='uq_event_attendee'),
        Index('ix_calendar_event_attendee_user', 'user_id', 'status'),
    )


# Pydantic Models


class CalendarModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    name: str
    color: Optional[str] = None
    is_default: bool = False
    is_system: bool = False

    data: Optional[dict] = None
    meta: Optional[dict] = None

    access_grants: list[AccessGrantModel] = Field(default_factory=list)

    created_at: int
    updated_at: int


class CalendarEventModel(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra='allow')

    id: str
    calendar_id: str
    user_id: str
    title: str
    description: Optional[str] = None
    start_at: int
    end_at: Optional[int] = None
    all_day: bool = False
    rrule: Optional[str] = None
    color: Optional[str] = None
    location: Optional[str] = None
    data: Optional[dict] = None
    meta: Optional[dict] = None
    is_cancelled: bool = False

    attendees: list['CalendarEventAttendeeModel'] = Field(default_factory=list)

    created_at: int
    updated_at: int


class CalendarEventAttendeeModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    event_id: str
    user_id: str
    status: str = 'pending'
    meta: Optional[dict] = None

    created_at: int
    updated_at: int


# Forms


class CalendarForm(BaseModel):
    name: str
    color: Optional[str] = None
    data: Optional[dict] = None
    meta: Optional[dict] = None
    access_grants: Optional[list[dict]] = None


class CalendarUpdateForm(BaseModel):
    name: Optional[str] = None
    color: Optional[str] = None
    data: Optional[dict] = None
    meta: Optional[dict] = None


async def validate_calendar_rrule(value: Optional[str]) -> None:
    if value:
        await validate_calendar_rrules([value])


async def validate_calendar_rrules(values: list[Optional[str]], *, drop_unsupported: bool = False) -> set[str]:
    rrules = list(dict.fromkeys(value for value in values if value))
    if not rrules:
        return set()
    from open_webui.utils.recurrence import evaluate_recurrence, rrule_intervals

    try:
        intervals = await evaluate_recurrence(rrule_intervals, rrules, drop_unsupported)
    except ValueError:
        raise
    except Exception as e:
        raise ValueError(ERROR_MESSAGES.AUTOMATION_INVALID_RRULE(e)) from e
    unsupported = {
        rrule
        for rrule, interval in zip(rrules, intervals)
        if interval is not None and interval < MIN_CALENDAR_RRULE_INTERVAL_SECONDS
    }
    if drop_unsupported:
        return unsupported
    if unsupported:
        raise ValueError(ERROR_MESSAGES.CALENDAR_RRULE_TOO_FREQUENT)
    return set()


def event_alert_at(start_at: int, meta: Optional[dict]) -> Optional[int]:
    """When an event's reminder is due: meta.alert_minutes before it starts, or the default.

    None when the reminder is off (a negative alert_minutes) or was already sent for this start.
    """
    from open_webui.utils.automations import CALENDAR_ALERT_LOOKAHEAD_MINUTES
    from open_webui.utils.calendar import MIN_EVENT_NS

    meta = meta or {}
    minutes = meta.get('alert_minutes')
    if not isinstance(minutes, (int, float)):
        minutes = CALENDAR_ALERT_LOOKAHEAD_MINUTES
    if minutes < 0 or meta.get('alerted_at') == start_at:
        return None
    alert_at = start_at - int(minutes * 60 * 1_000_000_000)
    return alert_at if alert_at >= MIN_EVENT_NS else None


class CalendarEventForm(BaseModel):
    calendar_id: str
    title: str
    description: Optional[str] = None
    start_at: int
    end_at: Optional[int] = None
    all_day: bool = False
    rrule: Optional[str] = None
    color: Optional[str] = None
    location: Optional[str] = None
    data: Optional[dict] = None
    meta: Optional[dict] = None
    attendees: Optional[list[dict]] = None


class CalendarEventUpdateForm(BaseModel):
    calendar_id: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    start_at: Optional[int] = None
    end_at: Optional[int] = None
    all_day: Optional[bool] = None
    rrule: Optional[str] = None
    color: Optional[str] = None
    location: Optional[str] = None
    data: Optional[dict] = None
    meta: Optional[dict] = None
    is_cancelled: Optional[bool] = None
    attendees: Optional[list[dict]] = None


class RSVPForm(BaseModel):
    status: str  # 'accepted' | 'declined' | 'tentative' | 'pending'


# Response Models


class CalendarAccessResponse(CalendarModel):
    user: Optional[UserResponse] = None
    write_access: bool = False


class CalendarEventUserResponse(CalendarEventModel):
    user: Optional[UserResponse] = None


class CalendarEventListResponse(BaseModel):
    items: list[CalendarEventUserResponse]
    total: int


# Table Operations


class CalendarTable:
    async def _get_access_grants(self, calendar_id: str, db: Optional[AsyncSession] = None) -> list[AccessGrantModel]:
        return await AccessGrants.get_grants_by_resource('calendar', calendar_id, db=db)

    async def _to_calendar_model(
        self,
        cal: Calendar,
        access_grants: Optional[list[AccessGrantModel]] = None,
        db: Optional[AsyncSession] = None,
    ) -> CalendarModel:
        calendar_model = CalendarModel.model_validate(cal)
        calendar_model.access_grants = (
            access_grants if access_grants is not None else await self._get_access_grants(calendar_model.id, db=db)
        )
        return calendar_model

    async def get_or_create_defaults(self, user_id: str, db: Optional[AsyncSession] = None) -> list[CalendarModel]:
        """Return user's calendars, creating 'Personal' default if none exist."""
        async with get_async_db_context(db) as db:
            result = await db.execute(
                select(Calendar).filter(Calendar.user_id == user_id).order_by(Calendar.created_at.asc())
            )
            calendars = result.scalars().all()

            if calendars:
                return [CalendarModel.model_validate(c) for c in calendars]

            now = int(time.time_ns())
            cal = Calendar(
                id=str(uuid4()),
                user_id=user_id,
                name='Personal',
                color='#3b82f6',
                is_default=True,
                created_at=now,
                updated_at=now,
            )
            db.add(cal)
            await db.commit()
            return [CalendarModel.model_validate(cal)]

    async def get_calendars_by_user(self, user_id: str, db: Optional[AsyncSession] = None) -> list[CalendarModel]:
        """Owned + shared calendars."""
        async with get_async_db_context(db) as db:
            user_groups = await Groups.get_groups_by_member_id(user_id, db=db, include_inherited=True)
            user_group_ids = [g.id for g in user_groups]

            stmt = select(Calendar)
            stmt = AccessGrants.has_permission_filter(
                db=db,
                query=stmt,
                DocumentModel=Calendar,
                filter={'user_id': user_id, 'group_ids': user_group_ids},
                resource_type='calendar',
                permission='read',
            )
            stmt = stmt.order_by(Calendar.created_at.asc())

            result = await db.execute(stmt)
            calendars = result.scalars().all()

            if not calendars:
                return await self.get_or_create_defaults(user_id, db=db)

            cal_ids = [c.id for c in calendars]
            grants_map = await AccessGrants.get_grants_by_resources('calendar', cal_ids, db=db)

            return [await self._to_calendar_model(c, access_grants=grants_map.get(c.id, []), db=db) for c in calendars]

    async def get_calendar_by_id(self, id: str, db: Optional[AsyncSession] = None) -> Optional[CalendarModel]:
        async with get_async_db_context(db) as db:
            result = await db.execute(select(Calendar).filter(Calendar.id == id))
            cal = result.scalars().first()
            return await self._to_calendar_model(cal, db=db) if cal else None

    async def insert_new_calendar(
        self, user_id: str, form_data: CalendarForm, db: Optional[AsyncSession] = None
    ) -> Optional[CalendarModel]:
        async with get_async_db_context(db) as db:
            now = int(time.time_ns())
            cal = Calendar(
                id=str(uuid4()),
                user_id=user_id,
                name=form_data.name,
                color=form_data.color,
                is_default=False,
                data=form_data.data,
                meta=form_data.meta,
                created_at=now,
                updated_at=now,
            )
            db.add(cal)
            await db.commit()
            if form_data.access_grants is not None:
                await AccessGrants.set_access_grants('calendar', cal.id, form_data.access_grants, db=db)
            return await self._to_calendar_model(cal, db=db)

    async def update_calendar_by_id(
        self, id: str, form_data: CalendarUpdateForm, db: Optional[AsyncSession] = None
    ) -> Optional[CalendarModel]:
        async with get_async_db_context(db) as db:
            result = await db.execute(select(Calendar).filter(Calendar.id == id))
            cal = result.scalars().first()
            if not cal:
                return None

            update_data = form_data.model_dump(exclude_unset=True)
            if 'name' in update_data:
                cal.name = update_data['name']
            if 'color' in update_data:
                cal.color = update_data['color']
            if 'data' in update_data:
                cal.data = {**(cal.data or {}), **update_data['data']}
            if 'meta' in update_data:
                cal.meta = {**(cal.meta or {}), **update_data['meta']}

            cal.updated_at = int(time.time_ns())
            await db.commit()
            return await self._to_calendar_model(cal, db=db)

    async def update_calendar_data(
        self, id: str, key: str, value: Optional[dict], merge: bool = False, db: Optional[AsyncSession] = None
    ) -> Optional[CalendarModel]:
        """Set or (with None) remove one server-managed key of a calendar's data, such as source or publish.

        With *merge*, only the given fields change, so fields written meanwhile, such as a new password, are kept.
        """
        async with get_async_db_context(db) as db:
            result = await db.execute(select(Calendar).filter(Calendar.id == id))
            cal = result.scalars().first()
            if not cal:
                return None
            if merge and value is not None:
                value = {**((cal.data or {}).get(key) or {}), **value}
            data = {**(cal.data or {}), key: value}
            if value is None:
                data.pop(key)
            cal.data = data
            cal.updated_at = int(time.time_ns())
            await db.commit()
            return await self._to_calendar_model(cal, db=db)

    async def claim_due_subscriptions(
        self, now_ns: int, step_ns: int, limit: int = 10, db: Optional[AsyncSession] = None
    ) -> list[str]:
        """Claim subscribed calendars due a refresh.

        Moves source.next_sync_at forward by *step_ns* at once, so another
        instance cannot claim the same calendar. On PostgreSQL, uses
        FOR UPDATE SKIP LOCKED.
        """
        from open_webui.utils.auth import VERIFIED_USER_ROLES

        async with get_async_db_context(db) as db:
            next_sync_at = func.coalesce(cast(Calendar.data[('source', 'next_sync_at')].as_string(), Numeric), 0)
            stmt = (
                select(Calendar)
                .where(
                    Calendar.data[('source', 'url')].as_string().isnot(None),
                    next_sync_at <= now_ns,
                    select(User.id)
                    .where(
                        User.id == Calendar.user_id,
                        User.archived_at.is_(None),
                        User.role.in_(VERIFIED_USER_ROLES),
                    )
                    .exists(),
                )
                .order_by(next_sync_at)
                .limit(limit)
            )
            if db.bind.dialect.name == 'postgresql':
                stmt = stmt.with_for_update(skip_locked=True)
            result = await db.execute(stmt)
            due = result.scalars().all()
            if not due:
                return []
            for cal in due:
                cal.data = {**cal.data, 'source': {**cal.data['source'], 'next_sync_at': now_ns + step_ns}}
            await db.commit()
            return [c.id for c in due]

    async def set_default_calendar(
        self, user_id: str, calendar_id: str, db: Optional[AsyncSession] = None
    ) -> Optional[CalendarModel]:
        """Set a calendar as the user's default, clearing all others."""
        async with get_async_db_context(db) as db:
            # Clear all defaults for this user
            await db.execute(
                update(Calendar)
                .where(Calendar.user_id == user_id, Calendar.is_default == True)
                .values(is_default=False)
            )
            # Set the new default
            result = await db.execute(select(Calendar).filter(Calendar.id == calendar_id, Calendar.user_id == user_id))
            cal = result.scalars().first()
            if not cal:
                return None
            cal.is_default = True
            cal.updated_at = int(time.time_ns())
            await db.commit()
            return await self._to_calendar_model(cal, db=db)

    async def delete_calendar_by_id(self, id: str, db: Optional[AsyncSession] = None) -> bool:
        """Delete a non-default calendar. Cascades to events, attendees, and grants."""
        try:
            async with get_async_db_context(db) as db:
                result = await db.execute(select(Calendar).filter(Calendar.id == id))
                cal = result.scalars().first()
                if not cal or cal.is_default:
                    return False

                # Delete attendees for all events in this calendar
                event_ids_result = await db.execute(select(CalendarEvent.id).filter(CalendarEvent.calendar_id == id))
                event_ids = [r[0] for r in event_ids_result.all()]
                if event_ids:
                    await db.execute(
                        delete(CalendarEventAttendee).filter(CalendarEventAttendee.event_id.in_(event_ids))
                    )

                # Delete events
                await db.execute(delete(CalendarEvent).filter(CalendarEvent.calendar_id == id))

                # Delete calendar
                from open_webui.models.notifications import delete_notifications

                recipients = await delete_notifications(resource_type='calendar', resource_ids=[id], db=db)
                await db.execute(delete(Calendar).filter(Calendar.id == id))
                await db.commit()
                await emit_changes(recipients)

            # Revoke access grants in a separate transaction to avoid
            # write-lock contention on SQLite when session sharing is off.
            await AccessGrants.revoke_all_access('calendar', id)
            return True
        except Exception as e:
            log.exception(f'Failed to delete calendar {id}: {e}')
            return False


class CalendarEventTable:
    async def _get_attendees(
        self, event_id: str, db: Optional[AsyncSession] = None
    ) -> list[CalendarEventAttendeeModel]:
        async with get_async_db_context(db) as db:
            result = await db.execute(select(CalendarEventAttendee).filter(CalendarEventAttendee.event_id == event_id))
            rows = result.scalars().all()
            return [CalendarEventAttendeeModel.model_validate(r) for r in rows]

    async def _to_event_model(
        self,
        event: CalendarEvent,
        attendees: Optional[list[CalendarEventAttendeeModel]] = None,
        db: Optional[AsyncSession] = None,
    ) -> CalendarEventModel:
        event_data = CalendarEventModel.model_validate(event).model_dump(exclude={'attendees'})
        event_data['attendees'] = (
            attendees if attendees is not None else await self._get_attendees(event_data['id'], db=db)
        )
        return CalendarEventModel.model_validate(event_data)

    async def insert_new_event(
        self, user_id: str, form_data: CalendarEventForm, db: Optional[AsyncSession] = None
    ) -> Optional[CalendarEventModel]:
        await validate_calendar_rrule(form_data.rrule)
        async with get_async_db_context(db) as db:
            now = int(time.time_ns())
            event = CalendarEvent(
                id=str(uuid4()),
                calendar_id=form_data.calendar_id,
                user_id=user_id,
                title=form_data.title,
                description=form_data.description,
                start_at=form_data.start_at,
                end_at=form_data.end_at,
                all_day=form_data.all_day,
                rrule=form_data.rrule,
                color=form_data.color,
                location=form_data.location,
                data=form_data.data,
                meta=form_data.meta,
                is_cancelled=False,
                alert_at=event_alert_at(form_data.start_at, form_data.meta),
                created_at=now,
                updated_at=now,
            )
            db.add(event)
            await db.commit()

            # Add attendees
            if form_data.attendees:
                await CalendarEventAttendees.set_attendees(event.id, form_data.attendees, db=db)

            return await self._to_event_model(event, db=db)

    async def get_events_by_calendar(
        self, calendar_id: str, db: Optional[AsyncSession] = None
    ) -> list[CalendarEventModel]:
        async with get_async_db_context(db) as db:
            result = await db.execute(
                select(CalendarEvent)
                .filter(CalendarEvent.calendar_id == calendar_id, CalendarEvent.is_cancelled == False)
                .order_by(CalendarEvent.start_at.asc())
            )
            return [CalendarEventModel.model_validate(e) for e in result.scalars().all()]

    async def get_events_version_by_calendar(
        self, calendar_id: str, db: Optional[AsyncSession] = None
    ) -> tuple[int, int]:
        async with get_async_db_context(db) as db:
            count, latest = (
                await db.execute(
                    select(func.count(CalendarEvent.id), func.max(CalendarEvent.updated_at)).filter(
                        CalendarEvent.calendar_id == calendar_id, CalendarEvent.is_cancelled == False
                    )
                )
            ).one()
            return count, latest or 0

    async def sync_calendar_events(
        self,
        calendar_id: str,
        user_id: str,
        events: list[dict],
        delete_missing: bool = False,
        delete_ids: Optional[list[str]] = None,
        db: Optional[AsyncSession] = None,
    ) -> None:
        """Insert or update events by id in one transaction.

        With *delete_missing*, the calendar's other events are deleted, so it
        matches *events* exactly; *delete_ids* deletes only those. An existing
        event keeps the rest of its meta, such as alerted_at.
        """
        fields = ('title', 'description', 'location', 'start_at', 'end_at', 'all_day', 'rrule', 'data')
        async with get_async_db_context(db) as db:
            result = await db.execute(select(CalendarEvent).filter(CalendarEvent.calendar_id == calendar_id))
            existing = {e.id: e for e in result.scalars().all()}
            now = int(time.time_ns())
            for item in events:
                row = existing.pop(item['id'], None)
                if row is None:
                    db.add(
                        CalendarEvent(
                            id=item['id'],
                            calendar_id=calendar_id,
                            user_id=user_id,
                            meta=item['meta'],
                            is_cancelled=False,
                            alert_at=event_alert_at(item['start_at'], item['meta']),
                            created_at=now,
                            updated_at=now,
                            **{field: item[field] for field in fields},
                        )
                    )
                    continue
                meta = {**(row.meta or {}), **item['meta']}
                if meta != (row.meta or {}) or any(getattr(row, field) != item[field] for field in fields):
                    for field in fields:
                        setattr(row, field, item[field])
                    row.meta = meta
                    row.alert_at = event_alert_at(row.start_at, meta)
                    row.updated_at = now

            recipients = []
            ids = list(existing) if delete_missing else [id for id in delete_ids or [] if id in existing]
            if ids:
                from open_webui.models.notifications import delete_notifications

                await db.execute(delete(CalendarEventAttendee).filter(CalendarEventAttendee.event_id.in_(ids)))
                recipients = await delete_notifications(object_type='calendar_event', object_ids=ids, db=db)
                await db.execute(delete(CalendarEvent).filter(CalendarEvent.id.in_(ids)))
            await db.commit()
            if recipients:
                await emit_changes(recipients)

    async def get_event_by_id(self, id: str, db: Optional[AsyncSession] = None) -> Optional[CalendarEventModel]:
        async with get_async_db_context(db) as db:
            result = await db.execute(select(CalendarEvent).filter(CalendarEvent.id == id))
            event = result.scalars().first()
            return await self._to_event_model(event, db=db) if event else None

    async def get_events_by_range(
        self,
        user_id: str,
        start: int,
        end: int,
        calendar_ids: Optional[list[str]] = None,
        db: Optional[AsyncSession] = None,
    ) -> list[CalendarEventUserResponse]:
        """Fetch events visible to user within a date range.

        Visible events = events in owned/shared calendars + events user attends.
        Recurring events are fetched if they have any rrule (expansion in Python).
        """
        async with get_async_db_context(db) as db:
            user_groups = await Groups.get_groups_by_member_id(user_id, db=db, include_inherited=True)
            user_group_ids = [g.id for g in user_groups]

            # Get calendar IDs accessible to user
            cal_stmt = select(Calendar.id)
            cal_stmt = AccessGrants.has_permission_filter(
                db=db,
                query=cal_stmt,
                DocumentModel=Calendar,
                filter={'user_id': user_id, 'group_ids': user_group_ids},
                resource_type='calendar',
                permission='read',
            )
            cal_result = await db.execute(cal_stmt)
            accessible_cal_ids = [r[0] for r in cal_result.all()]

            if calendar_ids:
                # Filter to requested calendars only
                accessible_cal_ids = [c for c in accessible_cal_ids if c in calendar_ids]

            # Also get event IDs where the user is an attendee, excluding invites they declined
            attendee_event_ids_result = await db.execute(
                select(CalendarEventAttendee.event_id).filter(
                    CalendarEventAttendee.user_id == user_id,
                    CalendarEventAttendee.status != 'declined',
                )
            )
            attendee_event_ids = [r[0] for r in attendee_event_ids_result.all()]

            # Build conditions for accessible events
            conditions = []
            if accessible_cal_ids:
                conditions.append(CalendarEvent.calendar_id.in_(accessible_cal_ids))
            if attendee_event_ids:
                conditions.append(CalendarEvent.id.in_(attendee_event_ids))

            if not conditions:
                return []

            # Build event query
            stmt = (
                select(CalendarEvent, User)
                .outerjoin(User, User.id == CalendarEvent.user_id)
                .filter(
                    CalendarEvent.is_cancelled == False,
                    or_(*conditions),
                    or_(
                        # Non-recurring: overlaps the range
                        (
                            CalendarEvent.rrule.is_(None)
                            & (CalendarEvent.start_at < end)
                            & or_(
                                CalendarEvent.end_at.is_(None) & (CalendarEvent.start_at >= start),
                                CalendarEvent.end_at.isnot(None)
                                & ((CalendarEvent.end_at > start) | (CalendarEvent.start_at >= start)),
                            )
                        ),
                        # Recurring: fetch all (expansion in Python)
                        CalendarEvent.rrule.isnot(None),
                    ),
                )
                .order_by(CalendarEvent.start_at.asc())
            )

            result = await db.execute(stmt)
            items = result.all()

            if not items:
                return []

            # Batch-load attendees for all events in one query (avoid N+1)
            event_ids = [event.id for event, _user in items]
            att_result = await db.execute(
                select(CalendarEventAttendee).filter(CalendarEventAttendee.event_id.in_(event_ids))
            )
            att_rows = att_result.scalars().all()
            att_map: dict[str, list[CalendarEventAttendeeModel]] = {}
            for a in att_rows:
                att_map.setdefault(a.event_id, []).append(CalendarEventAttendeeModel.model_validate(a))

            events = []
            for event, user in items:
                event_data = CalendarEventModel.model_validate(event).model_dump(exclude={'attendees'})
                event_data['attendees'] = att_map.get(event.id, [])
                events.append(
                    CalendarEventUserResponse(
                        **event_data,
                        user=(UserResponse(**UserModel.model_validate(user).model_dump()) if user else None),
                    )
                )

            return events

    async def search_events(
        self,
        user_id: str,
        query: Optional[str] = None,
        skip: int = 0,
        limit: int = 30,
        db: Optional[AsyncSession] = None,
    ) -> CalendarEventListResponse:
        async with get_async_db_context(db) as db:
            user_groups = await Groups.get_groups_by_member_id(user_id, db=db, include_inherited=True)
            user_group_ids = [g.id for g in user_groups]

            # Get accessible calendar IDs
            cal_stmt = select(Calendar.id)
            cal_stmt = AccessGrants.has_permission_filter(
                db=db,
                query=cal_stmt,
                DocumentModel=Calendar,
                filter={'user_id': user_id, 'group_ids': user_group_ids},
                resource_type='calendar',
                permission='read',
            )
            cal_result = await db.execute(cal_stmt)
            accessible_cal_ids = [r[0] for r in cal_result.all()]
            if not accessible_cal_ids:
                return CalendarEventListResponse(items=[], total=0)

            stmt = (
                select(CalendarEvent, User)
                .outerjoin(User, User.id == CalendarEvent.user_id)
                .filter(
                    CalendarEvent.is_cancelled == False,
                    CalendarEvent.calendar_id.in_(accessible_cal_ids),
                )
            )

            if query:
                stmt = stmt.filter(
                    or_(
                        CalendarEvent.title.icontains(query, autoescape=True),
                        CalendarEvent.description.icontains(query, autoescape=True),
                        CalendarEvent.location.icontains(query, autoescape=True),
                    )
                )

            stmt = stmt.order_by(CalendarEvent.start_at.desc(), CalendarEvent.id)

            count_result = await db.execute(select(func.count()).select_from(stmt.subquery()))
            total = count_result.scalar()

            if skip:
                stmt = stmt.offset(skip)
            if limit:
                stmt = stmt.limit(limit)

            result = await db.execute(stmt)
            items = result.all()

            if not items:
                return CalendarEventListResponse(items=[], total=total)

            # Batch-load attendees
            event_ids = [event.id for event, _user in items]
            att_result = await db.execute(
                select(CalendarEventAttendee).filter(CalendarEventAttendee.event_id.in_(event_ids))
            )
            att_rows = att_result.scalars().all()
            att_map: dict[str, list[CalendarEventAttendeeModel]] = {}
            for a in att_rows:
                att_map.setdefault(a.event_id, []).append(CalendarEventAttendeeModel.model_validate(a))

            events = []
            for event, user in items:
                event_data = CalendarEventModel.model_validate(event).model_dump(exclude={'attendees'})
                event_data['attendees'] = att_map.get(event.id, [])
                events.append(
                    CalendarEventUserResponse(
                        **event_data,
                        user=(UserResponse(**UserModel.model_validate(user).model_dump()) if user else None),
                    )
                )

            return CalendarEventListResponse(items=events, total=total)

    async def update_event_by_id(
        self, id: str, form_data: CalendarEventUpdateForm, db: Optional[AsyncSession] = None
    ) -> Optional[CalendarEventModel]:
        await validate_calendar_rrule(form_data.rrule)
        async with get_async_db_context(db) as db:
            result = await db.execute(select(CalendarEvent).filter(CalendarEvent.id == id))
            event = result.scalars().first()
            if not event:
                return None

            update_data = form_data.model_dump(exclude_unset=True)
            for field in [
                'calendar_id',
                'title',
                'description',
                'start_at',
                'end_at',
                'all_day',
                'rrule',
                'color',
                'location',
                'is_cancelled',
            ]:
                if field in update_data:
                    setattr(event, field, update_data[field])

            if 'data' in update_data and update_data['data'] is not None:
                event.data = {**(event.data or {}), **update_data['data']}
            if 'meta' in update_data and update_data['meta'] is not None:
                event.meta = {**(event.meta or {}), **update_data['meta']}

            if 'attendees' in update_data and update_data['attendees'] is not None:
                await CalendarEventAttendees.set_attendees(id, update_data['attendees'], db=db)

            event.alert_at = event_alert_at(event.start_at, event.meta)
            event.updated_at = int(time.time_ns())
            await db.commit()
            return await self._to_event_model(event, db=db)

    async def get_upcoming_events(
        self,
        now_ns: int,
        grace_ns: int = 0,
        db: Optional[AsyncSession] = None,
    ) -> list[tuple[CalendarEventModel, Optional[str]]]:
        """Events whose reminder is due, for alert processing. Returns (event, user_timezone) pairs.

        An event that started more than *grace_ns* ago missed its reminder, which is
        dropped rather than sent late. The grace covers a poll that lands a few seconds
        after an "At time of event" reminder (alert_minutes=0) is due.
        """
        from open_webui.models.users import User as UserRow
        from open_webui.utils.auth import VERIFIED_USER_ROLES

        async with get_async_db_context(db) as db:
            earliest_start = await db.scalar(
                select(func.min(CalendarEvent.start_at)).filter(CalendarEvent.alert_at <= now_ns)
            )
            if earliest_start is None:
                return []
            if earliest_start < now_ns - grace_ns:
                await db.execute(
                    update(CalendarEvent)
                    .filter(CalendarEvent.alert_at <= now_ns, CalendarEvent.start_at < now_ns - grace_ns)
                    .values(alert_at=None)
                )
                await db.commit()
            result = await db.execute(
                select(CalendarEvent, UserRow.timezone)
                .join(UserRow, UserRow.id == CalendarEvent.user_id)
                .filter(
                    CalendarEvent.alert_at <= now_ns,
                    CalendarEvent.is_cancelled == False,
                    UserRow.archived_at.is_(None),
                    UserRow.role.in_(VERIFIED_USER_ROLES),
                )
            )
            return [(CalendarEventModel.model_validate(event), tz) for event, tz in result.all()]

    async def delete_event_by_id(self, id: str, db: Optional[AsyncSession] = None) -> bool:
        try:
            async with get_async_db_context(db) as db:
                await db.execute(delete(CalendarEventAttendee).filter(CalendarEventAttendee.event_id == id))
                from open_webui.models.notifications import delete_notifications

                recipients = await delete_notifications(object_type='calendar_event', object_ids=[id], db=db)
                await db.execute(delete(CalendarEvent).filter(CalendarEvent.id == id))
                await db.commit()
                await emit_changes(recipients)
                return True
        except Exception:
            return False


class CalendarEventAttendeeTable:
    async def set_attendees(
        self, event_id: str, attendees: list[dict], db: Optional[AsyncSession] = None
    ) -> list[CalendarEventAttendeeModel]:
        """Replace all attendees for an event ({user_id, meta?} per dict).

        RSVP status is the attendee's alone to set (via update_rsvp): an existing
        attendee keeps their status, a newly added one starts 'pending'. A
        caller-supplied status is ignored so an organiser cannot set it for others.
        """
        async with get_async_db_context(db) as db:
            existing_status = {
                row.user_id: row.status
                for row in (
                    await db.execute(select(CalendarEventAttendee).filter(CalendarEventAttendee.event_id == event_id))
                ).scalars()
            }

            allowed_user_ids = set(existing_status)
            new_user_ids = {att['user_id'] for att in attendees} - allowed_user_ids
            if new_user_ids:
                result = await db.execute(select(User.id).filter(User.id.in_(new_user_ids), User.archived_at.is_(None)))
                allowed_user_ids.update(result.scalars())

            # Remove existing
            await db.execute(delete(CalendarEventAttendee).filter(CalendarEventAttendee.event_id == event_id))

            now = int(time.time_ns())
            models = []
            for att in attendees:
                user_id = att['user_id']
                if user_id not in allowed_user_ids:
                    continue
                row = CalendarEventAttendee(
                    id=str(uuid4()),
                    event_id=event_id,
                    user_id=user_id,
                    status=existing_status.get(user_id, 'pending'),
                    meta=att.get('meta'),
                    created_at=now,
                    updated_at=now,
                )
                db.add(row)
                models.append(CalendarEventAttendeeModel.model_validate(row))

            await db.commit()
            return models

    async def update_rsvp(
        self, event_id: str, user_id: str, status: str, db: Optional[AsyncSession] = None
    ) -> Optional[CalendarEventAttendeeModel]:
        async with get_async_db_context(db) as db:
            result = await db.execute(
                select(CalendarEventAttendee).filter(
                    CalendarEventAttendee.event_id == event_id,
                    CalendarEventAttendee.user_id == user_id,
                )
            )
            att = result.scalars().first()
            if not att:
                return None

            att.status = status
            att.updated_at = int(time.time_ns())
            await db.commit()
            return CalendarEventAttendeeModel.model_validate(att)

    async def get_attendees_by_event(
        self, event_id: str, db: Optional[AsyncSession] = None
    ) -> list[CalendarEventAttendeeModel]:
        async with get_async_db_context(db) as db:
            result = await db.execute(select(CalendarEventAttendee).filter(CalendarEventAttendee.event_id == event_id))
            return [CalendarEventAttendeeModel.model_validate(r) for r in result.scalars().all()]

    async def get_events_by_attendee(self, user_id: str, db: Optional[AsyncSession] = None) -> list[str]:
        """Return event IDs where user is an attendee."""
        async with get_async_db_context(db) as db:
            result = await db.execute(
                select(CalendarEventAttendee.event_id).filter(CalendarEventAttendee.user_id == user_id)
            )
            return [r[0] for r in result.all()]


Calendars = CalendarTable()
CalendarEvents = CalendarEventTable()
CalendarEventAttendees = CalendarEventAttendeeTable()
