"""Unit and API tests for the Zarinpal adapter and browser callback."""

from __future__ import annotations

from decimal import Decimal
from urllib.parse import parse_qs, urlparse

import pytest
from django.test import override_settings

from apps.reservations import services
from apps.reservations.gateways import (
    PaymentGatewayError,
    PaymentVerificationFailed,
    VerifiedPayment,
    ZarinpalPaymentGateway,
)
from apps.reservations.models import (
    Payment,
    PaymentStatus,
    Reservation,
    ReservationSlot,
    ReservationStatus,
)
from tests.factories import FacilityFactory

from .utils import booking_payload

pytestmark = pytest.mark.django_db


def _create_booking(auth_client, facility):
    response = auth_client.post(
        "/api/reservations",
        booking_payload(facility),
        format="json",
    )
    assert response.status_code == 201, response.json()
    return response.json()


def _gateway(transport):
    return ZarinpalPaymentGateway(
        merchant_id="12345678-1234-1234-1234-123456789012",
        callback_url="https://api.persu.fpna.ir/api/payments/callback",
        request_url="https://payment.zarinpal.com/pg/v4/payment/request.json",
        verify_url="https://payment.zarinpal.com/pg/v4/payment/verify.json",
        start_pay_url="https://payment.zarinpal.com/pg/StartPay",
        description="Persu reservation",
        timeout=7,
        transport=transport,
    )


class FakeProvider:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    def verify_payment(self, authority, amount):
        self.calls.append((authority, amount))
        if self.error is not None:
            raise self.error
        return self.result


class InitiationFailingProvider:
    def initiate(self, amount):
        raise PaymentGatewayError("provider down")


class TestZarinpalGateway:
    def test_initiate_converts_toman_to_rial_and_returns_start_pay_url(self):
        calls = []

        def transport(url, payload, timeout):
            calls.append((url, payload, timeout))
            return {"data": {"code": 100, "authority": "A" * 36}}

        initiated = _gateway(transport).initiate(Decimal("150000.00"))

        assert initiated.gateway == "zarinpal"
        assert initiated.authority == "A" * 36
        assert initiated.payment_url == (
            "https://payment.zarinpal.com/pg/StartPay/" + "A" * 36
        )
        assert calls == [
            (
                "https://payment.zarinpal.com/pg/v4/payment/request.json",
                {
                    "merchant_id": "12345678-1234-1234-1234-123456789012",
                    "amount": 1_500_000,
                    "callback_url": (
                        "https://api.persu.fpna.ir/api/payments/callback"
                    ),
                    "description": "Persu reservation",
                },
                7,
            )
        ]

    def test_verify_accepts_fresh_and_already_verified_payments(self):
        for code in (100, 101):
            verified = _gateway(
                lambda url, payload, timeout, code=code: {
                    "data": {"code": code, "ref_id": 987654321}
                }
            ).verify_payment("A" * 36, Decimal("150000.00"))

            assert verified == VerifiedPayment(
                gateway="zarinpal",
                status="success",
                reference="987654321",
            )

    def test_rejected_initiation_raises_without_leaking_credentials(self):
        gateway = _gateway(
            lambda url, payload, timeout: {
                "data": {"code": -9, "message": "merchant rejected"}
            }
        )

        with pytest.raises(PaymentGatewayError) as caught:
            gateway.initiate(Decimal("150000.00"))

        assert "12345678-1234" not in str(caught.value)

    def test_unverified_payment_raises_verification_error(self):
        gateway = _gateway(
            lambda url, payload, timeout: {"data": {"code": -51}}
        )

        with pytest.raises(PaymentVerificationFailed):
            gateway.verify_payment("A" * 36, Decimal("150000.00"))


@override_settings(PAYMENT_GATEWAY="zarinpal")
def test_mock_checkout_is_disabled_for_zarinpal(api_client):
    page = api_client.get(
        "/api/payments/mock-checkout",
        {"authority": "mock-anything"},
    )
    assert page.status_code == 404
    assert page.json()["error"]["code"] == "not_found"

    complete = api_client.post(
        "/api/payments/mock-checkout",
        {"authority": "mock-anything", "result": "success"},
        format="json",
    )
    assert complete.status_code == 404
    assert complete.json()["error"]["code"] == "not_found"


def test_provider_initiation_failure_rolls_back_booking(auth_client, monkeypatch):
    facility = FacilityFactory()
    monkeypatch.setattr(services, "gateway", InitiationFailingProvider())

    response = auth_client.post(
        "/api/reservations",
        booking_payload(facility),
        format="json",
    )

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "payment_gateway_unavailable"
    assert not Reservation.objects.exists()
    assert not Payment.objects.exists()


def test_browser_success_callback_verifies_and_redirects(auth_client, monkeypatch):
    facility = FacilityFactory()
    created = _create_booking(auth_client, facility)
    payment = created["payment"]
    provider = FakeProvider(
        result=VerifiedPayment(
            gateway="zarinpal",
            status="success",
            reference="ref-123",
        )
    )
    monkeypatch.setattr(services, "gateway", provider)

    response = auth_client.get(
        "/api/payments/callback",
        {"Authority": payment["authority"], "Status": "OK"},
    )

    assert response.status_code == 302
    redirect = urlparse(response["Location"])
    assert redirect.path == "/payment"
    query = parse_qs(redirect.query)
    assert query["paymentId"] == [payment["id"]]
    assert query["reservationId"] == [created["reservation"]["id"]]
    assert query["status"] == [PaymentStatus.PAID]
    assert provider.calls == [
        (payment["authority"], Decimal(payment["amount"]))
    ]

    stored_payment = Payment.objects.get(pk=payment["id"])
    stored_reservation = Reservation.objects.get(
        pk=created["reservation"]["id"]
    )
    assert stored_payment.status == PaymentStatus.PAID
    assert stored_payment.reference == "ref-123"
    assert stored_reservation.status == ReservationStatus.CONFIRMED
    assert stored_reservation.expires_at is None


def test_browser_failed_callback_cancels_without_verifying(
    auth_client,
    monkeypatch,
):
    facility = FacilityFactory()
    created = _create_booking(auth_client, facility)
    payment = created["payment"]
    provider = FakeProvider()
    monkeypatch.setattr(services, "gateway", provider)

    response = auth_client.get(
        "/api/payments/callback",
        {"Authority": payment["authority"], "Status": "NOK"},
    )

    assert response.status_code == 302
    query = parse_qs(urlparse(response["Location"]).query)
    assert query["status"] == [PaymentStatus.FAILED]
    assert provider.calls == []
    assert Payment.objects.get(pk=payment["id"]).status == PaymentStatus.FAILED
    assert (
        Reservation.objects.get(pk=created["reservation"]["id"]).status
        == ReservationStatus.CANCELLED
    )
    assert not ReservationSlot.objects.filter(is_active=True).exists()


def test_late_provider_charge_after_cancellation_is_recorded_for_refund(
    auth_client,
    monkeypatch,
):
    facility = FacilityFactory()
    created = _create_booking(auth_client, facility)
    payment = created["payment"]
    auth_client.post(f"/api/reservations/{created['reservation']['id']}/cancel")
    monkeypatch.setattr(
        services,
        "gateway",
        FakeProvider(
            result=VerifiedPayment(
                gateway="zarinpal",
                status="success",
                reference="late-ref",
            )
        ),
    )

    response = auth_client.get(
        "/api/payments/callback",
        {"Authority": payment["authority"], "Status": "OK"},
    )

    assert response.status_code == 302
    query = parse_qs(urlparse(response["Location"]).query)
    assert query["status"] == [PaymentStatus.CANCELLED]
    stored = Payment.objects.get(pk=payment["id"])
    assert stored.status == PaymentStatus.CANCELLED
    assert stored.reference == "late-ref"
    assert stored.gateway_payload["late_success_reference"] == "late-ref"


def test_browser_callback_does_not_confirm_unverified_payment(
    auth_client,
    monkeypatch,
):
    facility = FacilityFactory()
    created = _create_booking(auth_client, facility)
    payment = created["payment"]
    monkeypatch.setattr(
        services,
        "gateway",
        FakeProvider(error=PaymentVerificationFailed()),
    )

    response = auth_client.get(
        "/api/payments/callback",
        {"Authority": payment["authority"], "Status": "OK"},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_payment_callback"
    assert Payment.objects.get(pk=payment["id"]).status == PaymentStatus.INITIATED
    assert (
        Reservation.objects.get(pk=created["reservation"]["id"]).status
        == ReservationStatus.PENDING_PAYMENT
    )


def test_browser_callback_returns_bad_gateway_when_inquiry_fails(
    auth_client,
    monkeypatch,
):
    facility = FacilityFactory()
    created = _create_booking(auth_client, facility)
    payment = created["payment"]
    monkeypatch.setattr(
        services,
        "gateway",
        FakeProvider(error=PaymentGatewayError("offline")),
    )

    response = auth_client.get(
        "/api/payments/callback",
        {"Authority": payment["authority"], "Status": "OK"},
    )

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "payment_verification_unavailable"
    assert Payment.objects.get(pk=payment["id"]).status == PaymentStatus.INITIATED


def test_browser_callback_rejects_invalid_status(auth_client):
    response = auth_client.get(
        "/api/payments/callback",
        {"Authority": "missing", "Status": "MAYBE"},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "validation_error"


def test_verify_endpoint_recovers_a_missed_success_callback(
    auth_client,
    monkeypatch,
):
    facility = FacilityFactory()
    created = _create_booking(auth_client, facility)
    payment = created["payment"]
    provider = FakeProvider(
        result=VerifiedPayment(
            gateway="zarinpal",
            status="success",
            reference="ref-recovered",
        )
    )
    monkeypatch.setattr(services, "gateway", provider)

    response = auth_client.post(f"/api/payments/{payment['id']}/verify")

    assert response.status_code == 200
    payload = response.json()
    assert payload["payment"]["status"] == PaymentStatus.PAID
    assert payload["payment"]["reference"] == "ref-recovered"
    assert payload["reservation"]["status"] == ReservationStatus.CONFIRMED
