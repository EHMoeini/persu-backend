"""Payment callback, verification, idempotency, and failure tests."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.reservations.models import (
    Payment,
    PaymentStatus,
    Reservation,
    ReservationSlot,
    ReservationStatus,
)
from tests.factories import FacilityFactory

from .utils import booking_payload, callback_payload, future_local_date

pytestmark = pytest.mark.django_db


def create_booking(auth_client, facility, **overrides):
    response = auth_client.post(
        "/api/reservations",
        booking_payload(facility, **overrides),
        format="json",
    )
    assert response.status_code == 201, response.json()
    return response.json()


def test_signed_success_callback_confirms_payment_and_reservation(auth_client):
    facility = FacilityFactory()
    created = create_booking(auth_client, facility, sessions=2)
    payment = created["payment"]
    reservation = created["reservation"]

    response = auth_client.post(
        "/api/payments/callback",
        callback_payload(payment["authority"], payment["amount"]),
        format="json",
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["payment"]["status"] == PaymentStatus.PAID
    assert payload["payment"]["paidAt"] is not None
    assert payload["reservation"]["status"] == ReservationStatus.CONFIRMED
    assert payload["reservation"]["confirmedAt"] is not None
    assert payload["reservation"]["paymentStatus"] == PaymentStatus.PAID
    assert payload["reservation"]["canCancel"] is True

    stored = Reservation.objects.get(pk=reservation["id"])
    assert stored.status == ReservationStatus.CONFIRMED
    assert stored.expires_at is None
    assert stored.payment.status == PaymentStatus.PAID
    assert ReservationSlot.objects.filter(
        reservation=stored,
        is_active=True,
    ).count() == 2


def test_duplicate_success_callback_is_idempotent(auth_client):
    facility = FacilityFactory()
    created = create_booking(auth_client, facility)
    payment = created["payment"]
    callback = callback_payload(payment["authority"], payment["amount"])

    first = auth_client.post("/api/payments/callback", callback, format="json")
    assert first.status_code == 200
    first_payload = first.json()

    second = auth_client.post("/api/payments/callback", callback, format="json")
    assert second.status_code == 200
    second_payload = second.json()

    assert second_payload["payment"]["status"] == PaymentStatus.PAID
    assert (
        second_payload["payment"]["paidAt"]
        == first_payload["payment"]["paidAt"]
    )
    assert (
        second_payload["reservation"]["confirmedAt"]
        == first_payload["reservation"]["confirmedAt"]
    )
    assert Payment.objects.filter(
        reservation_id=created["reservation"]["id"]
    ).count() == 1


def test_invalid_callback_signature_does_not_confirm(auth_client):
    facility = FacilityFactory()
    created = create_booking(auth_client, facility)
    payment = created["payment"]

    response = auth_client.post(
        "/api/payments/callback",
        callback_payload(
            payment["authority"],
            payment["amount"],
            signature="0" * 64,
        ),
        format="json",
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_payment_callback"

    reservation = Reservation.objects.get(pk=created["reservation"]["id"])
    assert reservation.status == ReservationStatus.PENDING_PAYMENT
    assert reservation.payment.status == PaymentStatus.INITIATED


def test_callback_amount_mismatch_is_rejected(auth_client):
    facility = FacilityFactory()
    created = create_booking(auth_client, facility)
    payment = created["payment"]

    response = auth_client.post(
        "/api/payments/callback",
        callback_payload(payment["authority"], "1.00"),
        format="json",
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "payment_amount_mismatch"

    reservation = Reservation.objects.get(pk=created["reservation"]["id"])
    assert reservation.status == ReservationStatus.PENDING_PAYMENT
    assert reservation.payment.status == PaymentStatus.INITIATED


def test_failed_callback_cancels_reservation_and_releases_slot(auth_client, api_client):
    facility = FacilityFactory()
    booking_date = future_local_date()
    created = create_booking(
        auth_client,
        facility,
        booking_date=booking_date,
        start="10:00",
    )
    payment = created["payment"]

    response = auth_client.post(
        "/api/payments/callback",
        callback_payload(
            payment["authority"],
            payment["amount"],
            status="failed",
            reference="failed-reference",
        ),
        format="json",
    )

    assert response.status_code == 200
    assert response.json()["payment"]["status"] == PaymentStatus.FAILED
    assert (
        response.json()["reservation"]["status"]
        == ReservationStatus.CANCELLED
    )
    assert not ReservationSlot.objects.filter(is_active=True).exists()

    availability = api_client.get(
        f"/api/facilities/{facility.pk}/availability",
        {
            "date": created["reservation"]["date"],
            "sessions": 1,
        },
    )
    slots = {slot["start"]: slot for slot in availability.json()["slots"]}
    assert slots["10:00"]["available"] is True


def test_expired_payment_callback_is_rejected_and_releases_slot(auth_client):
    facility = FacilityFactory()
    created = create_booking(auth_client, facility)
    payment = created["payment"]
    Reservation.objects.filter(pk=created["reservation"]["id"]).update(
        expires_at=timezone.now() - timedelta(minutes=1)
    )

    response = auth_client.post(
        "/api/payments/callback",
        callback_payload(payment["authority"], payment["amount"]),
        format="json",
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "payment_expired"

    reservation = Reservation.objects.get(pk=created["reservation"]["id"])
    assert reservation.status == ReservationStatus.EXPIRED
    assert reservation.payment.status == PaymentStatus.EXPIRED
    assert not ReservationSlot.objects.filter(is_active=True).exists()


def test_callback_after_cancellation_is_rejected(auth_client):
    facility = FacilityFactory()
    created = create_booking(auth_client, facility)
    payment = created["payment"]
    auth_client.post(f"/api/reservations/{created['reservation']['id']}/cancel")

    response = auth_client.post(
        "/api/payments/callback",
        callback_payload(payment["authority"], payment["amount"]),
        format="json",
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "payment_not_payable"
    assert (
        Payment.objects.get(pk=payment["id"]).status
        == PaymentStatus.CANCELLED
    )


def test_duplicate_success_callback_after_cancel_is_idempotent(auth_client):
    facility = FacilityFactory()
    created = create_booking(auth_client, facility)
    payment = created["payment"]
    callback = callback_payload(payment["authority"], payment["amount"])

    confirmed = auth_client.post("/api/payments/callback", callback, format="json")
    assert confirmed.status_code == 200

    cancelled = auth_client.post(
        f"/api/reservations/{created['reservation']['id']}/cancel"
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == ReservationStatus.CANCELLED
    stored_payment = Payment.objects.get(pk=payment["id"])
    assert stored_payment.status == PaymentStatus.PAID

    duplicate = auth_client.post("/api/payments/callback", callback, format="json")

    assert duplicate.status_code == 200
    assert duplicate.json()["payment"]["status"] == PaymentStatus.PAID
    assert duplicate.json()["reservation"]["status"] == ReservationStatus.CANCELLED
    assert Payment.objects.filter(
        reservation_id=created["reservation"]["id"]
    ).count() == 1


def test_callback_for_unknown_authority_returns_not_found(auth_client):
    response = auth_client.post(
        "/api/payments/callback",
        callback_payload("missing-authority", "100000.00"),
        format="json",
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_payment_status_permissions(
    auth_client,
    other_auth_client,
    staff_auth_client,
    api_client,
):
    facility = FacilityFactory()
    created = create_booking(auth_client, facility)
    url = f"/api/payments/{created['payment']['id']}"

    owner = auth_client.get(url)
    assert owner.status_code == 200
    assert owner.json()["status"] == PaymentStatus.INITIATED

    other = other_auth_client.get(url)
    assert other.status_code == 403

    staff = staff_auth_client.get(url)
    assert staff.status_code == 200

    anonymous = api_client.get(url)
    assert anonymous.status_code == 401


def test_verify_endpoint_expires_stale_hold(auth_client):
    facility = FacilityFactory()
    created = create_booking(auth_client, facility)
    payment_id = created["payment"]["id"]
    url = f"/api/payments/{payment_id}/verify"

    initial = auth_client.post(url)
    assert initial.status_code == 200
    assert initial.json()["payment"]["status"] == PaymentStatus.INITIATED

    Reservation.objects.filter(pk=created["reservation"]["id"]).update(
        expires_at=timezone.now() - timedelta(minutes=1)
    )

    expired = auth_client.post(url)
    assert expired.status_code == 200
    assert expired.json()["payment"]["status"] == PaymentStatus.EXPIRED
    assert (
        expired.json()["reservation"]["status"]
        == ReservationStatus.EXPIRED
    )
    assert not ReservationSlot.objects.filter(is_active=True).exists()


def test_verify_endpoint_reports_confirmed_after_callback(auth_client):
    facility = FacilityFactory()
    created = create_booking(auth_client, facility)
    payment = created["payment"]

    callback = auth_client.post(
        "/api/payments/callback",
        callback_payload(payment["authority"], payment["amount"]),
        format="json",
    )
    assert callback.status_code == 200

    response = auth_client.post(f"/api/payments/{payment['id']}/verify")

    assert response.status_code == 200
    assert response.json()["payment"]["status"] == PaymentStatus.PAID
    assert (
        response.json()["reservation"]["status"]
        == ReservationStatus.CONFIRMED
    )


def test_payment_initiate_omits_redirect_after_confirmation(auth_client):
    facility = FacilityFactory()
    created = create_booking(auth_client, facility)
    payment = created["payment"]
    confirmed = auth_client.post(
        "/api/payments/callback",
        callback_payload(payment["authority"], payment["amount"]),
        format="json",
    )
    assert confirmed.status_code == 200

    response = auth_client.post(
        "/api/payments/initiate",
        {"reservationId": created["reservation"]["id"]},
        format="json",
    )

    assert response.status_code == 200
    assert response.json()["payment"]["status"] == PaymentStatus.PAID
    assert response.json()["paymentUrl"] == ""


def test_payment_initiate_is_idempotent(
    auth_client,
    other_auth_client,
    api_client,
):
    facility = FacilityFactory()
    created = create_booking(auth_client, facility)
    url = "/api/payments/initiate"
    body = {"reservationId": created["reservation"]["id"]}

    first = auth_client.post(url, body, format="json")
    second = auth_client.post(url, body, format="json")

    assert first.status_code == 200
    assert second.status_code == 200
    assert (
        first.json()["payment"]["authority"]
        == created["payment"]["authority"]
        == second.json()["payment"]["authority"]
    )
    assert first.json()["paymentUrl"] == created["paymentUrl"]
    assert Payment.objects.count() == 1

    other = other_auth_client.post(url, body, format="json")
    assert other.status_code == 403

    anonymous = api_client.post(url, body, format="json")
    assert anonymous.status_code == 401

    unknown = auth_client.post(
        url,
        {"reservationId": "00000000-0000-0000-0000-000000000000"},
        format="json",
    )
    assert unknown.status_code == 404


def test_payment_initiate_rejects_cancelled_reservation(auth_client):
    facility = FacilityFactory()
    created = create_booking(auth_client, facility)
    auth_client.post(f"/api/reservations/{created['reservation']['id']}/cancel")

    response = auth_client.post(
        "/api/payments/initiate",
        {"reservationId": created["reservation"]["id"]},
        format="json",
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "payment_not_payable"
