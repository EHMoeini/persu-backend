"""Jalali/Gregorian conversion tests."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from apps.reservations.jalali import (
    format_jalali_date,
    gregorian_to_jalali,
    is_leap_year,
    jalali_to_gregorian,
    parse_jalali_date,
)

KNOWN_DATES = [
    ((1399, 1, 1), date(2020, 3, 20)),
    ((1400, 1, 1), date(2021, 3, 21)),
    ((1402, 1, 1), date(2023, 3, 21)),
    ((1403, 1, 1), date(2024, 3, 20)),
    ((1404, 1, 1), date(2025, 3, 21)),
    ((1404, 9, 22), date(2025, 12, 13)),
    ((1405, 9, 22), date(2026, 12, 13)),
]


@pytest.mark.parametrize(("jalali", "gregorian"), KNOWN_DATES)
def test_jalali_to_gregorian_known_dates(jalali, gregorian):
    assert jalali_to_gregorian(*jalali) == gregorian


@pytest.mark.parametrize(("jalali", "gregorian"), KNOWN_DATES)
def test_gregorian_to_jalali_known_dates(jalali, gregorian):
    assert gregorian_to_jalali(gregorian) == jalali


def test_round_trip_over_five_years():
    current = date(2024, 1, 1)
    end = date(2029, 1, 1)
    while current < end:
        year, month, day = gregorian_to_jalali(current)
        assert jalali_to_gregorian(year, month, day) == current
        current += timedelta(days=1)


def test_leap_year_detection():
    assert is_leap_year(1403) is True
    assert is_leap_year(1404) is False
    assert jalali_to_gregorian(1403, 12, 30) == date(2025, 3, 20)

    with pytest.raises(ValueError):
        jalali_to_gregorian(1404, 12, 30)


def test_maximum_supported_year_is_accepted():
    converted = jalali_to_gregorian(3177, 1, 1)
    assert gregorian_to_jalali(converted) == (3177, 1, 1)


@pytest.mark.parametrize(
    "value",
    ["1404-13-01", "1404-07-31", "1404-12-30", "0000-01-01", "not-a-date"],
)
def test_invalid_jalali_dates_are_rejected(value):
    with pytest.raises(ValueError):
        parse_jalali_date(value)


def test_parse_accepts_slash_and_persian_digits():
    assert parse_jalali_date("1404/09/22") == date(2025, 12, 13)
    assert parse_jalali_date("۱۴۰۴-۰۹-۲۲") == date(2025, 12, 13)


def test_format_jalali_date():
    assert format_jalali_date(date(2025, 12, 13)) == "1404-09-22"
