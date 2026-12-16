"""Reservation booking, expiration, cancellation, and payment services."""

from __future__ import annotations

from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import IntegrityError, OperationalError, transaction
from django.utils import timezone

from apps.resources.models import Facility

from .availability import build_availability
from .gateways import (
    CALLBACK_FAILED,
    CALLBACK_STATUSES,
    CALLBACK_SUCCESS,
    PaymentGatewayError,
    PaymentVerificationFailed,
    gateway,
)
from .hours import is_valid_slot
from .models import (
    Payment,
    PaymentStatus,
    Reservation,
    ReservationSlot,
    ReservationStatus,
)


class ReservationError(Exception):
    """Base class for booking and payment domain errors."""

    code = "reservation_error"
    default_message = "Reservation could not be processed."

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.default_message)


class InvalidBooking(ReservationError):
    code = "invalid_booking"
    default_message = "The requested booking is invalid."


class FacilityUnavailable(ReservationError):
    code = "facility_unavailable"
    default_message = "This facility is not currently bookable."


class SlotUnavailable(ReservationError):
    code = "slot_unavailable"
    default_message = "The requested time slot is no longer available."


class ReservationNotFound(ReservationError):
    code = "not_found"
    default_message = "Reservation not found."


class ReservationNotCancellable(ReservationError):
    code = "reservation_not_cancellable"
    default_message = "This reservation cannot be cancelled."


class PaymentNotFound(ReservationError):
    code = "not_found"
    default_message = "Payment not found."


class InvalidPaymentCallback(ReservationError):
    code = "invalid_payment_callback"
    default_message = "Payment callback could not be verified."


class PaymentAmountMismatch(ReservationError):
    code = "payment_amount_mismatch"
    default_message = "Payment amount does not match the reservation."


class PaymentExpired(ReservationError):
    code = "payment_expired"
    default_message = "The payment window has expired."


class PaymentNotPayable(ReservationError):
    code = "payment_not_payable"
    default_message = "This payment can no longer be completed."


class PaymentGatewayUnavailable(ReservationError):
    code = "payment_gateway_unavailable"
    default_message = "The payment gateway is temporarily unavailable."


class PaymentVerificationUnavailable(ReservationError):
    code = "payment_verification_unavailable"
    default_message = "The payment gateway could not verify this payment."


def _payment_expiry(now: datetime) -> datetime:
    return now + timedelta(minutes=settings.RESERVATION_PAYMENT_TTL_MINUTES)


def _deactivate_slots(reservation: Reservation) -> None:
    ReservationSlot.objects.filter(reservation=reservation).update(is_active=False)


def expire_stale_reservations(
    *,
    now: datetime | None = None,
    facility: Facility | None = None,
) -> int:
    """Expire unpaid holds and release their slots.

    Designed to be safe to call before availability checks, booking creation,
    and payment callbacks, so abandoned payments cannot block slots forever.
    """

    now = now or timezone.now()
    queryset = Reservation.objects.filter(
        status=ReservationStatus.PENDING_PAYMENT,
        expires_at__lte=now,
    )
    if facility is not None:
        queryset = queryset.filter(facility=facility)

    expired = 0
    with transaction.atomic():
        reservations = list(queryset.select_for_update())
        for reservation in reservations:
            Reservation.objects.filter(pk=reservation.pk).update(
                status=ReservationStatus.EXPIRED,
                updated_at=now,
            )
            Payment.objects.filter(
                reservation=reservation,
                status=PaymentStatus.INITIATED,
            ).update(status=PaymentStatus.EXPIRED, updated_at=now)
            _deactivate_slots(reservation)
            expired += 1
    return expired


def complete_past_reservations(*, now: datetime | None = None) -> int:
    """Mark confirmed reservations whose end time has passed as completed."""

    now = now or timezone.now()
    with transaction.atomic():
        reservations = Reservation.objects.filter(
            status=ReservationStatus.CONFIRMED,
            end_at__lte=now,
        )
        count = reservations.count()
        reservations.update(status=ReservationStatus.COMPLETED, updated_at=now)
    return count


def create_reservation(
    *,
    user,
    facility: Facility,
    local_start: datetime,
    sessions: int,
    players: int,
    now: datetime | None = None,
) -> tuple[Reservation, Payment]:
    """Create a pending reservation and initiate payment.

    The facility row is locked on databases that support it, and active hourly
    slots are protected by a conditional unique constraint. Both layers are
    needed: the lock serializes PostgreSQL bookings, while the constraint also
    protects SQLite, where ``select_for_update`` is a no-op.
    """

    now = now or timezone.now()

    if not 1 <= sessions <= settings.RESERVATION_MAX_SESSIONS:
        raise InvalidBooking(
            f"Sessions must be between 1 and {settings.RESERVATION_MAX_SESSIONS}."
        )
    if not 1 <= players <= settings.RESERVATION_MAX_PLAYERS:
        raise InvalidBooking(
            f"Players must be between 1 and {settings.RESERVATION_MAX_PLAYERS}."
        )
    if not getattr(facility, "availability", True):
        raise FacilityUnavailable()
    if not is_valid_slot(facility, local_start, sessions, now=now):
        raise InvalidBooking(
            "Start time must be a future, hourly slot within the facility's "
            "operating hours."
        )

    local_end = local_start + timedelta(hours=sessions)
    start_at = local_start.astimezone(dt_timezone.utc)
    end_at = local_end.astimezone(dt_timezone.utc)
    price = Decimal(facility.price)
    total_price = price * sessions

    try:
        with transaction.atomic():
            locked_facility = Facility.objects.select_for_update().get(
                pk=facility.pk
            )
            expire_stale_reservations(now=now, facility=locked_facility)

            overlapping = ReservationSlot.objects.filter(
                facility=locked_facility,
                is_active=True,
                start_at__gt=start_at - timedelta(hours=1),
                start_at__lt=end_at,
            ).exists()
            if overlapping:
                raise SlotUnavailable()

            reservation = Reservation.objects.create(
                user=user,
                facility=locked_facility,
                start_at=start_at,
                end_at=end_at,
                sessions=sessions,
                players=players,
                price_per_session=price,
                total_price=total_price,
                status=ReservationStatus.PENDING_PAYMENT,
                expires_at=_payment_expiry(now),
            )
            ReservationSlot.objects.bulk_create(
                [
                    ReservationSlot(
                        reservation=reservation,
                        facility=locked_facility,
                        start_at=start_at + timedelta(hours=hour),
                    )
                    for hour in range(sessions)
                ]
            )

            try:
                initiated = gateway.initiate(total_price)
            except PaymentGatewayError as exc:
                raise PaymentGatewayUnavailable() from exc

            payment = Payment.objects.create(
                reservation=reservation,
                gateway=initiated.gateway,
                authority=initiated.authority,
                amount=total_price,
                status=PaymentStatus.INITIATED,
                gateway_payload={"payment_url": initiated.payment_url},
            )
            return reservation, payment
    except IntegrityError as exc:
        raise SlotUnavailable() from exc
    except OperationalError as exc:
        # SQLite can report a database-level lock instead of a unique
        # violation under concurrent writers; both mean the slot could not be
        # secured. Other operational errors must still surface.
        if "locked" not in str(exc).lower():
            raise
        raise SlotUnavailable() from exc


def cancel_reservation(
    *,
    reservation_id,
    actor,
    reason: str = "",
    now: datetime | None = None,
) -> Reservation:
    """Cancel a pending or confirmed reservation before it starts."""

    now = now or timezone.now()
    with transaction.atomic():
        try:
            reservation = (
                Reservation.objects.select_for_update()
                .select_related("payment")
                .get(pk=reservation_id)
            )
        except Reservation.DoesNotExist as exc:
            raise ReservationNotFound() from exc

        if not (actor.is_staff or reservation.user_id == actor.pk):
            raise ReservationNotFound()

        if reservation.status not in {
            ReservationStatus.PENDING_PAYMENT,
            ReservationStatus.CONFIRMED,
        }:
            raise ReservationNotCancellable()
        if reservation.start_at <= now:
            raise ReservationNotCancellable(
                "A reservation cannot be cancelled after it has started."
            )

        Reservation.objects.filter(pk=reservation.pk).update(
            status=ReservationStatus.CANCELLED,
            cancelled_at=now,
            cancelled_by=actor,
            cancellation_reason=reason[:255],
            updated_at=now,
        )
        Payment.objects.filter(
            reservation=reservation,
            status=PaymentStatus.INITIATED,
        ).update(status=PaymentStatus.CANCELLED, updated_at=now)
        _deactivate_slots(reservation)
        reservation.refresh_from_db()
        return reservation


def _parse_callback_amount(value) -> Decimal:
    try:
        return Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise InvalidPaymentCallback("Payment amount is invalid.") from exc


def handle_payment_callback(
    *,
    authority: str,
    status: str,
    amount,
    signature: str = "",
    reference: str = "",
    now: datetime | None = None,
    require_signature: bool = True,
) -> Payment:
    """Verify and apply a gateway callback idempotently.

    For the mock adapter, the HMAC signature, amount, hold expiry, and current
    reservation state are all checked. Real provider callbacks are verified
    server-to-server before this function is called with
    ``require_signature=False``.
    """

    now = now or timezone.now()
    if status not in CALLBACK_STATUSES:
        raise InvalidPaymentCallback("Unknown payment status.")
    callback_amount = _parse_callback_amount(amount)

    expired = False
    with transaction.atomic():
        # Establish a consistent lock order: reservation first, then payment.
        # Cancellation and expiry services also lock the reservation first, so
        # callback and cancellation cannot deadlock each other.
        try:
            payment_ref = Payment.objects.only("id", "reservation_id").get(
                authority=authority
            )
        except Payment.DoesNotExist as exc:
            raise PaymentNotFound() from exc

        try:
            reservation = Reservation.objects.select_for_update().get(
                pk=payment_ref.reservation_id
            )
            payment = Payment.objects.select_for_update().get(pk=payment_ref.pk)
        except (Payment.DoesNotExist, Reservation.DoesNotExist) as exc:
            raise PaymentNotFound() from exc

        if require_signature:
            verify_signature = getattr(gateway, "verify_signature", None)
            if verify_signature is None or not verify_signature(
                authority,
                callback_amount,
                status,
                signature,
            ):
                raise InvalidPaymentCallback()

        if callback_amount != payment.amount:
            raise PaymentAmountMismatch()

        if status == CALLBACK_FAILED:
            if payment.status == PaymentStatus.PAID:
                # A late failure cannot undo a verified payment.
                return payment
            if payment.status in {
                PaymentStatus.FAILED,
                PaymentStatus.CANCELLED,
                PaymentStatus.EXPIRED,
            }:
                return payment
            Payment.objects.filter(pk=payment.pk).update(
                status=PaymentStatus.FAILED,
                reference=reference[:128],
                gateway_payload={
                    **dict(payment.gateway_payload or {}),
                    "callback_status": status,
                },
                updated_at=now,
            )
            if reservation.status == ReservationStatus.PENDING_PAYMENT:
                Reservation.objects.filter(pk=reservation.pk).update(
                    status=ReservationStatus.CANCELLED,
                    cancelled_at=now,
                    cancellation_reason="payment_failed",
                    updated_at=now,
                )
                _deactivate_slots(reservation)
            payment.refresh_from_db()
            return payment

        # Successful callback.
        if payment.status == PaymentStatus.PAID:
            # Already verified. Return the stored state even if the reservation
            # was later cancelled, so gateway retries remain idempotent.
            return payment
        if payment.status != PaymentStatus.INITIATED:
            raise PaymentNotPayable()
        if reservation.status != ReservationStatus.PENDING_PAYMENT:
            raise PaymentNotPayable(
                "The reservation is no longer awaiting payment."
            )
        if reservation.expires_at is not None and reservation.expires_at < now:
            # Commit the expiry even though the callback is rejected. Raising
            # inside the atomic block would roll these writes back.
            Reservation.objects.filter(pk=reservation.pk).update(
                status=ReservationStatus.EXPIRED,
                updated_at=now,
            )
            Payment.objects.filter(pk=payment.pk).update(
                status=PaymentStatus.EXPIRED,
                reference=reference[:128],
                gateway_payload={
                    **dict(payment.gateway_payload or {}),
                    "callback_status": "expired",
                    # A successful provider charge after the hold expired is
                    # captured here for reconciliation/refund by staff.
                    "late_success_reference": reference[:128],
                },
                updated_at=now,
            )
            _deactivate_slots(reservation)
            expired = True
        else:
            Payment.objects.filter(pk=payment.pk).update(
                status=PaymentStatus.PAID,
                paid_at=now,
                reference=reference[:128],
                gateway_payload={
                    **dict(payment.gateway_payload or {}),
                    "callback_status": status,
                },
                updated_at=now,
            )
            Reservation.objects.filter(pk=reservation.pk).update(
                status=ReservationStatus.CONFIRMED,
                confirmed_at=now,
                expires_at=None,
                updated_at=now,
            )
            payment.refresh_from_db()

    if expired:
        raise PaymentExpired()
    return payment


def _record_late_success(payment_id, reference: str) -> None:
    """Keep a provider reference for manual refund after a late charge."""

    if not reference:
        return
    payment = Payment.objects.only("gateway_payload").get(pk=payment_id)
    Payment.objects.filter(pk=payment_id).update(
        reference=reference[:128],
        gateway_payload={
            **dict(payment.gateway_payload or {}),
            "late_success_reference": reference[:128],
        },
        updated_at=timezone.now(),
    )


def handle_provider_callback(
    *,
    authority: str,
    provider_status: str,
    now: datetime | None = None,
) -> Payment:
    """Verify a real-provider browser callback and apply its result.

    The provider's redirect query string is never trusted by itself. Successful
    returns are verified server-to-server first; failed returns cancel the
    pending reservation without confirming it.
    """

    now = now or timezone.now()
    provider_status = (provider_status or "").strip().upper()
    if provider_status not in {"OK", "NOK"}:
        raise InvalidPaymentCallback("Unknown payment provider status.")

    try:
        payment_ref = Payment.objects.only(
            "id",
            "authority",
            "amount",
            "status",
        ).get(authority=authority)
    except Payment.DoesNotExist as exc:
        raise PaymentNotFound() from exc

    if payment_ref.status == PaymentStatus.PAID:
        return payment_ref

    if provider_status == "NOK":
        return handle_payment_callback(
            authority=authority,
            status=CALLBACK_FAILED,
            amount=payment_ref.amount,
            now=now,
            require_signature=False,
        )

    if not hasattr(gateway, "verify_payment"):
        raise PaymentVerificationUnavailable()

    try:
        verified = gateway.verify_payment(authority, payment_ref.amount)
    except PaymentVerificationFailed as exc:
        raise InvalidPaymentCallback(
            "The payment provider did not verify this payment."
        ) from exc
    except PaymentGatewayError as exc:
        raise PaymentVerificationUnavailable() from exc

    if verified.status != CALLBACK_SUCCESS:
        raise InvalidPaymentCallback(
            "The payment provider did not confirm this payment."
        )

    try:
        return handle_payment_callback(
            authority=authority,
            status=CALLBACK_SUCCESS,
            amount=payment_ref.amount,
            reference=verified.reference,
            now=now,
            require_signature=False,
        )
    except (PaymentNotPayable, PaymentExpired):
        _record_late_success(payment_ref.pk, verified.reference)
        raise


def prepare_availability(
    *,
    facility: Facility,
    local_date,
    sessions: int,
    now: datetime | None = None,
):
    """Expire stale holds, then return availability for a local date."""

    now = now or timezone.now()
    expire_stale_reservations(now=now, facility=facility)
    return build_availability(
        facility,
        local_date,
        sessions,
        now=now,
    )


def verify_payment_with_provider(
    payment: Payment,
    *,
    now: datetime | None = None,
) -> Payment:
    """Inquire with a real provider when a browser callback was missed.

    A negative or inconclusive provider response is not treated as a failure;
    it simply leaves the existing payment state unchanged until the provider
    calls back or the hold expires.
    """

    now = now or timezone.now()
    if payment.status != PaymentStatus.INITIATED:
        return payment
    if getattr(gateway, "name", "") == "mock":
        # The mock checkout/callback completes the payment explicitly; a
        # client polling verify must never confirm a mock payment for free.
        return payment
    if not hasattr(gateway, "verify_payment"):
        return payment

    try:
        verified = gateway.verify_payment(payment.authority, payment.amount)
    except PaymentVerificationFailed:
        return payment
    except PaymentGatewayError as exc:
        raise PaymentVerificationUnavailable() from exc

    if verified.status != CALLBACK_SUCCESS:
        return payment

    try:
        return handle_payment_callback(
            authority=payment.authority,
            status=CALLBACK_SUCCESS,
            amount=payment.amount,
            reference=verified.reference,
            now=now,
            require_signature=False,
        )
    except (PaymentExpired, PaymentNotPayable):
        _record_late_success(payment.pk, verified.reference)
        payment.refresh_from_db()
        return payment


def get_payment_session(
    *,
    reservation_id,
    actor,
    now: datetime | None = None,
) -> tuple[Reservation, Payment]:
    """Return the existing payment session for a pending reservation.

    Reservation creation already initiates payment, so this is an idempotent
    retrieval endpoint for clients that need to resume or retry the redirect.
    It never creates a second payment for the same reservation.
    """

    now = now or timezone.now()
    with transaction.atomic():
        try:
            reservation = (
                Reservation.objects.select_for_update()
                .select_related("facility")
                .get(pk=reservation_id)
            )
        except Reservation.DoesNotExist as exc:
            raise ReservationNotFound() from exc

        if not (actor.is_staff or reservation.user_id == actor.pk):
            raise ReservationNotFound()

        expire_stale_reservations(now=now, facility=reservation.facility)
        reservation.refresh_from_db()

        try:
            payment = Payment.objects.get(reservation=reservation)
        except Payment.DoesNotExist as exc:
            raise PaymentNotFound() from exc

        if reservation.status == ReservationStatus.CONFIRMED:
            if payment.status == PaymentStatus.PAID:
                return reservation, payment
            raise PaymentNotPayable()
        if reservation.status != ReservationStatus.PENDING_PAYMENT:
            raise PaymentNotPayable()
        if payment.status != PaymentStatus.INITIATED:
            raise PaymentNotPayable()
        return reservation, payment
