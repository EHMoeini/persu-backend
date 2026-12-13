"""Availability calculation for facility bookings."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from django.utils import timezone

from .hours import LocalSlot, slot_starts_for_date
from .models import ReservationSlot


@dataclass(frozen=True)
class SlotAvailability:
    slot: LocalSlot
    available: bool


@dataclass(frozen=True)
class AvailabilityResult:
    slots: list[SlotAvailability]
    price_per_session: Decimal
    total_price: Decimal

    @property
    def has_availability(self) -> bool:
        return any(item.available for item in self.slots)


def _blocked_starts(
    facility,
    candidates: list[LocalSlot],
) -> set[datetime]:
    if not candidates:
        return set()

    # A one-hour slot immediately before the first candidate cannot overlap it,
    # but a slot that starts up to one hour earlier can. Include that buffer so
    # non-aligned historical slots are still detected as blocking.
    first_start = candidates[0].start_at - timedelta(hours=1)
    last_end = candidates[-1].end_at
    return set(
        ReservationSlot.objects.filter(
            facility=facility,
            is_active=True,
            start_at__gt=first_start,
            start_at__lt=last_end,
        ).values_list("start_at", flat=True)
    )


def build_availability(
    facility,
    local_date: date,
    sessions: int,
    *,
    now: datetime | None = None,
) -> AvailabilityResult:
    """Calculate N-session block availability for one local date."""

    now = now or timezone.now()
    candidates = slot_starts_for_date(
        facility,
        local_date,
        sessions,
        now=now,
    )
    blocked = _blocked_starts(facility, candidates)
    facility_bookable = bool(getattr(facility, "availability", True))
    price = Decimal(facility.price)

    slots = []
    for candidate in candidates:
        overlaps = any(
            blocked_start < candidate.end_at
            and blocked_start + timedelta(hours=1) > candidate.start_at
            for blocked_start in blocked
        )
        slots.append(
            SlotAvailability(
                slot=candidate,
                available=facility_bookable and not overlaps,
            )
        )

    return AvailabilityResult(
        slots=slots,
        price_per_session=price,
        total_price=price * sessions,
    )
