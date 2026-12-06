"""
Calendar utilities.

RRULE expansion reusing the automation infra, and iCalendar (RFC 5545) for
subscribed, imported and published calendars.
"""

import asyncio
import datetime as dt
import hashlib
import logging
import time
import uuid
from typing import Optional
from zoneinfo import ZoneInfo

import icalendar
from dateutil.rrule import rrulestr
from open_webui.utils.recurrence import _resolve_tz

log = logging.getLogger(__name__)


def expand_recurring_event(
    event_dict: dict,
    range_start_ns: int,
    range_end_ns: int,
    tz: str | None = None,
    max_instances: int = 5000,
) -> list[dict]:
    """Expand a recurring event into individual instances within a date range.

    Takes an event dict (from CalendarEventModel.model_dump()) and produces
    one dict per occurrence, with adjusted start_at / end_at.
    """
    rrule_str = event_dict.get('rrule')
    if not rrule_str:
        return [event_dict]
    if 'EXRULE' in rrule_str.upper():
        log.warning(f'EXRULE is not supported for event {event_dict.get("id")}: {rrule_str}')
        return [event_dict]

    user_timezone = _resolve_tz(tz)

    def to_local_datetime(timestamp_ns: int) -> dt.datetime:
        return dt.datetime.fromtimestamp(timestamp_ns / 1_000_000_000, tz=user_timezone).replace(tzinfo=None)

    range_start = to_local_datetime(range_start_ns)
    range_end = to_local_datetime(range_end_ns)

    original_start_ns = event_dict['start_at']
    original_start = to_local_datetime(original_start_ns)
    rule_str = '\n'.join(part for part in rrule_str.split() if not part.upper().startswith('DTSTART')) or rrule_str

    try:
        # Anchor to the event's real start so day-of-week / day-of-month are correct
        rule = rrulestr(rule_str, dtstart=original_start, ignoretz=True)
    except Exception:
        log.warning(f'Failed to parse RRULE for event {event_dict.get("id")}: {rrule_str}')
        return [event_dict]

    original_end_ns = event_dict.get('end_at')
    duration_ns = (original_end_ns - original_start_ns) if original_end_ns else None
    # Look back by the event length so occurrences still running at range start are found
    event_length = dt.timedelta(microseconds=max(duration_ns or 0, 0) // 1000)
    scan_start = range_start - dt.timedelta(days=1) - event_length

    instances = []
    previous_start = None
    for occurrence_start in rule.xafter(scan_start, inc=True):
        if occurrence_start >= range_end or occurrence_start == previous_start:
            break
        previous_start = occurrence_start

        instance_start_ns = int(occurrence_start.replace(tzinfo=user_timezone).timestamp() * 1_000_000_000)
        instance_end_ns = (instance_start_ns + duration_ns) if duration_ns else None

        if instance_start_ns >= range_start_ns or (instance_end_ns and instance_end_ns > range_start_ns):
            instance = {
                **event_dict,
                'start_at': instance_start_ns,
                'end_at': instance_end_ns,
                'instance_id': f'{event_dict["id"]}_{instance_start_ns}',
            }
            instances.append(instance)
            if len(instances) >= max_instances:
                break

    return instances


def ns_from_date(year: int, month: int, day: int, tz: str | None = None) -> int:
    """Create epoch nanoseconds from a date."""
    if tz:
        date_time = dt.datetime(year, month, day, tzinfo=ZoneInfo(tz))
    else:
        date_time = dt.datetime(year, month, day)
    return int(date_time.timestamp() * 1_000_000_000)


# iCalendar

NS = 1_000_000_000
ICAL_PRODID = '-//Open WebUI//Calendar//EN'


def _wall_time(value: dt.date, zone) -> str:
    """A date or time as the local wall-clock text that stored rules use."""
    if not isinstance(value, dt.datetime):
        return f'{value:%Y%m%d}T000000'
    if value.tzinfo:
        value = value.astimezone(zone).replace(tzinfo=None)
    return f'{value:%Y%m%dT%H%M%S}'


def _day_start_ns(day: dt.date, zone) -> int:
    return int(dt.datetime(day.year, day.month, day.day, tzinfo=zone).timestamp() * NS)


def _duration(component, name: str) -> Optional[dt.timedelta]:
    value = component.get(name)
    if value is None:
        return None
    try:
        parsed = value.dt if hasattr(value, 'dt') else icalendar.vDuration.from_ical(str(value))
    except Exception:
        return None
    return parsed if isinstance(parsed, dt.timedelta) and parsed > dt.timedelta(0) else None


def _alert_minutes(event) -> int:
    """The first reminder before the start, or -1 (no reminder) when the event has none."""
    for alarm in event.walk('VALARM'):
        trigger = alarm.get('TRIGGER')
        if trigger is None or str(trigger.params.get('RELATED', 'START')).upper() != 'START':
            continue
        if isinstance(trigger.dt, dt.timedelta) and trigger.dt <= dt.timedelta(0):
            return int(-trigger.dt.total_seconds() // 60)
    return -1


def _rule(event, zone) -> str:
    recur = icalendar.vRecur.from_ical(event['RRULE'].to_ical().decode())
    until = recur.get('UNTIL')
    # Stored rules are read in wall-clock time, so a UTC UNTIL is moved into the event's timezone.
    if until and isinstance(until[0], dt.datetime) and until[0].tzinfo:
        recur['UNTIL'] = [until[0].astimezone(zone).replace(tzinfo=None)]
    return icalendar.vRecur(recur).to_ical().decode()


def _exdates(event, zone) -> list[str]:
    values = event.get('EXDATE') or []
    return [
        _wall_time(item.dt, zone) for value in (values if isinstance(values, list) else [values]) for item in value.dts
    ]


def parse_ics(content: bytes, tz: Optional[str] = None) -> dict:
    """Read an iCalendar file into event fields, keyed by UID and RECURRENCE-ID.

    All-day events start at local midnight in *tz* and end at 23:59 of their
    last day, as the event editor saves them. A changed occurrence of a
    repeating event becomes its own event, and its time is skipped by the
    series. Raises ValueError when the content is not iCalendar.
    """
    try:
        cal = icalendar.Calendar.from_ical(content)
    except Exception as e:
        raise ValueError('The link or file is not an iCalendar (.ics) calendar') from e
    if cal.name != 'VCALENDAR':
        raise ValueError('The link or file is not an iCalendar (.ics) calendar')

    owner_zone = _resolve_tz(tz)
    floating_zone = _resolve_tz(str(cal.get('X-WR-TIMEZONE') or '')) or owner_zone

    events: dict[str, dict] = {}
    series: dict[str, tuple[dict, str, list[str], object]] = {}
    changed: dict[str, list] = {}
    for item in cal.walk('VEVENT'):
        if item.get('DTSTART') is None or str(item.get('STATUS', '')).upper() == 'CANCELLED':
            continue
        uid = str(item.get('UID') or '') or hashlib.sha256(item.to_ical()).hexdigest()
        recurrence_id = item.get('RECURRENCE-ID')

        start = item.decoded('DTSTART')
        end = item.decoded('DTEND') if item.get('DTEND') is not None else None
        if end is None and item.get('DURATION') is not None:
            end = start + item.decoded('DURATION')

        all_day = not isinstance(start, dt.datetime)
        tzid = None
        if all_day:
            zone = owner_zone
            start_ns = _day_start_ns(start, zone)
            last = end if isinstance(end, dt.date) and not isinstance(end, dt.datetime) and end > start else None
            end_ns = _day_start_ns(last or start + dt.timedelta(days=1), zone) - 60 * NS
        else:
            if start.tzinfo is None:
                start = start.replace(tzinfo=floating_zone)
            zone = start.tzinfo
            tzid = getattr(zone, 'key', None) or ('UTC' if zone is dt.timezone.utc else None)
            start_ns = int(start.timestamp() * NS)
            end_ns = None
            if isinstance(end, dt.datetime):
                end_ns = int((end if end.tzinfo else end.replace(tzinfo=zone)).timestamp() * NS)
                if end_ns <= start_ns:
                    end_ns = None

        event = {
            'title': str(item.get('SUMMARY') or '').strip(),
            'description': str(item.get('DESCRIPTION') or '').strip() or None,
            'location': str(item.get('LOCATION') or '').strip() or None,
            'start_at': start_ns,
            'end_at': end_ns,
            'all_day': all_day,
            'rrule': None,
            'data': {'tzid': tzid} if tzid else None,
            'meta': {'alert_minutes': _alert_minutes(item)},
        }
        if recurrence_id is not None:
            changed.setdefault(uid, []).append(recurrence_id.dt)
            events[f'{uid}/{_wall_time(recurrence_id.dt, dt.timezone.utc)}'] = event
            continue
        events[uid] = event
        if item.get('RRULE') is not None:
            series[uid] = (event, _rule(item, zone), _exdates(item, zone), zone)

    for uid, (event, rule, skipped, zone) in series.items():
        skipped = sorted({*skipped, *(_wall_time(value, zone) for value in changed.get(uid, []))})
        event['rrule'] = '\n'.join([f'RRULE:{rule}', *([f'EXDATE:{",".join(skipped)}'] if skipped else [])])

    return {
        'name': str(cal.get('X-WR-CALNAME') or cal.get('NAME') or '').strip() or None,
        'refresh_interval': _duration(cal, 'REFRESH-INTERVAL') or _duration(cal, 'X-PUBLISHED-TTL'),
        'events': events,
    }


def ical_events(calendar_id: str, events: dict[str, dict]) -> list[dict]:
    """Give parsed events stable ids, so a refresh or a second import updates them in place."""
    return [
        {**event, 'id': str(uuid.uuid5(uuid.NAMESPACE_URL, f'{calendar_id}/{key}'))} for key, event in events.items()
    ]


def build_ics(calendar, events: list, tz: Optional[str] = None) -> bytes:
    """Write a calendar's events as iCalendar. Repeating events keep the owner's timezone, the rest are in UTC."""
    zone = _resolve_tz(tz)
    cal = icalendar.Calendar()
    cal.add('prodid', ICAL_PRODID)
    cal.add('version', '2.0')
    cal.add('calscale', 'GREGORIAN')
    cal.add('method', 'PUBLISH')
    cal.add('name', calendar.name)
    cal.add('x-wr-calname', calendar.name)

    now = dt.datetime.now(dt.timezone.utc)
    for event in events:
        item = icalendar.Event()
        item.add('uid', event.id)
        item.add('dtstamp', now)
        event_zone = _resolve_tz((event.data or {}).get('tzid')) or zone
        if event.all_day:
            start = dt.datetime.fromtimestamp(event.start_at / NS, tz=zone).date()
            last = dt.datetime.fromtimestamp(event.end_at / NS, tz=zone).date() if event.end_at else start
            item.add('dtstart', start)
            item.add('dtend', max(last, start) + dt.timedelta(days=1))
        else:
            # A rule repeats in wall-clock time, so a repeating event keeps its timezone.
            out_zone = event_zone if event.rrule else dt.timezone.utc
            item.add('dtstart', dt.datetime.fromtimestamp(event.start_at / NS, tz=out_zone))
            if event.end_at:
                item.add('dtend', dt.datetime.fromtimestamp(event.end_at / NS, tz=out_zone))
        item.add('summary', event.title)
        if event.description:
            item.add('description', event.description)
        if event.location:
            item.add('location', event.location)
        item.add('created', dt.datetime.fromtimestamp(event.created_at / NS, tz=dt.timezone.utc))
        item.add('last-modified', dt.datetime.fromtimestamp(event.updated_at / NS, tz=dt.timezone.utc))

        for line in (event.rrule or '').split():
            name, _, value = line.partition(':') if ':' in line else ('RRULE', '', line)
            if name.upper() == 'RRULE':
                recur = icalendar.vRecur.from_ical(value)
                until = recur.get('UNTIL')
                # RFC 5545: with a zoned DTSTART, UNTIL is in UTC.
                if until and isinstance(until[0], dt.datetime) and not until[0].tzinfo and not event.all_day:
                    recur['UNTIL'] = [until[0].replace(tzinfo=event_zone).astimezone(dt.timezone.utc)]
                item.add('rrule', recur)
            elif name.upper() == 'EXDATE':
                for text in value.split(','):
                    day = dt.datetime.strptime(text[:15], '%Y%m%dT%H%M%S')
                    item.add('exdate', day.date() if event.all_day else day.replace(tzinfo=event_zone))
        cal.add_component(item)

    cal.add_missing_timezones()
    return cal.to_ical()


def ics_url(url: str) -> str:
    """webcal:// is https:// that a calendar app opens."""
    url = url.strip()
    for scheme in ('webcal://', 'webcals://'):
        if url.lower().startswith(scheme):
            return 'https://' + url[len(scheme) :]
    return url


async def ics_max_bytes() -> Optional[int]:
    from open_webui.models.config import Config

    try:
        max_size_mb = int(await Config.get('rag.file.max_size') or 0)
    except (TypeError, ValueError):
        max_size_mb = 0
    return max_size_mb * 1024 * 1024 if max_size_mb > 0 else None


async def fetch_ics(url: str, etag: Optional[str] = None, last_modified: Optional[str] = None):
    """Fetch an iCal link. Returns (None, {}) when the server says it has not changed."""
    from open_webui.env import AIOHTTP_CLIENT_ALLOW_REDIRECTS, AIOHTTP_CLIENT_SESSION_SSL
    from open_webui.retrieval.web.utils import get_ssrf_safe_session, validate_url

    max_bytes = await ics_max_bytes()
    await asyncio.to_thread(validate_url, url)
    headers = {'Accept': 'text/calendar', 'Accept-Encoding': 'identity'}
    if etag:
        headers['If-None-Match'] = etag
    if last_modified:
        headers['If-Modified-Since'] = last_modified
    async with get_ssrf_safe_session() as session:
        async with session.get(
            url, ssl=AIOHTTP_CLIENT_SESSION_SSL, allow_redirects=AIOHTTP_CLIENT_ALLOW_REDIRECTS, headers=headers
        ) as response:
            if response.status == 304:
                return None, {}
            response.raise_for_status()
            if any(e.lower() not in ('', 'identity') for e in response.headers.getall('Content-Encoding', ())):
                raise ValueError('The calendar server sent a compressed response')
            body = bytearray()
            async for chunk in response.content.iter_chunked(64 * 1024):
                body.extend(chunk)
                if max_bytes is not None and len(body) > max_bytes:
                    raise ValueError('The calendar is larger than the upload size limit')
            return bytes(body), {
                'etag': response.headers.get('ETag'),
                'last_modified': response.headers.get('Last-Modified'),
            }


def next_sync_ns(source: dict, now_ns: int) -> int:
    """The feed's own refresh interval, or else as often as calendar alerts look ahead."""
    from open_webui.utils.automations import CALENDAR_ALERT_LOOKAHEAD_MINUTES

    return now_ns + (source.get('refresh_interval') or CALENDAR_ALERT_LOOKAHEAD_MINUTES * 60) * NS


async def refresh_subscribed_calendar(calendar_id: str):
    """Fetch a subscribed calendar's link and make its events match. A failure is kept on the calendar."""
    from open_webui.models.calendar import CalendarEvents, Calendars
    from open_webui.models.users import Users

    cal = await Calendars.get_calendar_by_id(calendar_id)
    source = (cal.data or {}).get('source') if cal else None
    if not source:
        return cal

    now = time.time_ns()
    try:
        content, headers = await fetch_ics(source['url'], source.get('etag'), source.get('last_modified'))
        if content is not None:
            owner = await Users.get_user_by_id(cal.user_id)
            parsed = parse_ics(content, owner.timezone if owner else None)
            await CalendarEvents.sync_calendar_events(
                cal.id, cal.user_id, ical_events(cal.id, parsed['events']), delete_missing=True
            )
            interval = parsed['refresh_interval']
            source = {**source, **headers, 'refresh_interval': int(interval.total_seconds()) if interval else None}
        source = {**source, 'synced_at': now, 'error': None}
    except Exception as e:
        log.warning(f'Failed to refresh subscribed calendar {calendar_id}: {e}')
        source = {**source, 'error': str(e) or e.__class__.__name__}

    return await Calendars.update_calendar_data(cal.id, 'source', {**source, 'next_sync_at': next_sync_ns(source, now)})


async def refresh_due_subscribed_calendars() -> None:
    from open_webui.models.calendar import Calendars
    from open_webui.utils.automations import CALENDAR_ALERT_LOOKAHEAD_MINUTES

    for calendar_id in await Calendars.claim_due_subscriptions(
        time.time_ns(), CALENDAR_ALERT_LOOKAHEAD_MINUTES * 60 * NS, limit=10
    ):
        asyncio.create_task(refresh_subscribed_calendar(calendar_id))
