"""Conversion between the Jalali (Persian) and Gregorian calendars.

The API accepts Jalali dates at the boundary but stores Gregorian, timezone-aware
timestamps. The implementation follows the break-based algorithm used by
``jalaali-js`` and the official Iranian calendar, with no third-party
dependency. It supports Jalali years 1 through 3177.
"""

from __future__ import annotations

import re
from datetime import date

MIN_YEAR = 1
MAX_YEAR = 3177

# Years at which the 33-year leap cycle is interrupted. The first and last
# entries bound the supported range.
_BREAKS = (
    -61,
    9,
    38,
    199,
    426,
    686,
    756,
    818,
    1111,
    1181,
    1210,
    1635,
    2060,
    2097,
    2192,
    2262,
    2324,
    2394,
    2456,
    3178,
)

_DATE_RE = re.compile(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$")
_PERSIAN_DIGITS = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
    "01234567890123456789",
)


def _normalize_digits(value: str) -> str:
    return (value or "").translate(_PERSIAN_DIGITS).strip()


def _div(a: int, b: int) -> int:
    """Integer division truncated toward zero (matching JavaScript)."""

    return a // b if a >= 0 else -((-a) // b)


def _jal_cal(year: int) -> tuple[int, int, int]:
    """Return ``(leap_offset, gregorian_year, march_day)`` for a Jalali year.

    ``leap_offset`` is 0 for leap years, matching ``jalaali-js``.
    """

    if not MIN_YEAR <= year <= MAX_YEAR:
        raise ValueError("Jalali year is out of range.")

    gregorian_year = year + 621
    leap_jalali = -14
    previous_break = _BREAKS[0]
    jump = 0

    for current_break in _BREAKS[1:]:
        jump = current_break - previous_break
        if year < current_break:
            break
        leap_jalali += (jump // 33) * 8 + (jump % 33) // 4
        previous_break = current_break

    years_from_break = year - previous_break
    leap_jalali += (years_from_break // 33) * 8
    leap_jalali += (years_from_break % 33 + 3) // 4
    if jump % 33 == 4 and jump - years_from_break == 4:
        leap_jalali += 1

    leap_gregorian = (
        gregorian_year // 4
        - ((gregorian_year // 100 + 1) * 3) // 4
        - 150
    )
    march = 20 + leap_jalali - leap_gregorian

    if jump - years_from_break < 6:
        years_from_break = (
            years_from_break - jump + (jump + 4) // 33 * 33
        )
    leap = (years_from_break + 1) % 33 - 1
    if leap == -1:
        leap = 4
    else:
        leap %= 4

    return leap, gregorian_year, march


def is_leap_year(year: int) -> bool:
    """Return whether a Jalali year has 366 days."""

    return _jal_cal(year)[0] == 0


def days_in_month(year: int, month: int) -> int:
    if month <= 6:
        return 31
    if month <= 11:
        return 30
    return 30 if is_leap_year(year) else 29


def _gregorian_to_jdn(year: int, month: int, day: int) -> int:
    value = (
        _div((year + _div(month - 8, 6) + 100100) * 1461, 4)
        + (153 * ((month + 9) % 12) + 2) // 5
        + day
        - 34840408
    )
    return (
        value
        - _div(_div(year + 100100 + _div(month - 8, 6), 100) * 3, 4)
        + 752
    )


def _jdn_to_gregorian(jdn: int) -> tuple[int, int, int]:
    value = 4 * jdn + 139361631
    value += (
        ((4 * jdn + 183187720) // 146097) * 3 // 4
    ) * 4 - 3908
    intermediate = ((value % 1461) // 4) * 5 + 308
    day = (intermediate % 153) // 5 + 1
    month = ((intermediate // 153) % 12) + 1
    year = value // 1461 - 100100 + _div(8 - month, 6)
    return year, month, day


def _jalali_to_jdn(year: int, month: int, day: int) -> int:
    _, gregorian_year, march = _jal_cal(year)
    return (
        _gregorian_to_jdn(gregorian_year, 3, march)
        + (month - 1) * 31
        - (month // 7) * (month - 7)
        + day
        - 1
    )


def _jdn_to_jalali(jdn: int) -> tuple[int, int, int]:
    gregorian_year, _, _ = _jdn_to_gregorian(jdn)
    year = gregorian_year - 621
    leap, _, march = _jal_cal(year)
    first_day_jdn = _gregorian_to_jdn(gregorian_year, 3, march)

    offset = jdn - first_day_jdn
    if offset >= 0:
        if offset <= 185:
            month = 1 + offset // 31
            day = offset % 31 + 1
            return year, month, day
        offset -= 186
    else:
        year -= 1
        offset += 179
        if leap == 1:
            offset += 1

    month = 7 + offset // 30
    day = offset % 30 + 1
    return year, month, day


def _validate(year: int, month: int, day: int) -> None:
    if not MIN_YEAR <= year <= MAX_YEAR:
        raise ValueError("Jalali year is out of range.")
    if not 1 <= month <= 12:
        raise ValueError("Jalali month must be between 1 and 12.")
    if not 1 <= day <= days_in_month(year, month):
        raise ValueError("Jalali day is invalid for this month.")


def jalali_to_gregorian(year: int, month: int, day: int) -> date:
    """Convert a validated Jalali date to a Gregorian ``date``."""

    _validate(year, month, day)
    gregorian_year, gregorian_month, gregorian_day = _jdn_to_gregorian(
        _jalali_to_jdn(year, month, day)
    )
    return date(gregorian_year, gregorian_month, gregorian_day)


def gregorian_to_jalali(value: date) -> tuple[int, int, int]:
    """Convert a Gregorian ``date`` to a ``(year, month, day)`` Jalali tuple."""

    return _jdn_to_jalali(
        _gregorian_to_jdn(value.year, value.month, value.day)
    )


def parse_jalali_date(value: str) -> date:
    """Parse a ``YYYY-MM-DD`` (or slash-separated) Jalali date."""

    normalized = _normalize_digits(value)
    match = _DATE_RE.fullmatch(normalized)
    if not match:
        raise ValueError("Jalali date must use YYYY-MM-DD format.")
    year, month, day = (int(part) for part in match.groups())
    return jalali_to_gregorian(year, month, day)


def format_jalali_date(value: date) -> str:
    """Format a Gregorian date as ``YYYY-MM-DD`` in the Jalali calendar."""

    year, month, day = gregorian_to_jalali(value)
    return f"{year:04d}-{month:02d}-{day:02d}"
