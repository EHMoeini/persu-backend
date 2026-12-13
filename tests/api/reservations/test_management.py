"""Scheduled closure command tests."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.reservations.models import Reservation, ReservationStatus
from tests.factories import FacilityFactory, UserFactory

pytestmark = pytest.mark.django_db


def make_reservation(*, start_at, end_at, status):
    return Reservation.objects.create(
        user=UserFactory(),
        facility=FacilityFactory(),
        start_at=start_at,
        end_at=end_at,
        sessions=1,
        players=5,
        price_per_session=Decimal("100000.00"),
        total_price=Decimal("100000.00"),
        status=status,
    )


def test_close_reservations_expires_holds_and_completes_past_bookings():
    now = timezone.now()
    expired = make_reservation(
        start_at=now + timedelta(days=1),
        end_at=now + timedelta(days=1, hours=1),
        status=ReservationStatus.PENDING_PAYMENT,
    )
    Reservation.objects.filter(pk=expired.pk).update(
        expires_at=now - timedelta(minutes=1)
    )
    completed = make_reservation(
        start_at=now - timedelta(hours=2),
        end_at=now - timedelta(hours=1),
        status=ReservationStatus.CONFIRMED,
    )

    call_command("close_reservations")

    expired.refresh_from_db()
    completed.refresh_from_db()
    assert expired.status == ReservationStatus.EXPIRED
    assert completed.status == ReservationStatus.COMPLETED
