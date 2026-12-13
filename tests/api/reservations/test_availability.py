"""Operating-hours and availability engine tests."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from apps.reservations.availability import build_availability
from apps.reservations.hours import (
    OperatingWindow,
    parse_opening_hours,
    slot_starts_for_date,
)
from apps.reservations.models import ReservationSlot
from tests.factories import FacilityFactory, UserFactory

pytestmark = pytest.mark.django_db

TEHRAN = ZoneInfo("Asia/Tehran")
NOW = datetime(2025, 12, 13, 6, 0, tzinfo=dt_timezone.utc)  # 09:30 Tehran


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("08:00 - 23:00", OperatingWindow(8 * 60, 23 * 60)),
        ("07:30 - 00:00", OperatingWindow(7 * 60 + 30, 24 * 60)),
        ("20:00 - 02:00", OperatingWindow(20 * 60, 26 * 60)),
        ("", OperatingWindow(0, 24 * 60)),
        ("24 hours", OperatingWindow(0, 24 * 60)),
        ("25:00 - 26:00", OperatingWindow(0, 24 * 60)),
        ("۹:۰۰ - ۲۲:۰۰", OperatingWindow(9 * 60, 22 * 60)),
    ],
)
def test_parse_opening_hours(value, expected):
    assert parse_opening_hours(value) == expected


def test_slots_align_to_opening_minute():
    facility = FacilityFactory(opening_hours="07:30 - 10:30")

    slots = slot_starts_for_date(
        facility,
        date(2025, 12, 14),
        sessions=1,
        now=NOW,
    )

    assert [slot.start.strftime("%H:%M") for slot in slots] == [
        "07:30",
        "08:30",
        "09:30",
    ]
    assert slots[0].start_at == datetime(
        2025, 12, 14, 4, 0, tzinfo=dt_timezone.utc
    )


def test_overnight_slots_appear_on_the_next_calendar_date():
    facility = FacilityFactory(opening_hours="20:00 - 02:00")

    slots = slot_starts_for_date(
        facility,
        date(2025, 12, 14),
        sessions=1,
        now=NOW,
    )

    assert [slot.start.strftime("%H:%M") for slot in slots] == [
        "00:00",
        "01:00",
        "20:00",
        "21:00",
        "22:00",
        "23:00",
    ]


def test_session_block_must_fit_before_closing():
    facility = FacilityFactory(opening_hours="08:00 - 11:00")

    slots = slot_starts_for_date(
        facility,
        date(2025, 12, 14),
        sessions=2,
        now=NOW,
    )

    assert [slot.start.strftime("%H:%M") for slot in slots] == [
        "08:00",
        "09:00",
    ]


def test_past_slots_are_excluded():
    facility = FacilityFactory(opening_hours="08:00 - 23:00")

    slots = slot_starts_for_date(
        facility,
        date(2025, 12, 13),
        sessions=1,
        now=NOW,
    )

    assert slots
    assert all(slot.start > NOW.astimezone(TEHRAN) for slot in slots)


def test_availability_is_blocked_by_active_slot():
    facility = FacilityFactory(opening_hours="08:00 - 12:00")
    start = datetime(2025, 12, 14, 9, 0, tzinfo=TEHRAN)
    reservation = build_reservation(facility, start)

    ReservationSlot.objects.create(
        reservation=reservation,
        facility=facility,
        start_at=start.astimezone(dt_timezone.utc),
    )

    result = build_availability(
        facility,
        date(2025, 12, 14),
        sessions=1,
        now=NOW,
    )
    availability = {
        item.slot.start.strftime("%H:%M"): item.available
        for item in result.slots
    }

    assert availability["08:00"] is True
    assert availability["09:00"] is False
    assert availability["10:00"] is True
    assert availability["11:00"] is True
    assert result.price_per_session == Decimal("100000.00")
    assert result.total_price == Decimal("100000.00")


def test_availability_detects_partial_overlap_from_non_aligned_slot():
    facility = FacilityFactory(opening_hours="08:00 - 12:00")
    start = datetime(2025, 12, 14, 9, 30, tzinfo=TEHRAN)
    reservation = build_reservation(facility, start)

    ReservationSlot.objects.create(
        reservation=reservation,
        facility=facility,
        start_at=start.astimezone(dt_timezone.utc),
    )

    result = build_availability(
        facility,
        date(2025, 12, 14),
        sessions=1,
        now=NOW,
    )
    availability = {
        item.slot.start.strftime("%H:%M"): item.available
        for item in result.slots
    }

    assert availability["08:00"] is True
    assert availability["09:00"] is False
    assert availability["10:00"] is False
    assert availability["11:00"] is True


def test_multi_session_block_is_unavailable_if_any_hour_is_taken():
    facility = FacilityFactory(opening_hours="08:00 - 12:00")
    start = datetime(2025, 12, 14, 9, 0, tzinfo=TEHRAN)
    reservation = build_reservation(facility, start)

    ReservationSlot.objects.create(
        reservation=reservation,
        facility=facility,
        start_at=start.astimezone(dt_timezone.utc),
    )

    result = build_availability(
        facility,
        date(2025, 12, 14),
        sessions=2,
        now=NOW,
    )
    availability = {
        item.slot.start.strftime("%H:%M"): item.available
        for item in result.slots
    }

    assert availability["08:00"] is False
    assert availability["09:00"] is False
    assert availability["10:00"] is True
    assert result.total_price == Decimal("200000.00")


def test_unavailable_facility_has_no_bookable_slots():
    facility = FacilityFactory(opening_hours="08:00 - 12:00", availability=False)

    result = build_availability(
        facility,
        date(2025, 12, 14),
        sessions=1,
        now=NOW,
    )

    assert result.slots
    assert not result.has_availability


def build_reservation(facility, start):
    from apps.reservations.models import Reservation

    return Reservation.objects.create(
        user=UserFactory(),
        facility=facility,
        start_at=start.astimezone(dt_timezone.utc),
        end_at=(start + timedelta(hours=1)).astimezone(dt_timezone.utc),
        sessions=1,
        players=5,
        price_per_session=Decimal("100000.00"),
        total_price=Decimal("100000.00"),
    )
