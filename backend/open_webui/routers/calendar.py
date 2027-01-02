import asyncio
import hashlib
import hmac
import logging
import secrets
import time
import weakref
from collections import OrderedDict
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile, status
from open_webui.constants import ERROR_MESSAGES
from open_webui.events import EVENTS, publish_event
from open_webui.models.access_grants import AccessGrants
from open_webui.models.calendar import (
    CalendarAccessResponse,
    CalendarEventAttendees,
    CalendarEventForm,
    CalendarEventListResponse,
    CalendarEventModel,
    CalendarEvents,
    CalendarEventUpdateForm,
    CalendarEventUserResponse,
    CalendarForm,
    CalendarModel,
    Calendars,
    CalendarUpdateForm,
    RSVPForm,
    validate_calendar_rrules,
)
from open_webui.models.config import Config
from open_webui.models.groups import Groups
from open_webui.models.users import UserModel, UserResponse, Users
from open_webui.utils.access_control import filter_allowed_access_grants, has_permission, validate_access_grants
from open_webui.utils.auth import get_verified_user, is_verified_user
from open_webui.utils.calendar import (
    CALDAV_EVENT_KEYS,
    build_ics,
    caldav_delete_event,
    caldav_discover,
    caldav_save_event,
    encrypt_password,
    expand_events,
    expand_recurring_event,
    fetch_ics,
    ical_events,
    ics_max_bytes,
    ics_url,
    next_sync_ns,
    parse_ics,
    refresh_subscribed_calendar,
)
from open_webui.utils.recurrence import (
    evaluate_recurrence,
    next_run_ns,
    schedule_start_ns,
)
from pydantic import BaseModel, TypeAdapter

log = logging.getLogger(__name__)

router = APIRouter()

SCHEDULED_TASKS_CALENDAR_ID = '__scheduled_tasks__'
PUBLISHED_ICS_CACHE_MAX_ITEMS = 16
PUBLISHED_ICS_CACHE_MAX_BYTES = 32 * 1024 * 1024
_published_ics_cache: OrderedDict[str, tuple[str, bytes]] = OrderedDict()
_published_ics_locks: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()


async def check_calendar_permission(request: Request, user):
    """Check global feature flag AND per-user permission for calendar access."""
    config = await Config.get_many('calendar.enable', 'user.permissions')
    if not config.get('calendar.enable'):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ERROR_MESSAGES.UNAUTHORIZED,
        )
    if user.role != 'admin' and not await has_permission(user.id, 'features.calendar', config.get('user.permissions')):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ERROR_MESSAGES.UNAUTHORIZED,
        )


async def _user_has_automations(request: Request, user) -> bool:
    """Check if automations feature is available to this user."""
    config = await Config.get_many('automations.enable', 'user.permissions')
    if not config.get('automations.enable', False):
        return False
    if user.role == 'admin':
        return True
    return await has_permission(user.id, 'features.automations', config.get('user.permissions'))


async def _check_calendar_access(calendar_id: str, user: UserModel, permission: str = 'write') -> CalendarModel:
    """Verify user has access to a calendar. Returns the calendar or raises 403/404."""
    cal = await Calendars.get_calendar_by_id(calendar_id)
    if not cal:
        raise HTTPException(status_code=404, detail='Calendar not found')
    if cal.user_id == user.id or user.role == 'admin':
        return cal
    user_groups = await Groups.get_groups_by_member_id(user.id, include_inherited=True)
    user_group_ids = [g.id for g in user_groups]
    if await AccessGrants.has_access(
        user_id=user.id,
        resource_type='calendar',
        resource_id=cal.id,
        permission=permission,
        user_group_ids=user_group_ids,
    ):
        return cal
    raise HTTPException(status_code=403, detail='Access denied')


def _is_subscription(cal: CalendarModel) -> bool:
    """A calendar read from an iCal link. A CalDAV calendar has a source too, but is written back."""
    source = (cal.data or {}).get('source')
    return bool(source) and source.get('type') != 'caldav'


async def _check_event_write_access(calendar_id: str, user: UserModel) -> CalendarModel:
    """Write access to a calendar's events. A subscribed calendar's events come from its link alone."""
    cal = await _check_calendar_access(calendar_id, user, 'write')
    if _is_subscription(cal):
        raise HTTPException(status_code=403, detail='Events in a subscribed calendar are read-only')
    return cal


async def _check_calendar_owner(calendar_id: str, user: UserModel) -> CalendarModel:
    cal = await Calendars.get_calendar_by_id(calendar_id)
    if not cal:
        raise HTTPException(status_code=404, detail='Calendar not found')
    if cal.user_id != user.id:
        raise HTTPException(status_code=403, detail='Only the owner can do this')
    return cal


async def _check_calendar_feature(key: str):
    if not await Config.get(key):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.UNAUTHORIZED)


# source and publish are set by the server; a subscription's link and the publish token are the owner's alone.
SERVER_DATA_KEYS = ('source', 'publish')


def _client_data(data: Optional[dict]) -> Optional[dict]:
    return None if data is None else {k: v for k, v in data.items() if k not in SERVER_DATA_KEYS}


def _client_event_data(data: Optional[dict]) -> Optional[dict]:
    return None if data is None else {k: v for k, v in data.items() if k not in CALDAV_EVENT_KEYS}


def _hide_calendar_secrets(cal: CalendarModel, user: UserModel) -> CalendarModel:
    """A CalDAV password is never sent back, not even to its owner."""
    if not cal.data:
        return cal
    owner = cal.user_id == user.id
    data = {k: v for k, v in cal.data.items() if owner or k != 'publish'}
    if 'source' in data:
        hidden = ('password',) if owner else ('url', 'username', 'password')
        data['source'] = {k: v for k, v in data['source'].items() if k not in hidden}
    return cal.model_copy(update={'data': data})


# Calendar CRUD (static paths first)


@router.get('/', response_model=list[CalendarAccessResponse])
async def get_calendars(request: Request, user: UserModel = Depends(get_verified_user)):
    """List user's calendars (owned + shared), each with its owner and whether the user
    can change it, plus a virtual Scheduled Tasks calendar when automations are available."""
    await check_calendar_permission(request, user)
    owned_and_shared = await Calendars.get_calendars_by_user(user.id)
    writable_ids = await AccessGrants.get_accessible_resource_ids(
        user_id=user.id,
        resource_type='calendar',
        resource_ids=[c.id for c in owned_and_shared if c.user_id != user.id],
        permission='write',
    )
    owners = {u.id: u for u in await Users.get_users_by_user_ids(list({c.user_id for c in owned_and_shared}))}

    calendars = [
        CalendarAccessResponse(
            **_hide_calendar_secrets(c, user).model_dump(),
            user=UserResponse(**owners[c.user_id].model_dump()) if c.user_id in owners else None,
            write_access=c.user_id == user.id or user.role == 'admin' or c.id in writable_ids,
        )
        for c in owned_and_shared
    ]

    if await _user_has_automations(request, user):
        now = int(time.time_ns())
        calendars.append(
            CalendarAccessResponse(
                id=SCHEDULED_TASKS_CALENDAR_ID,
                user_id=user.id,
                name='Scheduled Tasks',
                color='#8b5cf6',
                is_default=False,
                is_system=True,
                write_access=True,
                created_at=now,
                updated_at=now,
            )
        )

    return calendars


@router.post('/create', response_model=CalendarModel)
async def create_calendar(request: Request, form_data: CalendarForm, user: UserModel = Depends(get_verified_user)):
    """Create a new user calendar."""
    await check_calendar_permission(request, user)
    form_data.data = _client_data(form_data.data)
    # Strip public/user grants the requesting user is not permitted to assign
    # (matches the channel/notes/models pattern). Without this, any verified user
    # could create a calendar with `principal_id='*' permission='read'|'write'`,
    # making their events readable or writable by any other verified user.
    form_data.access_grants = await filter_allowed_access_grants(
        await Config.get('user.permissions'),
        user.id,
        user.role,
        form_data.access_grants,
        resource_type='calendar',
    )
    calendar = await Calendars.insert_new_calendar(user.id, form_data)
    await publish_event(
        request,
        EVENTS.CALENDAR_CREATED,
        actor=user,
        subject_id=calendar.id,
        data={'name': calendar.name},
    )
    return calendar


class CalendarSubscribeForm(BaseModel):
    url: str
    name: Optional[str] = None
    color: Optional[str] = None


@router.post('/subscribe', response_model=CalendarModel)
async def subscribe_calendar(
    request: Request, form_data: CalendarSubscribeForm, user: UserModel = Depends(get_verified_user)
):
    """Create a read-only calendar from an iCal link. It is fetched once now, then refreshed in the background."""
    await check_calendar_permission(request, user)
    await _check_calendar_feature('calendar.subscriptions.enable')
    url = ics_url(form_data.url)
    try:
        content, headers = await fetch_ics(url)
        parsed = await asyncio.to_thread(parse_ics, content, user.timezone)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e) or ERROR_MESSAGES.INVALID_URL) from e

    interval = parsed['refresh_interval']
    now = time.time_ns()
    source = {
        'url': url,
        **headers,
        'refresh_interval': int(interval.total_seconds()) if interval else None,
        'synced_at': now,
        'error': None,
    }
    calendar = await Calendars.insert_new_calendar(
        user.id,
        CalendarForm(
            name=(form_data.name or '').strip() or parsed['name'] or url.split('/')[2],
            color=form_data.color,
            data={'source': {**source, 'next_sync_at': next_sync_ns(source, now)}},
        ),
    )
    await CalendarEvents.sync_calendar_events(calendar.id, user.id, ical_events(calendar.id, parsed['events']))
    await publish_event(
        request,
        EVENTS.CALENDAR_CREATED,
        actor=user,
        subject_id=calendar.id,
        data={'name': calendar.name},
    )
    return calendar


# Event CRUD (before /{calendar_id} to avoid route conflicts)


class CalDAVAccountForm(BaseModel):
    url: str
    username: str
    password: str


class CalDAVCalendarForm(BaseModel):
    url: str
    name: str
    color: Optional[str] = None


class CalDAVConnectForm(CalDAVAccountForm):
    calendars: list[CalDAVCalendarForm]


@router.post('/caldav/discover')
async def discover_caldav_calendars(
    request: Request, form_data: CalDAVAccountForm, user: UserModel = Depends(get_verified_user)
):
    """List a CalDAV account's calendars, marking the ones already connected. Saves nothing."""
    await check_calendar_permission(request, user)
    await _check_calendar_feature('calendar.caldav.enable')
    try:
        found = await caldav_discover(form_data.url, form_data.username, form_data.password)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e) or ERROR_MESSAGES.INVALID_URL) from e
    connected = {
        (c.data or {})['source'].get('url')
        for c in await Calendars.get_calendars_by_user(user.id)
        if c.user_id == user.id and ((c.data or {}).get('source') or {}).get('type') == 'caldav'
    }
    return [{**calendar, 'connected': calendar['url'] in connected} for calendar in found]


@router.post('/caldav/connect', response_model=list[CalendarModel])
async def connect_caldav_calendars(
    request: Request, form_data: CalDAVConnectForm, user: UserModel = Depends(get_verified_user)
):
    """Add the chosen calendars of a CalDAV account. Each is synced once now, then in the background."""
    await check_calendar_permission(request, user)
    await _check_calendar_feature('calendar.caldav.enable')
    password = encrypt_password(form_data.password)
    calendars = []
    for chosen in form_data.calendars:
        calendar = await Calendars.insert_new_calendar(
            user.id,
            CalendarForm(
                name=chosen.name.strip() or chosen.url,
                color=chosen.color,
                data={
                    'source': {
                        'type': 'caldav',
                        'url': chosen.url,
                        'username': form_data.username,
                        'password': password,
                        'next_sync_at': time.time_ns(),
                    }
                },
            ),
        )
        calendar = await refresh_subscribed_calendar(calendar.id)
        await publish_event(
            request, EVENTS.CALENDAR_CREATED, actor=user, subject_id=calendar.id, data={'name': calendar.name}
        )
        calendars.append(_hide_calendar_secrets(calendar, user))
    return calendars


@router.get('/events')
async def get_events(
    request: Request,
    start: str,
    end: str,
    calendar_ids: Optional[str] = None,
    user: UserModel = Depends(get_verified_user),
):
    """Get events in date range.

    Args:
        start: ISO 8601 datetime string (e.g. 2026-04-01T00:00:00)
        end:   ISO 8601 datetime string (e.g. 2026-05-01T00:00:00)
        calendar_ids: optional comma-separated list to filter

    Includes:
    - Stored events from the database
    - Virtual events computed from active automation RRULEs (Scheduled Tasks calendar)
    """
    await check_calendar_permission(request, user)
    from datetime import datetime

    try:
        start_dt = datetime.fromisoformat(start.replace('Z', '+00:00'))
        end_dt = datetime.fromisoformat(end.replace('Z', '+00:00'))
    except ValueError:
        raise HTTPException(status_code=400, detail='Invalid date format. Use ISO 8601 (e.g. 2026-04-01T00:00:00)')

    NS = 1_000_000
    start_ns = int(start_dt.timestamp() * 1000) * NS
    end_ns = int(end_dt.timestamp() * 1000) * NS
    cal_id_list = calendar_ids.split(',') if calendar_ids else None

    # 1. Stored events
    events = await CalendarEvents.get_events_by_range(
        user_id=user.id,
        start=start_ns,
        end=end_ns,
        calendar_ids=cal_id_list,
    )

    # Expand recurring stored events
    expanded = await expand_events(events, start_ns, end_ns, user.timezone)

    # 2. Virtual automation events (Scheduled Tasks calendar)
    if await _user_has_automations(request, user) and (
        cal_id_list is None or SCHEDULED_TASKS_CALENDAR_ID in cal_id_list
    ):
        try:
            from open_webui.models.automations import AutomationRuns, Automations

            # Future runs: expand RRULEs for active automations only
            active_automations = await Automations.get_active_by_user(user.id)
            now_ns = int(time.time_ns())
            for auto in active_automations:
                next_run_at = auto.next_run_at
                action = auto.data['action']
                next_run_event = {
                    'id': f'auto_{auto.id}_next',
                    'calendar_id': SCHEDULED_TASKS_CALENDAR_ID,
                    'user_id': user.id,
                    'title': auto.name,
                    'description': action.get('prompt') or action.get('code') or '',
                    'start_at': next_run_at,
                    'end_at': None,
                    'all_day': False,
                    'rrule': None,
                    'color': None,
                    'location': None,
                    'data': None,
                    'meta': {'automation_id': auto.id},
                    'is_cancelled': False,
                    'attendees': [],
                    'created_at': auto.created_at,
                    'updated_at': auto.updated_at,
                    'user': None,
                }
                scheduled_starts = set()
                schedules = [t['rrule'] for t in auto.data['triggers'] if t['type'] == 'schedule']
                for i, rrule_str in enumerate(schedules):
                    start_at = await next_run_ns(rrule_str, tz=user.timezone) or 0
                    upper_rrule = rrule_str.upper()
                    if 'COUNT=' in upper_rrule and 'DTSTART' in upper_rrule:
                        # COUNT runs from DTSTART, anchoring on the next run would restart it
                        try:
                            start_at = await evaluate_recurrence(schedule_start_ns, rrule_str, user.timezone)
                        except ValueError:
                            pass

                    virtual = {**next_run_event, 'id': f'auto_{auto.id}_{i}', 'start_at': start_at, 'rrule': rrule_str}

                    # Only expand into the future — past runs are handled below
                    rrule_start = max(start_ns, now_ns)
                    rrule_end = min(end_ns, auto.expires_at) if auto.expires_at else end_ns
                    instances = await evaluate_recurrence(
                        expand_recurring_event, virtual, rrule_start, rrule_end, user.timezone
                    )
                    for inst in instances:
                        # A next run moved by code replaces the scheduled times before it
                        if inst['start_at'] >= (next_run_at or 0):
                            scheduled_starts.add(inst['start_at'])
                            expanded.append(CalendarEventUserResponse(**inst))

                if (
                    next_run_at
                    and max(start_ns, now_ns) <= next_run_at < end_ns
                    and next_run_at not in scheduled_starts
                ):
                    expanded.append(CalendarEventUserResponse(**next_run_event))

            # Past runs: single range query joined with automation
            runs_with_auto = await AutomationRuns.get_runs_by_user_range(user.id, start_ns, end_ns)
            for run, auto in runs_with_auto:
                expanded.append(
                    CalendarEventUserResponse(
                        id=f'run_{run.id}',
                        calendar_id=SCHEDULED_TASKS_CALENDAR_ID,
                        user_id=user.id,
                        title=auto.name,
                        description=run.error if run.status == 'error' else '',
                        start_at=run.created_at,
                        end_at=None,
                        all_day=False,
                        color=None,
                        location=None,
                        data=None,
                        meta={
                            'automation_id': auto.id,
                            'run_id': run.id,
                            'chat_id': run.chat_id,
                            'status': run.status,
                        },
                        is_cancelled=False,
                        attendees=[],
                        created_at=run.created_at,
                        updated_at=run.created_at,
                        user=None,
                    )
                )
        except Exception as e:
            log.warning(f'Failed to compute automation events: {e}', exc_info=True)

    return Response(TypeAdapter(list).dump_json(expanded), media_type='application/json')


@router.post('/events/create', response_model=CalendarEventModel)
async def create_event(request: Request, form_data: CalendarEventForm, user: UserModel = Depends(get_verified_user)):
    await check_calendar_permission(request, user)
    await _check_event_write_access(form_data.calendar_id, user)
    try:
        form_data.data = _client_event_data(form_data.data)
        # A CalDAV calendar's server gets the event first.
        if (data := await caldav_save_event(None, form_data.model_dump())) is not None:
            form_data.data = data
        event = await CalendarEvents.insert_new_event(user.id, form_data)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    await publish_event(
        request,
        EVENTS.CALENDAR_EVENT_CREATED,
        actor=user,
        subject_id=event.id,
        data={'calendar_id': event.calendar_id, 'title': event.title},
    )
    return event


@router.get('/events/search', response_model=CalendarEventListResponse)
async def search_events(
    request: Request,
    query: Optional[str] = None,
    skip: int = 0,
    limit: int = 30,
    user: UserModel = Depends(get_verified_user),
):
    await check_calendar_permission(request, user)
    return await CalendarEvents.search_events(user_id=user.id, query=query, skip=skip, limit=limit)


@router.get('/events/{event_id}', response_model=CalendarEventModel)
async def get_event(request: Request, event_id: str, user: UserModel = Depends(get_verified_user)):
    await check_calendar_permission(request, user)
    event = await CalendarEvents.get_event_by_id(event_id)
    if not event:
        raise HTTPException(status_code=404, detail='Event not found')

    await _check_calendar_access(event.calendar_id, user, 'read')

    return event


@router.post('/events/{event_id}/update', response_model=CalendarEventModel)
async def update_event(
    request: Request, event_id: str, form_data: CalendarEventUpdateForm, user: UserModel = Depends(get_verified_user)
):
    await check_calendar_permission(request, user)
    event = await CalendarEvents.get_event_by_id(event_id)
    if not event:
        raise HTTPException(status_code=404, detail='Event not found')

    await _check_event_write_access(event.calendar_id, user)

    # A new calendar_id in the form moves the event; require write access on the
    # destination too, mirroring create_event. Without this, write on the source
    # calendar alone is enough to inject an event into any other calendar.
    if form_data.calendar_id is not None and form_data.calendar_id != event.calendar_id:
        await _check_event_write_access(form_data.calendar_id, user)

    try:
        changes = form_data.model_dump(exclude_unset=True)
        form_data.data = _client_event_data(form_data.data)
        if (data := await caldav_save_event(event, {**changes, 'data': form_data.data})) is not None:
            form_data.data = data
        updated = await CalendarEvents.update_event_by_id(event_id, form_data)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    if not updated:
        raise HTTPException(status_code=500, detail='Failed to update')
    await publish_event(
        request,
        EVENTS.CALENDAR_EVENT_UPDATED,
        actor=user,
        subject_id=updated.id,
        data={'calendar_id': updated.calendar_id, 'title': updated.title},
    )
    return updated


@router.delete('/events/{event_id}/delete')
async def delete_event(request: Request, event_id: str, user: UserModel = Depends(get_verified_user)):
    await check_calendar_permission(request, user)
    event = await CalendarEvents.get_event_by_id(event_id)
    if not event:
        raise HTTPException(status_code=404, detail='Event not found')

    await _check_event_write_access(event.calendar_id, user)

    try:
        await caldav_delete_event(event)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    result = await CalendarEvents.delete_event_by_id(event_id)
    if not result:
        raise HTTPException(status_code=500, detail='Failed to delete')
    await publish_event(
        request,
        EVENTS.CALENDAR_EVENT_DELETED,
        actor=user,
        subject_id=event_id,
        data={'calendar_id': event.calendar_id, 'title': event.title},
    )
    return {'status': True}


@router.post('/events/{event_id}/rsvp', response_model=dict)
async def rsvp_event(
    request: Request, event_id: str, form_data: RSVPForm, user: UserModel = Depends(get_verified_user)
):
    """Update own RSVP status for an event."""
    await check_calendar_permission(request, user)
    if form_data.status not in ('accepted', 'declined', 'tentative', 'pending'):
        raise HTTPException(status_code=400, detail='Invalid status')

    result = await CalendarEventAttendees.update_rsvp(event_id, user.id, form_data.status)
    if not result:
        raise HTTPException(status_code=404, detail='Not an attendee of this event')
    await publish_event(
        request,
        EVENTS.CALENDAR_EVENT_RSVP_UPDATED,
        actor=user,
        subject_id=event_id,
        data={'status': result.status},
    )
    return {'status': True, 'rsvp': result.status}


# Calendar by ID (dynamic path — MUST come after /events* routes)


@router.get('/{calendar_id}', response_model=CalendarModel)
async def get_calendar_by_id(request: Request, calendar_id: str, user: UserModel = Depends(get_verified_user)):
    await check_calendar_permission(request, user)
    cal = await _check_calendar_access(calendar_id, user, 'read')
    return _hide_calendar_secrets(cal, user)


@router.post('/{calendar_id}/update', response_model=CalendarModel)
async def update_calendar(
    request: Request, calendar_id: str, form_data: CalendarUpdateForm, user: UserModel = Depends(get_verified_user)
):
    await check_calendar_permission(request, user)
    await _check_calendar_access(calendar_id, user, 'write')

    if form_data.data is not None:
        form_data.data = _client_data(form_data.data)
    updated = await Calendars.update_calendar_by_id(calendar_id, form_data)
    if not updated:
        raise HTTPException(status_code=500, detail='Failed to update')
    await publish_event(
        request,
        EVENTS.CALENDAR_UPDATED,
        actor=user,
        subject_id=updated.id,
        data={'name': updated.name},
    )
    return _hide_calendar_secrets(updated, user)


class CalendarAccessGrantsForm(BaseModel):
    access_grants: list[dict]


@router.post('/{calendar_id}/access/update', response_model=CalendarModel)
async def update_calendar_access_by_id(
    request: Request,
    calendar_id: str,
    form_data: CalendarAccessGrantsForm,
    user: UserModel = Depends(get_verified_user),
):
    await check_calendar_permission(request, user)
    cal = await _check_calendar_access(calendar_id, user, 'write')
    if cal.user_id != user.id and user.role != 'admin':
        raise HTTPException(status_code=403, detail='Only owner can manage sharing')

    grants = await validate_access_grants(
        await Config.get('user.permissions'), user.id, user.role, form_data.access_grants, resource_type='calendar'
    )
    cal.access_grants = await AccessGrants.set_access_grants('calendar', calendar_id, grants)
    await publish_event(request, EVENTS.CALENDAR_UPDATED, actor=user, subject_id=cal.id, data={'name': cal.name})
    return _hide_calendar_secrets(cal, user)


@router.post('/{calendar_id}/refresh', response_model=CalendarModel)
async def refresh_calendar(request: Request, calendar_id: str, user: UserModel = Depends(get_verified_user)):
    """Fetch a subscribed or CalDAV calendar's events now. A failure is returned in data.source.error."""
    await check_calendar_permission(request, user)
    cal = await _check_calendar_owner(calendar_id, user)
    if not (cal.data or {}).get('source'):
        raise HTTPException(status_code=400, detail='Only a subscribed calendar can be refreshed')
    await _check_calendar_feature(
        'calendar.subscriptions.enable' if _is_subscription(cal) else 'calendar.caldav.enable'
    )
    cal = await refresh_subscribed_calendar(calendar_id)
    await publish_event(request, EVENTS.CALENDAR_UPDATED, actor=user, subject_id=cal.id, data={'name': cal.name})
    return _hide_calendar_secrets(cal, user)


class CalDAVPasswordForm(BaseModel):
    password: str


@router.post('/{calendar_id}/password', response_model=CalendarModel)
async def update_caldav_password(
    request: Request, calendar_id: str, form_data: CalDAVPasswordForm, user: UserModel = Depends(get_verified_user)
):
    """Replace a CalDAV calendar's password, then sync it."""
    await check_calendar_permission(request, user)
    await _check_calendar_feature('calendar.caldav.enable')
    cal = await _check_calendar_owner(calendar_id, user)
    source = (cal.data or {}).get('source') or {}
    if source.get('type') != 'caldav':
        raise HTTPException(status_code=400, detail='Only a CalDAV calendar has a password')
    await Calendars.update_calendar_data(
        calendar_id, 'source', {**source, 'password': encrypt_password(form_data.password), 'error': None}
    )
    cal = await refresh_subscribed_calendar(calendar_id)
    await publish_event(request, EVENTS.CALENDAR_UPDATED, actor=user, subject_id=cal.id, data={'name': cal.name})
    return _hide_calendar_secrets(cal, user)


@router.post('/{calendar_id}/import')
async def import_calendar_file(
    request: Request,
    calendar_id: str,
    file: UploadFile = File(...),
    user: UserModel = Depends(get_verified_user),
):
    """Copy an .ics file's events into a calendar. Importing the same file again updates them."""
    await check_calendar_permission(request, user)
    cal = await _check_event_write_access(calendar_id, user)
    if (cal.data or {}).get('source'):
        raise HTTPException(status_code=400, detail='Import into a calendar of your own, not one kept on a server')
    max_bytes = await ics_max_bytes()
    content = await file.read(max_bytes + 1 if max_bytes else -1)
    if max_bytes is not None and len(content) > max_bytes:
        raise HTTPException(status_code=413, detail='The file is larger than the upload size limit')
    try:
        parsed = await asyncio.to_thread(parse_ics, content, user.timezone)
        unsupported = await validate_calendar_rrules(
            [event['rrule'] for event in parsed['events'].values()], drop_unsupported=True
        )
        for event in parsed['events'].values():
            if event['rrule'] in unsupported:
                event['rrule'] = None
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    await CalendarEvents.sync_calendar_events(calendar_id, user.id, ical_events(calendar_id, parsed['events']))
    await publish_event(request, EVENTS.CALENDAR_UPDATED, actor=user, subject_id=calendar_id, data={})
    return {'count': len(parsed['events'])}


@router.post('/{calendar_id}/publish', response_model=CalendarModel)
async def publish_calendar(request: Request, calendar_id: str, user: UserModel = Depends(get_verified_user)):
    """Publish a calendar as an iCal link, or reset the link so the old one stops working."""
    await check_calendar_permission(request, user)
    await _check_calendar_feature('calendar.publishing.enable')
    cal = await _check_calendar_owner(calendar_id, user)
    if (cal.data or {}).get('source'):
        raise HTTPException(status_code=400, detail='A subscribed calendar cannot be published')
    cal = await Calendars.update_calendar_data(calendar_id, 'publish', {'token': secrets.token_urlsafe(32)})
    await publish_event(request, EVENTS.CALENDAR_UPDATED, actor=user, subject_id=cal.id, data={'name': cal.name})
    return _hide_calendar_secrets(cal, user)


@router.delete('/{calendar_id}/publish', response_model=CalendarModel)
async def unpublish_calendar(request: Request, calendar_id: str, user: UserModel = Depends(get_verified_user)):
    await check_calendar_permission(request, user)
    await _check_calendar_owner(calendar_id, user)
    cal = await Calendars.update_calendar_data(calendar_id, 'publish', None)
    _published_ics_cache.pop(calendar_id, None)
    await publish_event(request, EVENTS.CALENDAR_UPDATED, actor=user, subject_id=cal.id, data={'name': cal.name})
    return _hide_calendar_secrets(cal, user)


@router.api_route('/{calendar_id}/publish/{token}.ics', methods=['GET', 'HEAD'])
async def get_published_calendar(request: Request, calendar_id: str, token: str):
    """Public: the token in the URL is the credential."""
    cal = await Calendars.get_calendar_by_id(calendar_id)
    published = ((cal.data or {}).get('publish') or {}).get('token') if cal else None
    config = await Config.get_many('calendar.enable', 'calendar.publishing.enable', 'user.permissions')
    owner = await Users.get_user_by_id(cal.user_id) if published else None
    if (
        not published
        or not hmac.compare_digest(published, token)
        or not config.get('calendar.enable')
        or not config.get('calendar.publishing.enable')
        or not is_verified_user(owner)
        or (
            owner.role != 'admin'
            and not await has_permission(owner.id, 'features.calendar', config.get('user.permissions'))
        )
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ERROR_MESSAGES.NOT_FOUND)

    count, latest = await CalendarEvents.get_events_version_by_calendar(calendar_id)
    version_key = '\0'.join((cal.name, owner.timezone or '', str(count), str(latest))).encode()
    etag = f'W/"{hashlib.sha256(version_key).hexdigest()}"'
    headers = {'ETag': etag, 'Cache-Control': 'private, no-cache'}
    if request.headers.get('If-None-Match') == etag:
        return Response(status_code=304, headers=headers)

    if request.method == 'HEAD':
        response = Response(media_type='text/calendar; charset=utf-8', headers=headers)
        del response.headers['Content-Length']
        return response

    entry = _published_ics_cache.get(calendar_id)
    if entry and entry[0] == etag:
        _published_ics_cache.move_to_end(calendar_id)
        return Response(content=entry[1], media_type='text/calendar; charset=utf-8', headers=headers)

    async with _published_ics_locks.setdefault(calendar_id, asyncio.Lock()):
        entry = _published_ics_cache.get(calendar_id)
        if entry and entry[0] == etag:
            _published_ics_cache.move_to_end(calendar_id)
            return Response(content=entry[1], media_type='text/calendar; charset=utf-8', headers=headers)
        events = await CalendarEvents.get_events_by_calendar(calendar_id)
        latest = max((event.updated_at for event in events), default=0)
        version_key = '\0'.join((cal.name, owner.timezone or '', str(len(events)), str(latest))).encode()
        etag = f'W/"{hashlib.sha256(version_key).hexdigest()}"'
        headers['ETag'] = etag
        body = await asyncio.to_thread(build_ics, cal, events, owner.timezone)
        if len(body) <= PUBLISHED_ICS_CACHE_MAX_BYTES:
            _published_ics_cache[calendar_id] = (etag, body)
            _published_ics_cache.move_to_end(calendar_id)
            while (
                len(_published_ics_cache) > PUBLISHED_ICS_CACHE_MAX_ITEMS
                or sum(len(item[1]) for item in _published_ics_cache.values()) > PUBLISHED_ICS_CACHE_MAX_BYTES
            ):
                _published_ics_cache.popitem(last=False)
        else:
            _published_ics_cache.pop(calendar_id, None)
    return Response(content=body, media_type='text/calendar; charset=utf-8', headers=headers)


@router.delete('/{calendar_id}/delete')
async def delete_calendar(request: Request, calendar_id: str, user: UserModel = Depends(get_verified_user)):
    await check_calendar_permission(request, user)

    # Block deletion of the virtual Scheduled Tasks calendar
    if calendar_id == SCHEDULED_TASKS_CALENDAR_ID:
        raise HTTPException(status_code=400, detail='System calendars cannot be deleted')

    cal = await _check_calendar_access(calendar_id, user, 'write')

    # Only owner/admin can delete
    if cal.user_id != user.id and user.role != 'admin':
        raise HTTPException(status_code=403, detail='Only owner can delete calendar')

    # Block deletion of default calendar
    if cal.is_default:
        raise HTTPException(status_code=400, detail='Default calendar cannot be deleted')

    result = await Calendars.delete_calendar_by_id(calendar_id)
    if not result:
        raise HTTPException(status_code=500, detail='Failed to delete')
    _published_ics_cache.pop(calendar_id, None)
    await publish_event(
        request,
        EVENTS.CALENDAR_DELETED,
        actor=user,
        subject_id=calendar_id,
        data={'name': cal.name},
    )
    return {'status': True}


@router.post('/{calendar_id}/default')
async def set_default_calendar(request: Request, calendar_id: str, user: UserModel = Depends(get_verified_user)):
    await check_calendar_permission(request, user)
    await _check_event_write_access(calendar_id, user)
    cal = await Calendars.set_default_calendar(user.id, calendar_id)
    if not cal:
        raise HTTPException(status_code=404, detail='Calendar not found')
    await publish_event(
        request,
        EVENTS.CALENDAR_DEFAULT_UPDATED,
        actor=user,
        subject_id=cal.id,
        data={'name': cal.name},
    )
    return cal
