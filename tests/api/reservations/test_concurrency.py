"""Race-condition defenses: the database guard wins even if pre-checks race."""

from __future__ import annotations

from datetime import timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.db import OperationalError

from apps.reservations.models import (
    Reservation,
    ReservationSlot,
    ReservationStatus,
)
from apps.reservations.services import SlotUnavailable, create_reservation
from tests.factories import FacilityFactory, UserFactory

from .utils import future_local_date, local_datetime

pytestmark = pytest.mark.django_db


def seed_conflicting_slot(facility, start):
    reservation = Reservation.objects.create(
        user=UserFactory(),
        facility=facility,
        start_at=start.astimezone(dt_timezone.utc),
        end_at=(start + timedelta(hours=1)).astimezone(dt_timezone.utc),
        sessions=1,
        players=5,
        price_per_session=Decimal("100000.00"),
        total_price=Decimal("100000.00"),
        status=ReservationStatus.CONFIRMED,
    )
    ReservationSlot.objects.create(
        reservation=reservation,
        facility=facility,
        start_at=start.astimezone(dt_timezone.utc),
    )
    return reservation


def test_database_constraint_prevents_booking_when_overlap_precheck_races():
    facility = FacilityFactory(opening_hours="08:00 - 23:00")
    start = local_datetime(future_local_date(), "10:00")
    seed_conflicting_slot(facility, start)

    with patch("django.db.models.query.QuerySet.exists", return_value=False):
        with pytest.raises(SlotUnavailable):
            create_reservation(
                user=UserFactory(),
                facility=facility,
                local_start=start,
                sessions=1,
                players=5,
            )

    # The reservation row and its slots were rolled back together.
    assert Reservation.objects.count() == 1
    assert ReservationSlot.objects.count() == 1


def test_sqlite_lock_error_becomes_slot_conflict():
    facility = FacilityFactory(opening_hours="08:00 - 23:00")
    start = local_datetime(future_local_date(), "10:00")

    with patch(
        "apps.reservations.services.ReservationSlot.objects.bulk_create",
        side_effect=OperationalError("database is locked"),
    ):
        with pytest.raises(SlotUnavailable):
            create_reservation(
                user=UserFactory(),
                facility=facility,
                local_start=start,
                sessions=1,
                players=5,
            )

    assert Reservation.objects.count() == 0
