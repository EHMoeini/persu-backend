"""Payment gateway abstraction and the development/test mock adapter.

The repository had no payment provider. ``MockPaymentGateway`` implements the
same boundary a real provider would: create an authority and verify signed
callbacks server-side. Replace this adapter (and remove client-visible signing
helpers) when integrating a real gateway.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from decimal import Decimal
from urllib.parse import quote

from django.conf import settings

CALLBACK_SUCCESS = "success"
CALLBACK_FAILED = "failed"
CALLBACK_STATUSES = {CALLBACK_SUCCESS, CALLBACK_FAILED}


class InvalidPaymentSignature(Exception):
    """Raised when a callback signature cannot be verified."""


@dataclass(frozen=True)
class InitiatedPayment:
    gateway: str
    authority: str
    payment_url: str


def _amount_string(amount: Decimal) -> str:
    return str(Decimal(amount).quantize(Decimal("0.01")))


class MockPaymentGateway:
    """HMAC-signed mock gateway used until a real provider is integrated."""

    name = "mock"

    def new_authority(self) -> str:
        return f"mock-{secrets.token_urlsafe(24)}"

    def payment_url(self, authority: str) -> str:
        base = settings.RESERVATION_PAYMENT_REDIRECT_URL
        separator = "&" if "?" in base else "?"
        return f"{base}{separator}authority={quote(authority)}"

    def initiate(self, amount: Decimal) -> InitiatedPayment:
        authority = self.new_authority()
        return InitiatedPayment(
            gateway=self.name,
            authority=authority,
            payment_url=self.payment_url(authority),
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


gateway = MockPaymentGateway()
