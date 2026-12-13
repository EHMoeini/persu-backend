"""Helpers shared by reservation API tests."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from decimal import Decimal

from django.utils import timezone

from apps.reservations.gateways import gateway
from apps.reservations.hours import reservation_timezone
from apps.reservations.jalali import format_jalali_date


def future_local_date(days: int = 3):
    return timezone.now().astimezone(reservation_timezone()).date() + timedelta(
        days=days
    )


def past_local_date(days: int = 1):
    return future_local_date(-days)


def booking_payload(
    facility,
    *,
    booking_date=None,
    start: str = "10:00",
    sessions: int = 1,
    players: int = 5,
    **extra,
) -> dict:
    booking_date = booking_date or future_local_date()
    payload = {
        "facility": str(facility.pk),
        "date": format_jalali_date(booking_date),
        "startTime": start,
        "sessions": sessions,
        "players": players,
    }
    payload.update(extra)
    return payload


def local_datetime(booking_date, start: str = "10:00") -> datetime:
    hour, minute = (int(part) for part in start.split(":"))
    return datetime.combine(
        booking_date,
        time(hour=hour, minute=minute),
        tzinfo=reservation_timezone(),
    )


def callback_payload(
    authority: str,
    amount,
    *,
    status: str = "success",
    reference: str = "test-reference",
    signature: str | None = None,
) -> dict:
    amount = Decimal(amount).quantize(Decimal("0.01"))
    if signature is None:
        signature = gateway.signature(authority, amount, status)
    return {
        "authority": authority,
        "status": status,
        "amount": str(amount),
        "signature": signature,
        "reference": reference,
    }
