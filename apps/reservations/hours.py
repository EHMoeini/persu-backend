"""Operating-hours parsing and hourly slot generation.

Facility opening hours are free text in the existing data (for example
``"07:30 - 00:00"``). The parser is intentionally best-effort: a blank,
unparseable, or malformed value falls back to 24/7 availability. Times are
interpreted in ``settings.RESERVATION_TIMEZONE`` and converted to UTC only when
persisted.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from datetime import timezone as dt_timezone
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone

from .jalali import _normalize_digits

DEFAULT_OPEN_MINUTES = 0
DEFAULT_CLOSE_MINUTES = 24 * 60
SLOT_MINUTES = 60
MINUTES_PER_DAY = 24 * 60

_HOURS_RE = re.compile(
    r"(\d{1,2}):(\d{2})\s*[-–—]\s*(\d{1,2}):(\d{2})"
)


@dataclass(frozen=True)
class OperatingWindow:
    """A window expressed in minutes from local midnight on a given date."""

    open_minutes: int
    close_minutes: int

    @property
    def duration_minutes(self) -> int:
        return self.close_minutes - self.open_minutes


@dataclass(frozen=True)
class LocalSlot:
    """A candidate block of consecutive hourly sessions in local time."""

    start: datetime
    end: datetime

    @property
    def start_at(self) -> datetime:
        return self.start.astimezone(dt_timezone.utc)

    @property
    def end_at(self) -> datetime:
        return self.end.astimezone(dt_timezone.utc)


def reservation_timezone() -> ZoneInfo:
    return ZoneInfo(settings.RESERVATION_TIMEZONE)


def parse_opening_hours(value: str) -> OperatingWindow:
    """Parse the first ``HH:MM - HH:MM`` range, defaulting to 24/7.

    A closing time at or before the opening time is treated as an overnight
    window (for example ``20:00 - 02:00``). ``00:00`` as a closing time means
    midnight at the end of the day.
    """

    match = _HOURS_RE.search(_normalize_digits(value or ""))
    if not match:
        return OperatingWindow(DEFAULT_OPEN_MINUTES, DEFAULT_CLOSE_MINUTES)

    open_hour, open_minute, close_hour, close_minute = (
        int(part) for part in match.groups()
    )
    if open_hour > 23 or close_hour > 23:
        return OperatingWindow(DEFAULT_OPEN_MINUTES, DEFAULT_CLOSE_MINUTES)
    if open_minute > 59 or close_minute > 59:
        return OperatingWindow(DEFAULT_OPEN_MINUTES, DEFAULT_CLOSE_MINUTES)

    open_minutes = open_hour * 60 + open_minute
    close_minutes = close_hour * 60 + close_minute

    if close_minutes == 0:
        close_minutes = MINUTES_PER_DAY
    elif close_minutes <= open_minutes:
        close_minutes += MINUTES_PER_DAY

    if close_minutes <= open_minutes:
        return OperatingWindow(DEFAULT_OPEN_MINUTES, DEFAULT_CLOSE_MINUTES)

    return OperatingWindow(open_minutes, close_minutes)


def _window_for_date(facility, local_date: date) -> OperatingWindow:
    window = parse_opening_hours(getattr(facility, "opening_hours", ""))
    # The parsed close may extend into the next day; keep the offset relative
    # to the requested date's midnight.
    return window


def slot_starts_for_date(
    facility,
    local_date: date,
    sessions: int,
    *,
    now: datetime | None = None,
) -> list[LocalSlot]:
    """Return bookable N-session blocks whose first hour is on ``local_date``.

    Both the requested date's window and the previous date's window are
    considered, so overnight hours appear on the correct calendar date.
    Candidate starts are aligned to the facility's opening minute.
    """

    tz = reservation_timezone()
    now = (now or timezone.now()).astimezone(tz)
    duration = timedelta(hours=sessions)
    candidates: dict[datetime, LocalSlot] = {}

    for offset in (-1, 0):
        window_date = local_date + timedelta(days=offset)
        window = _window_for_date(facility, window_date)
        midnight = datetime.combine(window_date, time.min, tzinfo=tz)
        window_start = midnight + timedelta(minutes=window.open_minutes)
        window_end = midnight + timedelta(minutes=window.close_minutes)
        last_start = window_end - duration

        start = window_start
        while start <= last_start:
            if start.date() == local_date and start > now:
                candidates[start] = LocalSlot(start=start, end=start + duration)
            start += timedelta(minutes=SLOT_MINUTES)

    return [candidates[key] for key in sorted(candidates)]


def is_valid_slot(
    facility,
    local_start: datetime,
    sessions: int,
    *,
    now: datetime | None = None,
) -> bool:
    """Return whether ``local_start`` is an aligned, future N-hour block."""

    if local_start.tzinfo is None:
        return False
    if local_start.second or local_start.microsecond:
        return False

    slots = slot_starts_for_date(
        facility,
        local_start.date(),
        sessions,
        now=now,
    )
    return any(slot.start == local_start for slot in slots)
