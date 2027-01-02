"""Recurrence calculations isolated from application/DB imports for worker processes."""

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from functools import partial
from typing import Optional
from zoneinfo import ZoneInfo

import anyio
from anyio import fail_after, to_process, to_thread
from dateutil.rrule import HOURLY, MINUTELY, SECONDLY, rruleset, rrulestr
from open_webui.constants import ERROR_MESSAGES

log = logging.getLogger(__name__)
RRULE_TIMEOUT_SECONDS = 2


class RecurrenceEvaluationTimeout(ValueError):
    """The evaluation budget expired; the schedule may still have occurrences."""


def _resolve_tz(tz: str = None) -> Optional[ZoneInfo]:
    """Safely resolve a timezone string to ZoneInfo.

    Returns None (→ server-local fallback) when *tz* is empty, None,
    or an unrecognised IANA key.  Logs a warning on bad keys so
    misconfiguration is visible in the server logs.
    """
    if not tz:
        return None
    try:
        return ZoneInfo(tz)
    except (KeyError, Exception):
        log.warning('Unknown timezone %r — falling back to server time', tz)
        return None


def _parse_rule(s: str, now: Optional[datetime] = None):
    """Parse RRULE with clock-aligned DTSTART for sub-daily frequencies.

    SECONDLY/MINUTELY/HOURLY rules use a fixed epoch DTSTART (2000-01-01 00:00)
    so intervals snap to clock boundaries (e.g. every 5min = :00, :05, :10).
    """
    upper = s.upper()
    if 'EXRULE' in upper:
        raise ValueError('EXRULE is not supported in recurrence rules')
    if upper.count('FREQ=') > 1:
        raise ValueError('only one RRULE is supported per recurrence rule')

    parsed = rrulestr(s, ignoretz=True)
    rules = parsed._rrule if isinstance(parsed, rruleset) else [parsed]
    if not rules:
        raise ValueError('RRULE is required in recurrence rule')
    rule = rules[0]
    if rule._interval < 1:
        raise ValueError('RRULE INTERVAL must be a positive integer')
    start = rule._dtstart.replace(tzinfo=None)
    anchor = now or datetime.now()
    parts = s.split()
    stripped = '\n'.join(part for part in parts if not part.upper().startswith('DTSTART')) or s
    has_dtstart = any(part.upper().startswith('DTSTART') for part in parts)
    step_unit = {SECONDLY: 'seconds', MINUTELY: 'minutes', HOURLY: 'hours'}.get(rule._freq)
    try:
        step = timedelta(**{step_unit: rule._interval}) if step_unit else None
    except OverflowError:
        step = None

    if step is None:
        # dateutil's default anchor carries seconds and the server timezone
        if not has_dtstart:
            return rrulestr(stripped, dtstart=anchor.replace(second=0, microsecond=0), ignoretz=True)
        if not rule._dtstart.tzinfo:
            return parsed
        return rrulestr(stripped, dtstart=start, ignoretz=True)

    dtstart = None
    if has_dtstart:
        emitted = ((anchor - start) // step) if anchor > start else 0
        emitted *= len(rule._byminute or (0,)) * len(rule._bysecond or (0,))
        if emitted <= 100_000:
            if rule._dtstart.tzinfo:
                dtstart = start
            else:
                return parsed
    if not has_dtstart or dtstart is None:
        epoch = datetime(2000, 1, 1)
        dtstart = epoch + ((anchor - epoch) // step) * step

    return rrulestr(stripped, dtstart=dtstart, ignoretz=True)


def _next_occurrences(s: str, now: datetime, n: int) -> list[datetime]:
    rule = _parse_rule(s, now)
    occurrences = []
    for _ in range(n):
        now = rule.after(now)
        if now is None:
            break
        occurrences.append(now)
    return occurrences


async def evaluate_recurrence(func: Callable, *args):
    """Run *func* in a worker process, raising RecurrenceEvaluationTimeout past the time limit."""
    # A result-count or date limit cannot bound work before the first match.
    try:
        # Warm a worker and import func's module before starting the evaluation timeout.
        await to_process.run_sync(callable, func, cancellable=True)
        with fail_after(RRULE_TIMEOUT_SECONDS):
            return await to_process.run_sync(func, *args, cancellable=True)
    except TimeoutError as e:
        raise RecurrenceEvaluationTimeout('Schedule took too long to evaluate; simplify its recurrence rule.') from e
    except NotImplementedError:
        # Windows' SelectorEventLoop (required by psycopg) cannot spawn subprocesses.
        run_on_proactor_loop = partial(
            anyio.run, evaluate_recurrence, func, *args, backend_options={'loop_factory': asyncio.ProactorEventLoop}
        )
        return await to_thread.run_sync(run_on_proactor_loop)


def localize_rrule(s: str, tz: str = None) -> str:
    """Rewrite a zoned DTSTART (UTC "Z" or TZID) in the user's local time, which is how schedules are read."""
    if s.upper().count('FREQ=') > 1:
        return s  # validate_rrule reports it
    try:
        parsed = rrulestr(s)
    except Exception:
        return s  # validate_rrule reports it
    rules = parsed._rrule if isinstance(parsed, rruleset) else [parsed]
    if not rules:
        return s  # validate_rrule reports it
    start = rules[0]._dtstart
    if not start.tzinfo:
        return s
    local = start.astimezone(_resolve_tz(tz)).replace(tzinfo=None)
    rest = [part for part in s.split() if not part.upper().startswith('DTSTART')]
    return '\n'.join([f'DTSTART:{local:%Y%m%dT%H%M%S}', *rest])


async def validate_rrule(s: str, tz: str = None) -> None:
    """Raise ValueError if the RRULE is malformed or exhausted.

    When *tz* is provided the "now" reference uses the user's local
    clock so that near-future schedules are not incorrectly rejected
    on servers whose system clock is ahead (e.g. UTC vs US timezones).
    """
    upper = s.upper()
    if 'COUNT=' in upper and 'DTSTART' not in upper:
        raise ValueError(ERROR_MESSAGES.AUTOMATION_COUNT_REQUIRES_DTSTART)
    zi = _resolve_tz(tz)
    now = datetime.now(zi).replace(tzinfo=None) if zi else datetime.now()
    try:
        occurrences = await evaluate_recurrence(_next_occurrences, s, now, 1)
    except RecurrenceEvaluationTimeout:
        raise
    except Exception as e:
        raise ValueError(ERROR_MESSAGES.AUTOMATION_INVALID_RRULE(e))
    if not occurrences:
        raise ValueError(ERROR_MESSAGES.AUTOMATION_NO_FUTURE_RUNS)


async def next_run_ns(s: str, tz: str = None) -> Optional[int]:
    """Next occurrence as epoch nanoseconds, respecting user timezone."""
    zi = _resolve_tz(tz)
    now = datetime.now(zi) if zi else datetime.now()
    now_naive = now.replace(tzinfo=None)
    occurrences = await evaluate_recurrence(_next_occurrences, s, now_naive, 1)
    if not occurrences:
        return None
    dt = occurrences[0]
    if zi:
        dt = dt.replace(tzinfo=zi)
    ns = int(dt.timestamp() * 1_000_000_000)
    return ns if ns < 2**63 else None  # past 2262 it no longer fits the column


def schedule_start_ns(s: str, tz: str = None) -> int:
    """DTSTART the scheduler anchors the rule to, as epoch nanoseconds."""
    zi = _resolve_tz(tz)
    now = datetime.now(zi).replace(tzinfo=None) if zi else datetime.now()
    parsed = _parse_rule(s, now)
    rule = parsed._rrule[0] if isinstance(parsed, rruleset) else parsed
    dt = rule._dtstart
    if zi:
        dt = dt.replace(tzinfo=zi)
    return int(dt.timestamp() * 1_000_000_000)


async def next_n_runs_ns(s: str, n: int = 5, tz: str = None) -> list[int]:
    """Compute next N occurrences for UI preview.

    Uses the user's timezone for the starting "now" so that the
    preview matches the user's local clock (same as next_run_ns).
    """
    zi = _resolve_tz(tz)
    result = []
    now = datetime.now(zi).replace(tzinfo=None) if zi else datetime.now()
    for dt in await evaluate_recurrence(_next_occurrences, s, now, n):
        if zi:
            dt_tz = dt.replace(tzinfo=zi)
            result.append(int(dt_tz.timestamp() * 1_000_000_000))
        else:
            result.append(int(dt.timestamp() * 1_000_000_000))
    return result


def rrule_intervals(rrules: list[str], skip_invalid: bool = False) -> list[Optional[int]]:
    """Approximate intervals in seconds for a batch of RRULEs."""
    now = datetime.now()
    intervals = []
    for rrule in rrules:
        stripped = '\n'.join(part for part in rrule.split() if not part.upper().startswith('DTSTART')) or rrule
        try:
            occurrences = _next_occurrences(stripped, now, 2)
        except Exception:
            if not skip_invalid:
                raise
            intervals.append(-1)
            continue
        intervals.append(int((occurrences[1] - occurrences[0]).total_seconds()) if len(occurrences) >= 2 else None)
    return intervals


async def rrule_interval_seconds(s: str) -> Optional[int]:
    """Approximate interval between recurrences in seconds.

    Returns None for one-shot (COUNT=1) schedules or rules
    with fewer than two future occurrences.
    """
    return (await evaluate_recurrence(rrule_intervals, [s]))[0]
