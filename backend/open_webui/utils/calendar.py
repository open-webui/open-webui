"""
Calendar utilities.

RRULE expansion reusing the automation infra, iCalendar (RFC 5545) for
subscribed, imported and published calendars, and CalDAV (RFC 4791) for
calendars kept on a server both ways.
"""

import asyncio
import base64
import datetime as dt
import hashlib
import logging
import re
import time
import uuid
from typing import Optional
from urllib.parse import unquote, urljoin, urlsplit
from xml.etree import ElementTree
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo, available_timezones

import aiohttp
import icalendar
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from dateutil.rrule import rruleset, rrulestr
from icalendar.parser import Contentlines
from open_webui.utils.recurrence import RecurrenceEvaluationTimeout, _resolve_tz, evaluate_recurrence

log = logging.getLogger(__name__)

MAX_EXPANDED_OCCURRENCES = 200_000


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

    rules = rule._rrule if isinstance(rule, rruleset) else [rule]
    if any(entry._interval < 1 for entry in rules):
        log.warning('Invalid RRULE interval for event %s: %s', event_dict.get('id'), rrule_str)
        return [event_dict]

    original_end_ns = event_dict.get('end_at')
    duration_ns = (original_end_ns - original_start_ns) if original_end_ns else None
    # Look back by the event length so occurrences still running at range start are found
    event_length = dt.timedelta(microseconds=max(duration_ns or 0, 0) // 1000)
    scan_start = range_start - dt.timedelta(days=1) - event_length

    instances = []
    previous_start = None
    try:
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
    except (ValueError, IndexError, TypeError) as e:
        log.warning('Failed to expand RRULE for event %s (%s): %s', event_dict.get('id'), rrule_str, e)
        return [event_dict]

    return instances


def _expand_recurring_events(
    events: list[dict],
    start_ns: int,
    end_ns: int,
    tz: str | None,
    max_instances: int,
) -> list[list[dict]]:
    # An imported event repeats in its own timezone.
    return [
        expand_recurring_event(event, start_ns, end_ns, (event.get('data') or {}).get('tzid') or tz, max_instances)
        for event in events
    ]


async def expand_events(events: list, start_ns: int, end_ns: int, tz: str | None) -> list[dict]:
    """List each event once per occurrence in the range. Repeating events share MAX_EXPANDED_OCCURRENCES evenly."""
    event_dicts = [event.model_dump() for event in events]
    recurring = [event_dict for event_dict in event_dicts if event_dict.get('rrule')]
    if not recurring:
        return event_dicts
    max_instances = max(1, min(5000, MAX_EXPANDED_OCCURRENCES // len(recurring)))
    try:
        expanded_groups = await evaluate_recurrence(
            _expand_recurring_events, recurring, start_ns, end_ns, tz, max_instances
        )
    except RecurrenceEvaluationTimeout:
        log.warning('Timed out expanding %s recurring calendar events', len(recurring))
        return event_dicts
    groups = iter(expanded_groups)
    expanded = []
    for event_dict in event_dicts:
        expanded.extend(next(groups) if event_dict.get('rrule') else [event_dict])
    return expanded


def ns_from_date(year: int, month: int, day: int, tz: str | None = None) -> int:
    """Create epoch nanoseconds from a date."""
    if tz:
        date_time = dt.datetime(year, month, day, tzinfo=ZoneInfo(tz))
    else:
        date_time = dt.datetime(year, month, day)
    return int(date_time.timestamp() * 1_000_000_000)


# iCalendar

NS = 1_000_000_000
MIN_EVENT_NS = -(2**63)
MAX_EVENT_NS = 2**63 - 1
MIN_EVENT_YEAR = 1677
MAX_EVENT_YEAR = 2262
ICAL_PRODID = '-//Open WebUI//Calendar//EN'
DEFAULT_ICS_MAX_BYTES = 10 * 1024 * 1024
MAX_VTIMEZONE_RRULES = 64
MIN_VTIMEZONE_YEAR = 1600
VTIMEZONE_RRULE_KEYS = frozenset(
    {
        'FREQ',
        'INTERVAL',
        'COUNT',
        'UNTIL',
        'WKST',
        'BYMONTH',
        'BYMONTHDAY',
        'BYDAY',
        'BYHOUR',
        'BYMINUTE',
        'BYSECOND',
    }
)
DAYS_IN_MONTH = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
VTIMEZONE_BYDAY_RE = re.compile(r'^([+-]?[1-5])?(MO|TU|WE|TH|FR|SA|SU)$')
KNOWN_TIMEZONES = frozenset(available_timezones())
INVALID_ICAL_ERROR = 'The link or file is not an iCalendar (.ics) calendar'


def _parse_ical(content: bytes) -> icalendar.Calendar:
    """Parse iCalendar bytes after checking that any custom VTIMEZONE rules stay yearly."""
    try:
        lines = Contentlines.from_ical(content)
    except ValueError as e:
        raise ValueError(INVALID_ICAL_ERROR) from e

    stack: list[str] = []
    custom_rrules = 0
    vtimezone_rrules = 0
    unsupported_rule = False
    tzid = ''
    tzid_count = 0
    component_rrules = 0
    has_dtstart = False
    dtstart_too_early = False
    max_dtstart_day = 0
    bare_month: Optional[int] = None
    for line in lines:
        if not line or (not stack and 'VTIMEZONE' not in line.upper()):
            continue
        try:
            name, _, value = line.parts()
        except ValueError as e:
            raise ValueError(INVALID_ICAL_ERROR) from e
        prop_name = name.upper()
        if not stack:
            if prop_name == 'BEGIN' and value.strip().upper() == 'VTIMEZONE':
                stack.append('VTIMEZONE')
                vtimezone_rrules = 0
                unsupported_rule = False
                tzid = ''
                tzid_count = 0
            continue
        if len(line.splitlines()) > 1:
            raise ValueError(INVALID_ICAL_ERROR)
        if prop_name == 'BEGIN':
            component = value.strip().upper()
            if len(stack) != 1 or component not in ('STANDARD', 'DAYLIGHT'):
                raise ValueError(INVALID_ICAL_ERROR)
            stack.append(component)
            component_rrules = 0
            has_dtstart = False
            dtstart_too_early = False
            max_dtstart_day = 0
            bare_month = None
        elif prop_name == 'END':
            ended = stack.pop()
            if value.strip().upper() != ended:
                raise ValueError(INVALID_ICAL_ERROR)
            if len(stack) == 1 and ended in ('STANDARD', 'DAYLIGHT') and component_rrules:
                if (
                    not has_dtstart
                    or dtstart_too_early
                    or (bare_month is not None and max_dtstart_day > DAYS_IN_MONTH[bare_month - 1])
                ):
                    unsupported_rule = True
            elif ended == 'VTIMEZONE' and not (tzid_count == 1 and tzid.strip('/') in KNOWN_TIMEZONES):
                if unsupported_rule:
                    raise ValueError('The calendar contains an unsupported timezone rule')
                custom_rrules += vtimezone_rrules
        elif prop_name == 'TZID' and len(stack) == 1:
            tzid = value
            tzid_count += 1
        elif unsupported_rule:
            continue
        elif prop_name == 'DTSTART' and len(stack) == 2 and len(value) >= 8 and value[:8].isdigit():
            has_dtstart = True
            if int(value[:4]) < MIN_VTIMEZONE_YEAR:
                dtstart_too_early = True
            max_dtstart_day = max(max_dtstart_day, int(value[6:8]))
        elif prop_name == 'EXRULE':
            unsupported_rule = True
        elif prop_name == 'RRULE':
            vtimezone_rrules += 1
            component_rrules += 1
            if len(stack) != 2 or component_rrules > 1 or custom_rrules + vtimezone_rrules > MAX_VTIMEZONE_RRULES:
                unsupported_rule = True
                continue
            try:
                recur = icalendar.vRecur.from_ical(value)
            except ValueError:
                unsupported_rule = True
                continue
            if (
                not recur.keys() <= VTIMEZONE_RRULE_KEYS
                or recur.get('FREQ') != ['YEARLY']
                or any(len(values) > 1 for key, values in recur.items() if key != 'BYMONTHDAY')
            ):
                unsupported_rule = True
                continue
            interval = (recur.get('INTERVAL') or [1])[0]
            count = (recur.get('COUNT') or [None])[0]
            bymonth = recur.get('BYMONTH') or []
            month = bymonth[0] if bymonth else None
            if interval < 1 or (count is not None and count < 1) or (month is not None and not 1 <= month <= 12):
                unsupported_rule = True
                continue
            byday = recur.get('BYDAY') or []
            bymonthday = recur.get('BYMONTHDAY') or []
            if byday:
                match = VTIMEZONE_BYDAY_RE.match(str(byday[0]))
                if not match:
                    unsupported_rule = True
                    continue
                ordinal = int(match.group(1)) if match.group(1) else None
                if ordinal is not None:
                    if bymonthday or (month == 2 and abs(ordinal) == 5):
                        unsupported_rule = True
                        continue
                elif month is None or not 1 <= len(bymonthday) <= 7:
                    unsupported_rule = True
                    continue
            elif len(bymonthday) > 1:
                unsupported_rule = True
                continue
            if bymonthday:
                if (
                    month is None
                    or not all(1 <= abs(day) <= 31 for day in bymonthday)
                    or not any(abs(day) <= DAYS_IN_MONTH[month - 1] for day in bymonthday)
                ):
                    unsupported_rule = True
            elif month is not None and not byday:
                bare_month = month

    try:
        return icalendar.Calendar.from_ical(content)
    except Exception as e:
        raise ValueError(INVALID_ICAL_ERROR) from e


def _wall_time(value: dt.date, zone) -> str:
    """A date or time as the local wall-clock text that stored rules use."""
    if not isinstance(value, dt.datetime):
        return f'{value.year:04d}{value.month:02d}{value.day:02d}T000000'
    if value.tzinfo:
        value = value.astimezone(zone).replace(tzinfo=None)
    return f'{value.year:04d}{value.month:02d}{value.day:02d}T{value.hour:02d}{value.minute:02d}{value.second:02d}'


def _to_ns(value: dt.datetime) -> Optional[int]:
    if not (MIN_EVENT_YEAR <= value.year <= MAX_EVENT_YEAR):
        return None
    ns = int(value.timestamp() * NS)
    return ns if MIN_EVENT_NS <= ns <= MAX_EVENT_NS else None


def _day_start_ns(day: dt.date, zone) -> Optional[int]:
    return _to_ns(dt.datetime(day.year, day.month, day.day, tzinfo=zone))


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


def _rule(event: icalendar.Event, zone: Optional[dt.tzinfo]) -> Optional[icalendar.vRecur]:
    raw = event.get('RRULE')
    if not isinstance(raw, icalendar.vRecur):
        return None
    recur = icalendar.vRecur.from_ical(raw.to_ical().decode())
    interval = recur.get('INTERVAL')
    if interval is not None and (len(interval) != 1 or interval[0] < 1):
        return None
    until = recur.get('UNTIL')
    if until and isinstance(until[0], dt.date):
        if until[0].year > MAX_EVENT_YEAR:
            recur.pop('UNTIL', None)
        elif until[0].year < MIN_EVENT_YEAR:
            return None
        # Stored rules are read in wall-clock time, so a UTC UNTIL is moved into the event's timezone.
        elif isinstance(until[0], dt.datetime) and until[0].tzinfo:
            recur['UNTIL'] = [until[0].astimezone(zone).replace(tzinfo=None)]
    return recur


def _advance_start(recur: icalendar.vRecur, start: dt.date, zone: Optional[dt.tzinfo]) -> Optional[tuple[dt.date, int]]:
    """Advance a simple monthly or yearly rule starting before late 1677 to its first in-range start."""
    freq = (recur.get('FREQ') or [None])[0]
    if not isinstance(freq, str) or freq.upper() not in ('YEARLY', 'MONTHLY'):
        return None
    yearly = freq.upper() == 'YEARLY'
    if any(k.upper() not in ('FREQ', 'INTERVAL', 'COUNT', 'UNTIL', 'WKST', 'BYMONTH', 'BYMONTHDAY') for k in recur):
        return None
    if recur.get('BYMONTH') and (not yearly or recur['BYMONTH'] != [start.month]):
        return None
    if recur.get('BYMONTHDAY') and recur['BYMONTHDAY'] != [start.day]:
        return None
    interval = (recur.get('INTERVAL') or [1])[0]
    if not isinstance(interval, int) or interval < 1:
        return None
    count = (recur.get('COUNT') or [None])[0]
    if count is not None and (not isinstance(count, int) or count < 1):
        return None
    until = (recur.get('UNTIL') or [None])[0]
    if isinstance(until, dt.datetime):
        until_dt = until.replace(tzinfo=None)
    elif isinstance(until, dt.date):
        until_dt = dt.datetime(until.year, until.month, until.day, 23, 59, 59)
    else:
        until_dt = None

    all_day = not isinstance(start, dt.datetime)
    min_start = dt.datetime.fromtimestamp(MIN_EVENT_NS // NS + 1, tz=zone).replace(tzinfo=None)
    interval_months = interval * 12 if yearly else interval
    skipped = max(0, ((min_start.year - start.year) * 12 + min_start.month - start.month) // interval_months - 1)
    # Repetitions on days that some months lack cannot be counted without going through them.
    if count is not None and skipped and start.day > 28 and (not yearly or start.month == 2):
        return None
    year, month = divmod(start.year * 12 + start.month - 1 + skipped * interval_months, 12)
    month += 1
    while True:
        if yearly:
            year += interval
        else:
            total = year * 12 + (month - 1) + interval
            year, month = divmod(total, 12)
            month += 1
        if year > MAX_EVENT_YEAR:
            return None
        try:
            next_start = start.replace(year=year, month=month)
        except ValueError:
            continue
        candidate = dt.datetime(year, month, start.day) if all_day else next_start.replace(tzinfo=None)
        if until_dt is not None and candidate > until_dt:
            return None
        skipped += 1
        if count is not None and skipped >= count:
            return None
        if candidate >= min_start:
            start_ns = _day_start_ns(next_start, zone) if all_day else _to_ns(next_start)
            if start_ns is None:
                continue
            if count is not None:
                recur['COUNT'] = [count - skipped]
            return next_start, start_ns


def _exdates(event, zone) -> list[str]:
    values = event.get('EXDATE') or []
    return [
        _wall_time(item.dt, zone)
        for value in (values if isinstance(values, list) else [values])
        if isinstance(value, icalendar.vDDDLists)
        for item in value.dts
        if MIN_EVENT_YEAR <= item.dt.year <= MAX_EVENT_YEAR
    ]


def _event_times(
    item: icalendar.Event,
    owner_zone: Optional[dt.tzinfo],
    floating_zone: Optional[dt.tzinfo],
) -> Optional[dict]:
    """Resolve an event's timestamps, timezone and rule, or None when its dates are out of range."""
    start = item.decoded('DTSTART')
    end = item.decoded('DTEND') if item.get('DTEND') is not None else None
    if not isinstance(start, dt.date):
        return None
    if end is None and item.get('DURATION') is not None:
        try:
            end = start + item.decoded('DURATION')
        except (TypeError, OverflowError):
            return None
    if end is not None and not isinstance(end, dt.date):
        return None

    all_day = not isinstance(start, dt.datetime)
    zone = owner_zone if all_day else (start.tzinfo or floating_zone)
    if not all_day and start.tzinfo is None:
        start = start.replace(tzinfo=zone)

    has_rule = item.get('RECURRENCE-ID') is None and item.get('RRULE') is not None
    recur = _rule(item, zone) if has_rule else None
    if has_rule and recur is None:
        return None

    start_ns = _day_start_ns(start, zone) if all_day else _to_ns(start)
    if start_ns is None:
        if start.year > MIN_EVENT_YEAR or recur is None:
            return None
        advanced = _advance_start(recur, start, zone)
        if advanced is None:
            return None
        next_start, start_ns = advanced
        delta = None
        if all_day and isinstance(end, dt.date) and not isinstance(end, dt.datetime) and end > start:
            delta = end - start
        elif not all_day and isinstance(end, dt.datetime) and (end.tzinfo is None or zone is not None):
            end_dt = end if end.tzinfo else end.replace(tzinfo=zone)
            if end_dt.year <= MAX_EVENT_YEAR and end_dt > start:
                delta = end_dt - start
        try:
            end = next_start + delta if delta else None
        except OverflowError:
            return None
        start = next_start

    rule = recur.to_ical().decode() if recur is not None else None

    if all_day:
        last = end if isinstance(end, dt.date) and not isinstance(end, dt.datetime) and end > start else None
        end_day_ns = _day_start_ns(last or start + dt.timedelta(days=1), zone)
        if end_day_ns is None:
            return None
        return {
            'start_at': start_ns,
            'end_at': end_day_ns - 60 * NS,
            'all_day': True,
            'tzid': None,
            'rule': rule,
            'zone': zone,
        }

    tzid = getattr(zone, 'key', None) or ('UTC' if zone is dt.timezone.utc else None)
    end_ns = None
    if isinstance(end, dt.datetime):
        end_dt = end if end.tzinfo else end.replace(tzinfo=zone)
        end_ns = _to_ns(end_dt)
        if end_ns is None and end_dt.year >= MAX_EVENT_YEAR:
            return None
        if end_ns is not None and end_ns <= start_ns:
            end_ns = None
    return {
        'start_at': start_ns,
        'end_at': end_ns,
        'all_day': False,
        'tzid': tzid,
        'rule': rule,
        'zone': zone,
    }


def parse_ics(content: bytes, tz: Optional[str] = None) -> dict:
    """Read an iCalendar file into event fields, keyed by UID and RECURRENCE-ID.

    All-day events start at local midnight in *tz* and end at 23:59 of their
    last day, as the event editor saves them. A changed occurrence of a
    repeating event becomes its own event, and its time is skipped by the
    series. Raises ValueError when the content is not iCalendar.
    """
    cal = _parse_ical(content)
    if cal.name != 'VCALENDAR':
        raise ValueError(INVALID_ICAL_ERROR)

    owner_zone = _resolve_tz(tz)
    floating_zone = _resolve_tz(str(cal.get('X-WR-TIMEZONE') or '')) or owner_zone

    events: dict[str, dict] = {}
    series: dict[str, tuple[dict, str, list[str], object]] = {}
    changed: dict[str, list] = {}
    for item in cal.walk('VEVENT'):
        if item.get('DTSTART') is None or str(item.get('STATUS', '')).upper() == 'CANCELLED':
            continue
        uid = str(item.get('UID') or '') or hashlib.sha256(item.to_ical()).hexdigest()
        recurrence_id = item.decoded('RECURRENCE-ID', None)
        recurrence_key = None
        if isinstance(recurrence_id, dt.date) and MIN_EVENT_YEAR <= recurrence_id.year <= MAX_EVENT_YEAR:
            try:
                recurrence_key = _wall_time(recurrence_id, dt.timezone.utc)
            except OverflowError:
                recurrence_key = None

        times = (
            _event_times(item, owner_zone, floating_zone)
            if recurrence_id is None or recurrence_key is not None
            else None
        )
        if times is None:
            log.warning('Skipping calendar event with unsupported date: %s', uid)
            continue

        event = {
            'title': str(item.get('SUMMARY') or '').strip(),
            'description': str(item.get('DESCRIPTION') or '').strip() or None,
            'location': str(item.get('LOCATION') or '').strip() or None,
            'start_at': times['start_at'],
            'end_at': times['end_at'],
            'all_day': times['all_day'],
            'rrule': None,
            'data': {'tzid': times['tzid']} if times['tzid'] else None,
            'meta': {'alert_minutes': _alert_minutes(item)},
        }
        if recurrence_key is not None:
            changed.setdefault(uid, []).append(recurrence_id)
            events[f'{uid}/{recurrence_key}'] = event
            continue
        events[uid] = event
        if times['rule']:
            series[uid] = (event, times['rule'], _exdates(item, times['zone']), times['zone'])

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


def _ical_event(event: dict, zone, uid: str) -> icalendar.Event:
    """One event's VEVENT. Repeating events keep their timezone, the rest are in UTC."""
    item = icalendar.Event()
    item.add('uid', uid)
    item.add('dtstamp', dt.datetime.now(dt.timezone.utc))
    event_zone = _resolve_tz((event.get('data') or {}).get('tzid')) or zone
    if event.get('all_day'):
        start = dt.datetime.fromtimestamp(event['start_at'] / NS, tz=zone).date()
        last = dt.datetime.fromtimestamp(event.get('end_at') / NS, tz=zone).date() if event.get('end_at') else start
        item.add('dtstart', start)
        item.add('dtend', max(last, start) + dt.timedelta(days=1))
    else:
        # A rule repeats in wall-clock time, so a repeating event keeps its timezone.
        out_zone = event_zone if event.get('rrule') else dt.timezone.utc
        item.add('dtstart', dt.datetime.fromtimestamp(event['start_at'] / NS, tz=out_zone))
        if event.get('end_at'):
            item.add('dtend', dt.datetime.fromtimestamp(event.get('end_at') / NS, tz=out_zone))
    item.add('summary', event.get('title') or '')
    if event.get('description'):
        item.add('description', event.get('description'))
    if event.get('location'):
        item.add('location', event.get('location'))
    now = time.time_ns()
    item.add('created', dt.datetime.fromtimestamp((event.get('created_at') or now) / NS, tz=dt.timezone.utc))
    item.add('last-modified', dt.datetime.fromtimestamp((event.get('updated_at') or now) / NS, tz=dt.timezone.utc))

    for line in (event.get('rrule') or '').split():
        name, _, value = line.partition(':') if ':' in line else ('RRULE', '', line)
        if name.upper() == 'RRULE':
            recur = icalendar.vRecur.from_ical(value)
            until = recur.get('UNTIL')
            # RFC 5545: with a zoned DTSTART, UNTIL is in UTC.
            if until and isinstance(until[0], dt.datetime) and not until[0].tzinfo and not event.get('all_day'):
                recur['UNTIL'] = [until[0].replace(tzinfo=event_zone).astimezone(dt.timezone.utc)]
            item.add('rrule', recur)
        elif name.upper() == 'EXDATE':
            for text in value.split(','):
                day = dt.datetime.strptime(text[:15], '%Y%m%dT%H%M%S')
                item.add('exdate', day.date() if event.get('all_day') else day.replace(tzinfo=event_zone))
    return item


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

    for event in events:
        cal.add_component(_ical_event(event.model_dump(), zone, event.id))

    cal.add_missing_timezones()
    return cal.to_ical()


def ics_url(url: str) -> str:
    """webcal:// is https:// that a calendar app opens."""
    url = url.strip()
    for scheme in ('webcal://', 'webcals://'):
        if url.lower().startswith(scheme):
            return 'https://' + url[len(scheme) :]
    return url


async def ics_max_bytes() -> int:
    from open_webui.models.config import Config

    try:
        max_size_mb = int(await Config.get('rag.file.max_size') or 0)
    except (TypeError, ValueError):
        max_size_mb = 0
    return max_size_mb * 1024 * 1024 if max_size_mb > 0 else DEFAULT_ICS_MAX_BYTES


async def _read_body(response, max_bytes: int) -> bytes:
    if any(e.lower() not in ('', 'identity') for e in response.headers.getall('Content-Encoding', ())):
        raise ValueError('The calendar server sent a compressed response')
    body = bytearray()
    async for chunk in response.content.iter_chunked(64 * 1024):
        body.extend(chunk)
        if len(body) > max_bytes:
            raise ValueError('The calendar is larger than the upload size limit')
    return bytes(body)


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
            return await _read_body(response, max_bytes), {
                'etag': response.headers.get('ETag'),
                'last_modified': response.headers.get('Last-Modified'),
            }


def next_sync_ns(source: dict, now_ns: int) -> int:
    """The feed's own refresh interval, or else as often as calendar alerts look ahead."""
    from open_webui.utils.automations import CALENDAR_ALERT_LOOKAHEAD_MINUTES

    return now_ns + (source.get('refresh_interval') or CALENDAR_ALERT_LOOKAHEAD_MINUTES * 60) * NS


async def refresh_subscribed_calendar(calendar_id: str):
    """Make a subscribed or CalDAV calendar's events match its server. A failure is kept on the calendar."""
    from open_webui.models.calendar import CalendarEvents, Calendars
    from open_webui.models.config import Config
    from open_webui.models.users import Users
    from open_webui.utils.auth import is_verified_user

    cal = await Calendars.get_calendar_by_id(calendar_id)
    source = (cal.data or {}).get('source') if cal else None
    if not source:
        return cal
    caldav = source.get('type') == 'caldav'
    if not await Config.get('calendar.caldav.enable' if caldav else 'calendar.subscriptions.enable'):
        return cal
    owner = await Users.get_user_by_id(cal.user_id)
    if not is_verified_user(owner):
        return cal

    now = time.time_ns()
    synced = {}
    try:
        tz = owner.timezone
        if caldav:
            synced = await _sync_caldav_calendar(cal, source, tz)
        else:
            content, headers = await fetch_ics(source['url'], source.get('etag'), source.get('last_modified'))
            if content is not None:
                parsed = await asyncio.to_thread(parse_ics, content, tz)
                await CalendarEvents.sync_calendar_events(
                    cal.id, cal.user_id, ical_events(cal.id, parsed['events']), delete_missing=True
                )
                interval = parsed['refresh_interval']
                synced = {**headers, 'refresh_interval': int(interval.total_seconds()) if interval else None}
        synced = {**synced, 'synced_at': now, 'error': None}
    except Exception as e:
        log.warning(f'Failed to refresh calendar {calendar_id}: {e}')
        synced = {'error': str(e) or e.__class__.__name__}

    synced['next_sync_at'] = next_sync_ns({**source, **synced}, now)
    return await Calendars.update_calendar_data(cal.id, 'source', synced, merge=True)


async def refresh_due_subscribed_calendars() -> None:
    from open_webui.models.calendar import Calendars
    from open_webui.utils.automations import CALENDAR_ALERT_LOOKAHEAD_MINUTES

    for calendar_id in await Calendars.claim_due_subscriptions(
        time.time_ns(), CALENDAR_ALERT_LOOKAHEAD_MINUTES * 60 * NS, limit=10
    ):
        asyncio.create_task(refresh_subscribed_calendar(calendar_id))


# CalDAV (RFC 4791): a calendar on a server such as iCloud, Fastmail or Nextcloud, read and written both ways.

DAV_NAMESPACES = {
    'd': 'DAV:',
    'c': 'urn:ietf:params:xml:ns:caldav',
    'cs': 'http://calendarserver.org/ns/',
    'a': 'http://apple.com/ns/ical/',
}
CALENDAR_PROPS = (
    'd:resourcetype',
    'd:displayname',
    'a:calendar-color',
    'c:supported-calendar-component-set',
    'cs:getctag',
    'd:sync-token',
)
CALDAV_CONFLICT = 'This event changed on the server. Reload and try again.'
# Where an event lives on its server. Set from the server alone, never from a client.
CALDAV_EVENT_KEYS = ('href', 'etag', 'key')


def _q(name: str) -> str:
    """'d:href' as the {namespace}name tag ElementTree uses."""
    prefix, _, local = name.partition(':')
    return f'{{{DAV_NAMESPACES[prefix]}}}{local}'


def _xml(root: str, inner: str) -> bytes:
    namespaces = ' '.join(f'xmlns:{prefix}="{uri}"' for prefix, uri in DAV_NAMESPACES.items())
    return f'<?xml version="1.0" encoding="utf-8"?><{root} {namespaces}>{inner}</{root}>'.encode()


def _cipher() -> Fernet:
    from open_webui.env import WEBUI_SECRET_KEY

    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b'open-webui/calendar-secrets/v1').derive(
        WEBUI_SECRET_KEY.encode()
    )
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_password(password: str) -> str:
    return _cipher().encrypt(password.encode()).decode()


def _decrypt_password(password: str) -> str:
    try:
        return _cipher().decrypt(password.encode()).decode()
    except InvalidToken:
        raise ValueError('The saved password can no longer be read. Enter it again.') from None


async def _dav(method: str, url: str, auth: tuple[str, str], body: Optional[bytes] = None, **headers):
    """One request to a CalDAV server. Returns (status, headers, body, final url)."""
    from open_webui.env import AIOHTTP_CLIENT_ALLOW_REDIRECTS, AIOHTTP_CLIENT_SESSION_SSL
    from open_webui.retrieval.web.utils import get_ssrf_safe_session, validate_url

    await asyncio.to_thread(validate_url, url)
    headers = {'Accept-Encoding': 'identity', **{k.replace('_', '-'): v for k, v in headers.items()}}
    if body is not None:
        headers.setdefault('Content-Type', 'application/xml; charset=utf-8')
    async with get_ssrf_safe_session(store_cookies=False) as session:
        async with session.request(
            method,
            url,
            data=body,
            headers=headers,
            auth=aiohttp.BasicAuth(*auth),
            ssl=AIOHTTP_CLIENT_SESSION_SSL,
            allow_redirects=AIOHTTP_CLIENT_ALLOW_REDIRECTS,
        ) as response:
            if response.status == 401:
                raise ValueError('The calendar server did not accept the username or password')
            return (
                response.status,
                response.headers,
                await _read_body(response, await ics_max_bytes()),
                str(response.url),
            )


def _multistatus(body: bytes, base: str) -> dict[str, dict]:
    """A 207 Multi-Status body as {absolute href: {tag: element}}, with the properties the server found."""
    found = {}
    for response in ElementTree.fromstring(body).iter(_q('d:response')):
        href = (response.findtext(_q('d:href')) or '').strip()
        if not href:
            continue
        props = {}
        for propstat in response.findall(_q('d:propstat')):
            if ' 200 ' not in f'{propstat.findtext(_q("d:status")) or ""} ':
                continue
            prop = propstat.find(_q('d:prop'))
            if prop is not None:
                props.update({child.tag: child for child in prop})
        found[urljoin(base, href)] = props
    return found


def _text(props: dict, name: str) -> Optional[str]:
    element = props.get(_q(name))
    return (element.text or '').strip() or None if element is not None else None


def _href(props: dict, name: str, base: str) -> Optional[str]:
    element = props.get(_q(name))
    href = element.findtext(_q('d:href')) if element is not None else None
    return urljoin(base, href.strip()) if href else None


async def _propfind(url: str, auth, names, depth: int) -> tuple[dict[str, dict], str]:
    prop = ''.join(f'<{name}/>' for name in names)
    status, _, body, final_url = await _dav(
        'PROPFIND', url, auth, _xml('d:propfind', f'<d:prop>{prop}</d:prop>'), Depth=str(depth)
    )
    return (await asyncio.to_thread(_multistatus, body, final_url) if status == 207 else {}), final_url


def _calendar_info(url: str, props: dict) -> Optional[dict]:
    """A collection that holds events, or None."""
    kind = props.get(_q('d:resourcetype'))
    if kind is None or kind.find(_q('c:calendar')) is None:
        return None
    components = props.get(_q('c:supported-calendar-component-set'))
    if (
        components is not None
        and len(components)
        and not any(c.get('name', '').upper() == 'VEVENT' for c in components)
    ):
        return None
    color = _text(props, 'a:calendar-color')
    return {
        'url': url if url.endswith('/') else url + '/',
        'name': _text(props, 'd:displayname') or unquote(url.rstrip('/').rsplit('/', 1)[-1]),
        'color': color[:7] if color and color.startswith('#') else None,
    }


async def caldav_discover(url: str, username: str, password: str) -> list[dict]:
    """The event calendars of a CalDAV account (RFC 6764), from its server or from one calendar's own URL."""
    auth = (username, password)
    url = url.strip()
    if '://' not in url:
        url = f'https://{url}'
    parts = urlsplit(url)
    names = (*CALENDAR_PROPS, 'd:current-user-principal', 'c:calendar-home-set')

    for candidate in dict.fromkeys([url, f'{parts.scheme}://{parts.netloc}/.well-known/caldav']):
        found, base = await _propfind(candidate, auth, names, 0)
        for href, props in found.items():
            if calendar := _calendar_info(href, props):
                return [calendar]
            home = _href(props, 'c:calendar-home-set', base)
            principal = _href(props, 'd:current-user-principal', base)
            if not home and principal:
                found, base = await _propfind(principal, auth, ('c:calendar-home-set',), 0)
                home = next((_href(p, 'c:calendar-home-set', base) for p in found.values()), None)
            if home:
                found, _ = await _propfind(home, auth, CALENDAR_PROPS, 1)
                return [c for href, props in found.items() if (c := _calendar_info(href, props))]
    raise ValueError('No CalDAV calendars were found at this address')


async def _caldav_state(url: str, auth) -> dict:
    """The collection's sync-token and CTag: either one unchanged means its events are too."""
    found, _ = await _propfind(url, auth, ('cs:getctag', 'd:sync-token'), 0)
    props = next(iter(found.values()), {})
    return {'ctag': _text(props, 'cs:getctag'), 'sync_token': _text(props, 'd:sync-token')}


async def _caldav_etags(url: str, auth) -> dict[str, Optional[str]]:
    query = (
        '<d:prop><d:getetag/></d:prop>'
        '<c:filter><c:comp-filter name="VCALENDAR"><c:comp-filter name="VEVENT"/></c:comp-filter></c:filter>'
    )
    status, _, body, final_url = await _dav('REPORT', url, auth, _xml('c:calendar-query', query), Depth='1')
    if status != 207:
        raise ValueError(f'The calendar server could not list the events ({status})')
    found = await asyncio.to_thread(_multistatus, body, final_url)
    return {href: _text(props, 'd:getetag') for href, props in found.items() if href != url}


async def _caldav_get(url: str, auth, hrefs: list[str]) -> dict[str, tuple[Optional[str], bytes]]:
    paths = ''.join(f'<d:href>{escape(urlsplit(href).path)}</d:href>' for href in hrefs)
    query = f'<d:prop><d:getetag/><c:calendar-data/></d:prop>{paths}'
    status, _, body, final_url = await _dav('REPORT', url, auth, _xml('c:calendar-multiget', query), Depth='1')
    if status != 207:
        raise ValueError(f'The calendar server could not send the events ({status})')
    found = await asyncio.to_thread(_multistatus, body, final_url)
    return {
        href: (_text(props, 'd:getetag'), _text(props, 'c:calendar-data').encode())
        for href, props in found.items()
        if _text(props, 'c:calendar-data')
    }


async def _sync_caldav_calendar(cal, source: dict, tz: Optional[str]) -> dict:
    """Fetch the events whose ETag changed and delete the ones the server no longer has."""
    from open_webui.models.calendar import CalendarEvents

    auth = (source['username'], _decrypt_password(source['password']))
    state = await _caldav_state(source['url'], auth)
    if any(state[key] and state[key] == source.get(key) for key in state):
        return {}

    remote = await _caldav_etags(source['url'], auth)
    known, ids = {}, {}
    for row in await CalendarEvents.get_events_by_calendar(cal.id):
        data = row.data or {}
        if data.get('href'):
            known[data['href']] = data.get('etag')
            ids[(data['href'], data.get('key'))] = row.id
    changed = [href for href, etag in remote.items() if etag is None or known.get(href) != etag]
    fetched = await _caldav_get(source['url'], auth, changed) if changed else {}

    events = []
    for href, (etag, body) in fetched.items():
        try:
            parsed = await asyncio.to_thread(parse_ics, body, tz)
        except ValueError:
            log.warning(f'Skipping an event that is not iCalendar: {href}')
            continue
        for key, event in parsed['events'].items():
            events.append(
                {
                    **event,
                    # An event made here keeps its id; one from the server gets a stable one.
                    'id': ids.get((href, key)) or str(uuid.uuid5(uuid.NAMESPACE_URL, f'{cal.id}/{key}')),
                    'data': {**(event['data'] or {}), 'href': href, 'etag': etag, 'key': key},
                }
            )
    kept = {event['id'] for event in events}
    gone = [id for (href, _), id in ids.items() if href not in remote or (href in fetched and id not in kept)]
    await CalendarEvents.sync_calendar_events(cal.id, cal.user_id, events, delete_ids=gone)
    return state


def _event_url(url: str, href: str) -> str:
    """An event's address on the server of its calendar."""
    event = urlsplit(href)
    path = unquote(event.path)
    calendar_path = unquote(urlsplit(url).path).rstrip('/') + '/'
    if not path.rstrip('/').startswith(calendar_path) or {'.', '..'} & set(path.split('/')):
        raise ValueError('The calendar server lists this event outside of its calendar')
    return urlsplit(url)._replace(path=event.path, query=event.query).geturl()


async def _caldav_calendar(calendar_id: str):
    """(calendar, source, auth, owner timezone) when the calendar is on a CalDAV server, else None."""
    from open_webui.models.calendar import Calendars
    from open_webui.models.config import Config
    from open_webui.models.users import Users
    from open_webui.utils.auth import is_verified_user

    cal = await Calendars.get_calendar_by_id(calendar_id)
    source = (cal.data or {}).get('source') if cal else None
    if not source or source.get('type') != 'caldav':
        return None
    if not await Config.get('calendar.caldav.enable'):
        raise ValueError('CalDAV calendars are turned off')
    owner = await Users.get_user_by_id(cal.user_id)
    if not is_verified_user(owner):
        raise ValueError('Calendar owner is not active')
    auth = (source['username'], _decrypt_password(source['password']))
    return cal, source, auth, owner.timezone


async def _caldav_put(cal, url: str, auth, content: bytes, etag: Optional[str] = None) -> Optional[str]:
    """Save one event's iCalendar. Without an ETag it must be new; with one, unchanged since it was read."""
    condition = {'If_Match': etag} if etag else {'If_None_Match': '*'}
    status, headers, _, _ = await _dav(
        'PUT', url, auth, content, Content_Type='text/calendar; charset=utf-8', **condition
    )
    if status == 412:
        asyncio.create_task(refresh_subscribed_calendar(cal.id))
        raise ValueError(CALDAV_CONFLICT)
    if status not in (200, 201, 204):
        raise ValueError(f'The calendar server did not save the event ({status})')
    return headers.get('ETag')


async def _caldav_read(cal, href: str, key: str, auth):
    """The event's resource and its VEVENT for *key* (UID, or UID/RECURRENCE-ID)."""
    status, headers, body, _ = await _dav('GET', href, auth)
    if status != 200:
        asyncio.create_task(refresh_subscribed_calendar(cal.id))
        raise ValueError(CALDAV_CONFLICT)

    def load() -> tuple[icalendar.Calendar, icalendar.Event]:
        resource = _parse_ical(body)
        uid, _, recurrence = key.partition('/')
        for item in resource.walk('VEVENT'):
            if str(item.get('UID') or '') != uid:
                continue
            if not recurrence:
                if item.get('RECURRENCE-ID') is None:
                    return resource, item
                continue
            recurrence_id = item.decoded('RECURRENCE-ID', None)
            if isinstance(recurrence_id, dt.date) and MIN_EVENT_YEAR <= recurrence_id.year <= MAX_EVENT_YEAR:
                try:
                    if _wall_time(recurrence_id, dt.timezone.utc) == recurrence:
                        return resource, item
                except OverflowError:
                    continue
        raise ValueError(CALDAV_CONFLICT)

    resource, item = await asyncio.to_thread(load)
    return resource, item, headers.get('ETag')


def _set_alarm(item, minutes) -> None:
    for alarm in list(item.subcomponents):
        if alarm.name == 'VALARM':
            item.subcomponents.remove(alarm)
    if isinstance(minutes, (int, float)) and minutes >= 0:
        alarm = icalendar.Alarm()
        alarm.add('action', 'DISPLAY')
        alarm.add('description', str(item.get('SUMMARY') or 'Reminder'))
        alarm.add('trigger', dt.timedelta(minutes=-minutes))
        item.add_component(alarm)


def _rule_only(rrule: Optional[str]):
    line = next((line for line in (rrule or '').split() if not line.upper().startswith('EXDATE')), None)
    return icalendar.vRecur.from_ical(line.split(':', 1)[1] if ':' in line else line) if line else None


async def caldav_save_event(previous, changes: dict) -> Optional[dict]:
    """Write an event to its CalDAV server before it is saved here.

    *changes* are the new fields, all of them for a new event (*previous* None).
    Only the properties that changed are replaced in the server's copy, so
    attendees, attachments and other properties made elsewhere are kept.
    Returns the event's new data, or None when no CalDAV calendar is involved.
    """
    old = previous.model_dump() if previous else {}
    changes = {**changes, 'data': {k: v for k, v in (changes.get('data') or {}).items() if k not in CALDAV_EVENT_KEYS}}
    fields = {
        **old,
        **changes,
        'meta': {**(old.get('meta') or {}), **(changes.get('meta') or {})},
        'data': {**(old.get('data') or {}), **(changes.get('data') or {})},
    }
    target = await _caldav_calendar(fields['calendar_id'])
    origin = await _caldav_calendar(previous.calendar_id) if (old.get('data') or {}).get('href') else None
    if not target and not origin:
        return None
    if origin:
        url = _event_url(origin[1]['url'], old['data']['href'])
    if changes.get('rrule'):
        from open_webui.models.calendar import validate_calendar_rrule

        # Checked before the server has the event, not after.
        await validate_calendar_rrule(changes['rrule'])
    data = fields['data']

    if target and origin and previous.calendar_id == fields['calendar_id']:
        cal, _, auth, tz = target
        resource, item, _ = await _caldav_read(cal, url, data['key'], auth)
        fresh = _ical_event(fields, _resolve_tz(tz), str(item['UID']))

        def changed(*names):
            return any(fields.get(name) != old.get(name) for name in names)

        def replace(*names):
            for name in names:
                item.pop(name, None)
                if fresh.get(name) is not None:
                    item[name] = fresh[name]

        if changed('title'):
            replace('SUMMARY')
        if changed('description'):
            replace('DESCRIPTION')
        if changed('location'):
            replace('LOCATION')
        if changed('start_at', 'end_at', 'all_day'):
            replace('DTSTART', 'DTEND', 'DURATION')
        if 'RECURRENCE-ID' not in item and _rule_only(fields.get('rrule')) != _rule_only(old.get('rrule')):
            replace('RRULE')
            if not fields.get('rrule'):
                item.pop('EXDATE', None)
        if fields.get('is_cancelled') and not old.get('is_cancelled'):
            item['STATUS'] = 'CANCELLED'
        if fields['meta'].get('alert_minutes') != (old.get('meta') or {}).get('alert_minutes'):
            _set_alarm(item, fields['meta'].get('alert_minutes'))
        sequence = int(item.pop('SEQUENCE', 0)) + 1
        item.add('sequence', sequence)
        for name in ('DTSTAMP', 'LAST-MODIFIED'):
            item.pop(name, None)
            item.add(name, dt.datetime.now(dt.timezone.utc))
        await asyncio.to_thread(resource.add_missing_timezones)
        content = await asyncio.to_thread(resource.to_ical)
        return {**data, 'etag': await _caldav_put(cal, url, auth, content, data.get('etag'))}

    if target:
        cal, source, auth, tz = target
        uid = str(uuid.uuid4())
        resource = icalendar.Calendar()
        resource.add('prodid', ICAL_PRODID)
        resource.add('version', '2.0')
        item = _ical_event(fields, _resolve_tz(tz), uid)
        _set_alarm(item, fields['meta'].get('alert_minutes'))
        resource.add_component(item)
        href = urljoin(source['url'].rstrip('/') + '/', f'{uid}.ics')
        await asyncio.to_thread(resource.add_missing_timezones)
        content = await asyncio.to_thread(resource.to_ical)
        data = {**data, 'href': href, 'etag': await _caldav_put(cal, href, auth, content), 'key': uid}
    if origin:
        await caldav_delete_event(previous)
        if not target:
            data = {**data, 'href': None, 'etag': None, 'key': None}
    return data


async def caldav_delete_event(event) -> None:
    """Delete an event from its CalDAV server before it is deleted here. A changed occurrence is skipped by its series."""
    data = event.data or {}
    context = await _caldav_calendar(event.calendar_id) if data.get('href') else None
    if not context:
        return
    cal, source, auth, _ = context
    url = _event_url(source['url'], data['href'])
    if '/' in (data.get('key') or ''):
        resource, item, _ = await _caldav_read(cal, url, data['key'], auth)
        recurrence_id = item['RECURRENCE-ID']
        resource.subcomponents.remove(item)
        for series in resource.walk('VEVENT'):
            if str(series.get('UID')) == str(item.get('UID')) and series.get('RECURRENCE-ID') is None:
                series.add('exdate', recurrence_id.dt)
        await _caldav_put(cal, url, auth, await asyncio.to_thread(resource.to_ical), data.get('etag'))
        return

    status, _, _, _ = await _dav('DELETE', url, auth, **({'If_Match': data['etag']} if data.get('etag') else {}))
    if status == 412:
        asyncio.create_task(refresh_subscribed_calendar(cal.id))
        raise ValueError(CALDAV_CONFLICT)
    if status not in (200, 204, 404):
        raise ValueError(f'The calendar server did not delete the event ({status})')
    # The series' changed occurrences went with it; a refresh removes them here too.
    asyncio.create_task(refresh_subscribed_calendar(cal.id))
