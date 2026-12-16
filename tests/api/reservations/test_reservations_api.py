"""Reservation API lifecycle, validation, availability, and permission tests."""

from __future__ import annotations

from datetime import timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal

import pytest
from django.conf import settings
from django.utils import timezone

from apps.reservations.hours import reservation_timezone
from apps.reservations.jalali import format_jalali_date
from apps.reservations.models import (
    Payment,
    PaymentStatus,
    Reservation,
    ReservationSlot,
    ReservationStatus,
)
from tests.factories import FacilityFactory

from .utils import (
    booking_payload,
    future_local_date,
    local_datetime,
    past_local_date,
)

pytestmark = pytest.mark.django_db


def create_booking(client, facility, **overrides):
    return client.post(
        "/api/reservations",
        booking_payload(facility, **overrides),
        format="json",
    )


def test_create_returns_pending_reservation_with_server_calculated_price(
    auth_client,
    user,
):
    facility = FacilityFactory(price="150000.00", opening_hours="08:00 - 23:00")
    booking_date = future_local_date()

    response = create_booking(
        auth_client,
        facility,
        booking_date=booking_date,
        sessions=2,
        players=6,
        totalPrice=1,
        price=1,
    )

    assert response.status_code == 201
    payload = response.json()
    reservation = payload["reservation"]
    payment = payload["payment"]

    assert reservation["status"] == ReservationStatus.PENDING_PAYMENT
    assert reservation["sessions"] == 2
    assert reservation["players"] == 6
    assert reservation["date"] == format_jalali_date(booking_date)
    assert reservation["startTime"] == "10:00"
    assert reservation["endTime"] == "12:00"
    assert reservation["pricePerSession"] == 150000.0
    assert reservation["totalPrice"] == 300000.0
    assert reservation["paymentStatus"] == PaymentStatus.INITIATED
    assert payment["status"] == PaymentStatus.INITIATED
    assert payment["amount"] == 300000.0
    assert payment["authority"]
    assert payload["paymentUrl"] == (
        f"{settings.PAYMENT_PUBLIC_BASE_URL}/api/payments/mock-checkout"
        f"?authority={payment['authority']}"
    )
    assert payload["paymentUrl"] != settings.RESERVATION_PAYMENT_REDIRECT_URL

    stored = Reservation.objects.get(pk=reservation["id"])
    assert stored.user == user
    assert stored.facility == facility
    assert stored.total_price == Decimal("300000.00")
    assert stored.expires_at is not None
    assert ReservationSlot.objects.filter(reservation=stored).count() == 2

    expected_start = local_datetime(booking_date, "10:00").astimezone(
        dt_timezone.utc
    )
    # API startAt is UTC and must represent the Tehran local start.
    assert reservation["startAt"].startswith(
        expected_start.strftime("%Y-%m-%dT%H:%M:%S")
    )


def test_create_rejects_invalid_jalali_date(auth_client):
    facility = FacilityFactory()

    response = auth_client.post(
        "/api/reservations",
        {
            "facility": str(facility.pk),
            "date": "1404-13-01",
            "startTime": "10:00",
            "sessions": 1,
            "players": 5,
        },
        format="json",
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "validation_error"


def test_create_rejects_non_hour_aligned_time(auth_client):
    facility = FacilityFactory()

    response = create_booking(auth_client, facility, start="10:15")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_booking"


def test_create_rejects_block_outside_opening_hours(auth_client):
    facility = FacilityFactory(opening_hours="08:00 - 23:00")

    response = create_booking(auth_client, facility, start="22:00", sessions=2)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_booking"


def test_create_rejects_past_date(auth_client):
    facility = FacilityFactory()

    response = create_booking(
        auth_client,
        facility,
        booking_date=past_local_date(),
        start="10:00",
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_booking"


@pytest.mark.parametrize(
    ("field", "value"),
    [("sessions", 0), ("players", 0), ("sessions", 99), ("players", 999)],
)
def test_create_rejects_invalid_counts(auth_client, field, value):
    facility = FacilityFactory()

    response = create_booking(auth_client, facility, **{field: value})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "validation_error"


def test_create_rejects_unknown_facility(auth_client):
    response = auth_client.post(
        "/api/reservations",
        {
            "facility": "00000000-0000-0000-0000-000000000000",
            "date": format_jalali_date(future_local_date()),
            "startTime": "10:00",
            "sessions": 1,
            "players": 5,
        },
        format="json",
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "validation_error"


def test_create_requires_authentication(api_client):
    facility = FacilityFactory()

    response = api_client.post(
        "/api/reservations",
        booking_payload(facility),
        format="json",
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_double_booking_returns_conflict(auth_client):
    facility = FacilityFactory()

    first = create_booking(auth_client, facility, start="10:00")
    second = create_booking(auth_client, facility, start="10:00")

    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "slot_unavailable"
    assert Reservation.objects.count() == 1


def test_adjacent_bookings_are_allowed(auth_client):
    facility = FacilityFactory()

    first = create_booking(auth_client, facility, start="10:00", sessions=1)
    second = create_booking(auth_client, facility, start="11:00", sessions=1)

    assert first.status_code == 201
    assert second.status_code == 201
    assert Reservation.objects.count() == 2
    assert ReservationSlot.objects.filter(is_active=True).count() == 2


def test_unavailable_facility_cannot_be_booked(auth_client):
    facility = FacilityFactory(availability=False)

    response = create_booking(auth_client, facility)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "facility_unavailable"


def test_availability_marks_taken_slot_and_returns_price_breakdown(api_client, auth_client):
    facility = FacilityFactory(price="125000.00", opening_hours="08:00 - 23:00")
    booking_date = future_local_date()
    date_value = format_jalali_date(booking_date)

    before = api_client.get(
        f"/api/facilities/{facility.pk}/availability",
        {"date": date_value, "sessions": 1},
    )
    assert before.status_code == 200
    before_payload = before.json()
    assert before_payload["timezone"] == "Asia/Tehran"
    assert before_payload["pricePerSession"] == 125000.0
    assert before_payload["totalPrice"] == 125000.0
    assert before_payload["date"] == date_value
    assert before_payload["gregorianDate"] == booking_date.isoformat()
    slots_before = {slot["start"]: slot for slot in before_payload["slots"]}
    assert slots_before["10:00"]["available"] is True

    created = create_booking(
        auth_client,
        facility,
        booking_date=booking_date,
        start="10:00",
        sessions=1,
    )
    assert created.status_code == 201

    after = api_client.get(
        f"/api/facilities/{facility.pk}/availability",
        {"date": date_value, "sessions": 1},
    )
    slots_after = {slot["start"]: slot for slot in after.json()["slots"]}
    assert slots_after["10:00"]["available"] is False
    assert slots_after["11:00"]["available"] is True

    two_hour = api_client.get(
        f"/api/facilities/{facility.pk}/availability",
        {"date": date_value, "sessions": 2},
    )
    assert two_hour.status_code == 200
    two_hour_slots = {
        slot["start"]: slot for slot in two_hour.json()["slots"]
    }
    assert two_hour_slots["10:00"]["available"] is False
    assert two_hour_slots["11:00"]["available"] is True
    assert two_hour.json()["totalPrice"] == 250000.0


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"date": "1404-13-01"},
        {"date": format_jalali_date(future_local_date()), "sessions": 0},
    ],
)
def test_availability_rejects_invalid_query(api_client, params):
    facility = FacilityFactory()

    response = api_client.get(
        f"/api/facilities/{facility.pk}/availability",
        params,
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "validation_error"


def test_availability_returns_404_for_unknown_facility(api_client):
    response = api_client.get(
        "/api/facilities/00000000-0000-0000-0000-000000000000/availability",
        {"date": format_jalali_date(future_local_date())},
    )

    assert response.status_code == 404


def test_list_returns_paginated_own_reservations(auth_client, other_auth_client):
    facility = FacilityFactory()
    create_booking(auth_client, facility, start="10:00")
    create_booking(other_auth_client, facility, start="12:00")

    response = auth_client.get("/api/reservations", {"page_size": 1})

    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"count", "next", "previous", "results"}
    assert payload["count"] == 1
    assert len(payload["results"]) == 1
    assert payload["results"][0]["startTime"] == "10:00"


def test_staff_list_sees_all_reservations(
    staff_auth_client,
    auth_client,
    other_auth_client,
):
    facility = FacilityFactory()
    create_booking(auth_client, facility, start="10:00")
    create_booking(other_auth_client, facility, start="12:00")

    response = staff_auth_client.get("/api/reservations")

    assert response.status_code == 200
    assert response.json()["count"] == 2


def test_list_filters(auth_client):
    facility = FacilityFactory()
    booking_date = future_local_date()
    create_booking(auth_client, facility, booking_date=booking_date, start="10:00")

    by_status = auth_client.get(
        "/api/reservations",
        {"status": ReservationStatus.PENDING_PAYMENT},
    )
    assert by_status.json()["count"] == 1

    by_other_status = auth_client.get(
        "/api/reservations",
        {"status": ReservationStatus.CONFIRMED},
    )
    assert by_other_status.json()["count"] == 0

    by_facility = auth_client.get(
        "/api/reservations",
        {"facility": str(facility.pk)},
    )
    assert by_facility.json()["count"] == 1

    by_date = auth_client.get(
        "/api/reservations",
        {"date": format_jalali_date(booking_date)},
    )
    assert by_date.json()["count"] == 1

    bad_status = auth_client.get("/api/reservations", {"status": "unknown"})
    assert bad_status.status_code == 400

    bad_facility = auth_client.get("/api/reservations", {"facility": "not-a-uuid"})
    assert bad_facility.status_code == 400

    bad_date = auth_client.get("/api/reservations", {"date": "1404-13-01"})
    assert bad_date.status_code == 400


def test_detail_permissions(
    auth_client,
    other_auth_client,
    staff_auth_client,
    api_client,
):
    facility = FacilityFactory()
    created = create_booking(auth_client, facility).json()["reservation"]
    url = f"/api/reservations/{created['id']}"

    owner = auth_client.get(url)
    assert owner.status_code == 200

    other = other_auth_client.get(url)
    assert other.status_code == 403
    assert other.json()["error"]["code"] == "forbidden"

    staff = staff_auth_client.get(url)
    assert staff.status_code == 200

    anonymous = api_client.get(url)
    assert anonymous.status_code == 401


def test_cancel_pending_releases_slot_and_allows_rebooking(auth_client):
    facility = FacilityFactory()
    booking_date = future_local_date()
    created = create_booking(
        auth_client,
        facility,
        booking_date=booking_date,
        start="10:00",
    ).json()["reservation"]

    response = auth_client.post(f"/api/reservations/{created['id']}/cancel")

    assert response.status_code == 200
    assert response.json()["status"] == ReservationStatus.CANCELLED
    assert response.json()["canCancel"] is False
    assert not ReservationSlot.objects.filter(is_active=True).exists()

    availability = auth_client.get(
        f"/api/facilities/{facility.pk}/availability",
        {"date": format_jalali_date(booking_date), "sessions": 1},
    )
    slots = {slot["start"]: slot for slot in availability.json()["slots"]}
    assert slots["10:00"]["available"] is True

    rebooked = create_booking(
        auth_client,
        facility,
        booking_date=booking_date,
        start="10:00",
    )
    assert rebooked.status_code == 201


def test_cancel_permissions_and_repeat_cancel(
    auth_client,
    other_auth_client,
    staff_auth_client,
):
    facility = FacilityFactory()
    created = create_booking(auth_client, facility).json()["reservation"]
    url = f"/api/reservations/{created['id']}/cancel"

    other = other_auth_client.post(url)
    assert other.status_code == 403

    staff = staff_auth_client.post(url)
    assert staff.status_code == 200

    repeated = auth_client.post(url)
    assert repeated.status_code == 409
    assert repeated.json()["error"]["code"] == "reservation_not_cancellable"


def test_cannot_cancel_after_start(auth_client):
    facility = FacilityFactory()
    created = create_booking(auth_client, facility).json()["reservation"]
    now = timezone.now()
    Reservation.objects.filter(pk=created["id"]).update(
        start_at=now - timedelta(hours=2),
        end_at=now - timedelta(hours=1),
    )

    response = auth_client.post(f"/api/reservations/{created['id']}/cancel")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "reservation_not_cancellable"


def test_expired_hold_is_released_before_availability(api_client, auth_client):
    facility = FacilityFactory()
    booking_date = future_local_date()
    created = create_booking(
        auth_client,
        facility,
        booking_date=booking_date,
        start="10:00",
    ).json()["reservation"]
    Reservation.objects.filter(pk=created["id"]).update(
        expires_at=timezone.now() - timedelta(minutes=1)
    )

    availability = api_client.get(
        f"/api/facilities/{facility.pk}/availability",
        {"date": format_jalali_date(booking_date), "sessions": 1},
    )
    slots = {slot["start"]: slot for slot in availability.json()["slots"]}
    assert slots["10:00"]["available"] is True

    reservation = Reservation.objects.get(pk=created["id"])
    assert reservation.status == ReservationStatus.EXPIRED
    assert reservation.payment.status == PaymentStatus.EXPIRED
    assert not ReservationSlot.objects.filter(is_active=True).exists()


def test_payment_is_created_but_reservation_is_not_confirmed(auth_client):
    facility = FacilityFactory()
    created = create_booking(auth_client, facility).json()

    reservation = Reservation.objects.get(pk=created["reservation"]["id"])
    payment = Payment.objects.get(pk=created["payment"]["id"])
    assert reservation.status == ReservationStatus.PENDING_PAYMENT
    assert reservation.confirmed_at is None
    assert payment.status == PaymentStatus.INITIATED
    assert payment.paid_at is None
