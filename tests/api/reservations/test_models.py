"""Database-level integrity tests for reservation models."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.reservations.models import (
    Payment,
    PaymentStatus,
    Reservation,
    ReservationSlot,
    ReservationStatus,
)
from tests.factories import FacilityFactory, UserFactory

pytestmark = pytest.mark.django_db


def make_reservation(**overrides) -> Reservation:
    now = timezone.now() + timedelta(days=1)
    values = {
        "user": UserFactory(),
        "facility": FacilityFactory(),
        "start_at": now,
        "end_at": now + timedelta(hours=2),
        "sessions": 2,
        "players": 10,
        "price_per_session": Decimal("100000.00"),
        "total_price": Decimal("200000.00"),
    }
    values.update(overrides)
    return Reservation.objects.create(**values)


def test_end_must_be_after_start():
    now = timezone.now()
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            make_reservation(start_at=now, end_at=now)


def test_sessions_must_be_positive():
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            make_reservation(sessions=0)


def test_total_price_must_match_price_times_sessions():
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            make_reservation(
                sessions=2,
                price_per_session=Decimal("100000.00"),
                total_price=Decimal("100000.00"),
            )


def test_players_must_be_positive():
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            make_reservation(players=0)


def test_active_slot_is_unique_per_facility_and_start():
    facility = FacilityFactory()
    start = timezone.now() + timedelta(days=1)
    first = make_reservation(facility=facility, start_at=start)
    second = make_reservation(
        facility=facility,
        start_at=start,
        end_at=start + timedelta(hours=1),
        sessions=1,
        total_price=Decimal("100000.00"),
    )
    ReservationSlot.objects.create(
        reservation=first,
        facility=facility,
        start_at=start,
    )

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            ReservationSlot.objects.create(
                reservation=second,
                facility=facility,
                start_at=start,
            )


def test_inactive_slot_can_be_reused():
    facility = FacilityFactory()
    start = timezone.now() + timedelta(days=1)
    first = make_reservation(facility=facility, start_at=start)
    second = make_reservation(
        facility=facility,
        start_at=start,
        end_at=start + timedelta(hours=1),
        sessions=1,
        total_price=Decimal("100000.00"),
    )
    slot = ReservationSlot.objects.create(
        reservation=first,
        facility=facility,
        start_at=start,
    )
    slot.is_active = False
    slot.save(update_fields=["is_active"])

    ReservationSlot.objects.create(
        reservation=second,
        facility=facility,
        start_at=start,
    )
    assert ReservationSlot.objects.filter(is_active=True).count() == 1


def test_payment_authority_is_unique():
    reservation = make_reservation()
    values = {
        "reservation": reservation,
        "authority": "same-authority",
        "amount": Decimal("200000.00"),
        "status": PaymentStatus.INITIATED,
    }
    Payment.objects.create(**values)

    other = make_reservation()
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Payment.objects.create(
                **{**values, "reservation": other, "status": PaymentStatus.INITIATED}
            )


def test_payment_amount_must_be_non_negative():
    reservation = make_reservation()
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Payment.objects.create(
                reservation=reservation,
                authority="negative-amount",
                amount=Decimal("-1.00"),
            )


def test_default_statuses():
    reservation = make_reservation()
    assert reservation.status == ReservationStatus.PENDING_PAYMENT
    assert not Payment.objects.filter(reservation=reservation).exists()
