import logging
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from open_webui.constants import ERROR_MESSAGES
from open_webui.events import EVENTS, publish_event
from open_webui.models.access_grants import AccessGrants
from open_webui.models.calendar import (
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
)
from open_webui.models.config import Config
from open_webui.models.groups import Groups
from open_webui.models.users import UserModel
from open_webui.utils.access_control import filter_allowed_access_grants, has_permission, validate_access_grants
from open_webui.utils.auth import get_verified_user
from open_webui.utils.calendar import expand_recurring_event
from open_webui.utils.recurrence import (
    RecurrenceEvaluationTimeout,
    evaluate_recurrence,
    next_run_ns,
    schedule_start_ns,
)
from pydantic import BaseModel

log = logging.getLogger(__name__)

router = APIRouter()

SCHEDULED_TASKS_CALENDAR_ID = '__scheduled_tasks__'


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


# Calendar CRUD (static paths first)


@router.get('/', response_model=list[CalendarModel])
async def get_calendars(request: Request, user: UserModel = Depends(get_verified_user)):
    """List user's calendars (owned + shared), plus a virtual Scheduled Tasks calendar
    when automations are available."""
    await check_calendar_permission(request, user)
    calendars = await Calendars.get_calendars_by_user(user.id)

    if await _user_has_automations(request, user):
        now = int(time.time_ns())
        calendars.append(
            CalendarModel(
                id=SCHEDULED_TASKS_CALENDAR_ID,
                user_id=user.id,
                name='Scheduled Tasks',
                color='#8b5cf6',
                is_default=False,
                is_system=True,
                created_at=now,
                updated_at=now,
            )
        )

    return calendars


@router.post('/create', response_model=CalendarModel)
async def create_calendar(request: Request, form_data: CalendarForm, user: UserModel = Depends(get_verified_user)):
    """Create a new user calendar."""
    await check_calendar_permission(request, user)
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


# Event CRUD (before /{calendar_id} to avoid route conflicts)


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
    expanded = []
    for event in events:
        event_dict = event.model_dump()
        if event_dict.get('rrule'):
            try:
                instances = await evaluate_recurrence(
                    expand_recurring_event, event_dict, start_ns, end_ns, user.timezone
                )
            except RecurrenceEvaluationTimeout:
                log.warning(f'Timed out expanding RRULE for event {event.id}: {event.rrule}')
                instances = [event_dict]
            for inst in instances:
                expanded.append(CalendarEventUserResponse(**{**inst, 'user': event.user}))
        else:
            expanded.append(event)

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
                            start_at = schedule_start_ns(rrule_str, user.timezone)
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

    return [e.model_dump() if hasattr(e, 'model_dump') else e for e in expanded]


@router.post('/events/create', response_model=CalendarEventModel)
async def create_event(request: Request, form_data: CalendarEventForm, user: UserModel = Depends(get_verified_user)):
    await check_calendar_permission(request, user)
    await _check_calendar_access(form_data.calendar_id, user, 'write')
    try:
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

    await _check_calendar_access(event.calendar_id, user, 'write')

    # A new calendar_id in the form moves the event; require write access on the
    # destination too, mirroring create_event. Without this, write on the source
    # calendar alone is enough to inject an event into any other calendar.
    if form_data.calendar_id is not None and form_data.calendar_id != event.calendar_id:
        await _check_calendar_access(form_data.calendar_id, user, 'write')

    try:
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

    await _check_calendar_access(event.calendar_id, user, 'write')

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
    return cal


@router.post('/{calendar_id}/update', response_model=CalendarModel)
async def update_calendar(
    request: Request, calendar_id: str, form_data: CalendarUpdateForm, user: UserModel = Depends(get_verified_user)
):
    await check_calendar_permission(request, user)
    await _check_calendar_access(calendar_id, user, 'write')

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
    return updated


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
    return cal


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
