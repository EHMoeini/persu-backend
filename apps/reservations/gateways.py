"""Payment gateway adapters.

The default mock adapter keeps local development and the test suite offline. A
Zarinpal adapter is selected with ``PAYMENT_GATEWAY=zarinpal``; both adapters
return a server-generated payment URL and never expose provider secrets.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from django.conf import settings

CALLBACK_SUCCESS = "success"
CALLBACK_FAILED = "failed"
CALLBACK_STATUSES = {CALLBACK_SUCCESS, CALLBACK_FAILED}


class InvalidPaymentSignature(Exception):
    """Raised when a callback signature cannot be verified."""


class PaymentGatewayError(Exception):
    """The payment provider could not create or verify a payment."""


class PaymentVerificationFailed(Exception):
    """The provider rejected or could not confirm a callback payment."""


@dataclass(frozen=True)
class InitiatedPayment:
    gateway: str
    authority: str
    payment_url: str


@dataclass(frozen=True)
class VerifiedPayment:
    gateway: str
    status: str
    reference: str = ""


def _amount_string(amount: Decimal) -> str:
    return str(Decimal(amount).quantize(Decimal("0.01")))


def _to_irr(amount: Decimal) -> int:
    """Convert the API's Toman amount to Zarinpal's Rial amount."""

    try:
        value = (Decimal(amount) * Decimal("10")).to_integral_value(
            rounding=ROUND_HALF_UP
        )
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise PaymentGatewayError("Invalid payment amount.") from exc
    if value <= 0:
        raise PaymentGatewayError("Payment amount must be positive.")
    return int(value)


def _post_json(url: str, payload: dict, timeout: int) -> dict:
    body = json.dumps(payload).encode("utf-8")
    request = Request(
        url,
        data=body,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, OSError, ValueError, json.JSONDecodeError):
        raise PaymentGatewayError("Payment provider request failed.") from None
    return data if isinstance(data, dict) else {}


class MockPaymentGateway:
    """HMAC-signed mock gateway used for local development and tests."""

    name = "mock"

    def new_authority(self) -> str:
        return f"mock-{secrets.token_urlsafe(24)}"

    def payment_url(self, authority: str) -> str:
        base = settings.PAYMENT_PUBLIC_BASE_URL.rstrip("/")
        query = urlencode({"authority": authority})
        return f"{base}/api/payments/mock-checkout?{query}"

    def initiate(self, amount: Decimal) -> InitiatedPayment:
        authority = self.new_authority()
        return InitiatedPayment(
            gateway=self.name,
            authority=authority,
            payment_url=self.payment_url(authority),
        )

    def verify_payment(
        self,
        authority: str,
        amount: Decimal,
    ) -> VerifiedPayment:
        """Confirm a mock payment without exposing a signing secret.

        The browser-facing mock checkout (and the mock callback) drives this
        only in ``PAYMENT_GATEWAY=mock`` mode; the real server-to-server
        verification remains in ``ZarinpalPaymentGateway``.
        """

        if not authority.startswith("mock-"):
            raise PaymentVerificationFailed()
        return VerifiedPayment(
            gateway=self.name,
            status=CALLBACK_SUCCESS,
            reference=f"mock-ref-{secrets.token_hex(8)}",
        )

    def signature(
        self,
        authority: str,
        amount: Decimal,
        status: str,
    ) -> str:
        message = f"{authority}:{_amount_string(amount)}:{status}".encode("utf-8")
        return hmac.new(
            settings.RESERVATION_PAYMENT_SECRET.encode("utf-8"),
            message,
            hashlib.sha256,
        ).hexdigest()

    def verify_signature(
        self,
        authority: str,
        amount: Decimal,
        status: str,
        signature: str,
    ) -> bool:
        if status not in CALLBACK_STATUSES or not signature:
            return False
        expected = self.signature(authority, amount, status)
        return hmac.compare_digest(expected, signature)


class ZarinpalPaymentGateway:
    """Zarinpal REST v4 adapter."""

    name = "zarinpal"

    def __init__(
        self,
        *,
        merchant_id: str,
        callback_url: str,
        request_url: str,
        verify_url: str,
        start_pay_url: str,
        description: str,
        timeout: int = 15,
        transport=None,
    ) -> None:
        self.merchant_id = merchant_id
        self.callback_url = callback_url
        self.request_url = request_url
        self.verify_url = verify_url
        self.start_pay_url = start_pay_url.rstrip("/")
        self.description = description
        self.timeout = timeout
        self._transport = transport or _post_json

    def payment_url(self, authority: str) -> str:
        return f"{self.start_pay_url}/{quote(authority)}"

    def initiate(self, amount: Decimal) -> InitiatedPayment:
        response = self._transport(
            self.request_url,
            {
                "merchant_id": self.merchant_id,
                "amount": _to_irr(amount),
                "callback_url": self.callback_url,
                "description": self.description,
            },
            self.timeout,
        )
        data = response.get("data")
        if not isinstance(data, dict) or data.get("code") != 100:
            raise PaymentGatewayError("Payment provider rejected the request.")
        authority = str(data.get("authority") or "").strip()
        if not authority:
            raise PaymentGatewayError("Payment provider returned no authority.")
        return InitiatedPayment(
            gateway=self.name,
            authority=authority,
            payment_url=self.payment_url(authority),
        )

    def verify_payment(
        self,
        authority: str,
        amount: Decimal,
    ) -> VerifiedPayment:
        response = self._transport(
            self.verify_url,
            {
                "merchant_id": self.merchant_id,
                "amount": _to_irr(amount),
                "authority": authority,
            },
            self.timeout,
        )
        data = response.get("data")
        if not isinstance(data, dict):
            raise PaymentVerificationFailed()
        code = data.get("code")
        if code not in {100, 101}:
            raise PaymentVerificationFailed()
        reference = str(data.get("ref_id") or "").strip()
        if not reference:
            raise PaymentVerificationFailed()
        return VerifiedPayment(
            gateway=self.name,
            status=CALLBACK_SUCCESS,
            reference=reference,
        )


def build_gateway():
    """Create the provider selected by settings."""

    if settings.PAYMENT_GATEWAY == "zarinpal":
        return ZarinpalPaymentGateway(
            merchant_id=settings.ZARINPAL_MERCHANT_ID,
            callback_url=settings.ZARINPAL_CALLBACK_URL,
            request_url=settings.ZARINPAL_REQUEST_URL,
            verify_url=settings.ZARINPAL_VERIFY_URL,
            start_pay_url=settings.ZARINPAL_START_PAY_URL,
            description=settings.ZARINPAL_DESCRIPTION,
            timeout=settings.PAYMENT_HTTP_TIMEOUT_SECONDS,
        )
    return MockPaymentGateway()


gateway = build_gateway()
