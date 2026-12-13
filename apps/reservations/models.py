from __future__ import annotations

import uuid

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils.translation import gettext_lazy as _


class ReservationStatus(models.TextChoices):
    PENDING_PAYMENT = "pending_payment", _("Pending payment")
    CONFIRMED = "confirmed", _("Confirmed")
    CANCELLED = "cancelled", _("Cancelled")
    COMPLETED = "completed", _("Completed")
    EXPIRED = "expired", _("Expired")


class PaymentStatus(models.TextChoices):
    INITIATED = "initiated", _("Initiated")
    PAID = "paid", _("Paid")
    FAILED = "failed", _("Failed")
    CANCELLED = "cancelled", _("Cancelled")
    EXPIRED = "expired", _("Expired")


class Reservation(models.Model):
    """A paid or pending booking of an entire facility for hourly sessions."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="reservations",
    )
    facility = models.ForeignKey(
        "resources.Facility",
        on_delete=models.PROTECT,
        related_name="reservations",
    )
    start_at = models.DateTimeField(_("start at"), db_index=True)
    end_at = models.DateTimeField(_("end at"), db_index=True)
    sessions = models.PositiveSmallIntegerField(
        _("sessions"),
        validators=[MinValueValidator(1)],
        help_text=_("Number of consecutive one-hour sessions."),
    )
    players = models.PositiveSmallIntegerField(
        _("players"),
        validators=[MinValueValidator(1)],
    )
    price_per_session = models.DecimalField(
        _("price per session"),
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(0)],
    )
    total_price = models.DecimalField(
        _("total price"),
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(0)],
    )
    status = models.CharField(
        _("status"),
        max_length=20,
        choices=ReservationStatus.choices,
        default=ReservationStatus.PENDING_PAYMENT,
        db_index=True,
    )
    expires_at = models.DateTimeField(
        _("expires at"),
        null=True,
        blank=True,
        help_text=_("Payment hold expiry for pending reservations."),
    )
    confirmed_at = models.DateTimeField(_("confirmed at"), null=True, blank=True)
    cancelled_at = models.DateTimeField(_("cancelled at"), null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    cancellation_reason = models.CharField(
        _("cancellation reason"),
        max_length=255,
        blank=True,
        default="",
    )
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)
    updated_at = models.DateTimeField(_("updated at"), auto_now=True)

    class Meta:
        db_table = "reservations"
        verbose_name = _("reservation")
        verbose_name_plural = _("reservations")
        ordering = ("-created_at",)
        indexes = [
            models.Index(
                fields=("facility", "start_at", "end_at"),
                name="reservation_facility_time_idx",
            ),
            models.Index(
                fields=("user", "status", "start_at"),
                name="reservation_user_status_idx",
            ),
            models.Index(
                fields=("status", "expires_at"),
                name="reservation_status_expiry_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(end_at__gt=models.F("start_at")),
                name="reservation_end_after_start",
            ),
            models.CheckConstraint(
                condition=models.Q(sessions__gte=1),
                name="reservation_sessions_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(players__gte=1),
                name="reservation_players_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(total_price__gte=0),
                name="reservation_total_non_negative",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    total_price=models.F("price_per_session")
                    * models.F("sessions")
                ),
                name="reservation_total_consistent",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.facility_id} {self.start_at:%Y-%m-%d %H:%M} ({self.status})"

    @property
    def is_hold_active(self) -> bool:
        return self.status == ReservationStatus.PENDING_PAYMENT


class ReservationSlot(models.Model):
    """One active hourly slot for a reservation.

    A conditional unique constraint on ``(facility, start_at)`` makes overlapping
    active reservations impossible on both SQLite and PostgreSQL. Cancelling or
    expiring a reservation deactivates its slots so they can be rebooked.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reservation = models.ForeignKey(
        Reservation,
        on_delete=models.CASCADE,
        related_name="slots",
    )
    facility = models.ForeignKey(
        "resources.Facility",
        on_delete=models.CASCADE,
        related_name="+",
    )
    start_at = models.DateTimeField(_("start at"))
    is_active = models.BooleanField(_("active"), default=True)

    class Meta:
        db_table = "reservation_slots"
        verbose_name = _("reservation slot")
        verbose_name_plural = _("reservation slots")
        ordering = ("start_at",)
        indexes = [
            models.Index(
                fields=("facility", "start_at"),
                name="reservation_slot_facility_idx",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=("facility", "start_at"),
                condition=models.Q(is_active=True),
                name="uniq_active_reservation_slot",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.facility_id} {self.start_at:%Y-%m-%d %H:%M}"


class Payment(models.Model):
    """Payment attempt for a reservation.

    Reservation status and payment status are deliberately separate. A
    reservation is confirmed only by the payment service after server-side
    verification of a signed gateway callback.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reservation = models.OneToOneField(
        Reservation,
        on_delete=models.CASCADE,
        related_name="payment",
    )
    gateway = models.CharField(_("gateway"), max_length=32, default="mock")
    authority = models.CharField(_("authority"), max_length=128, unique=True)
    amount = models.DecimalField(
        _("amount"),
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(0)],
    )
    status = models.CharField(
        _("status"),
        max_length=20,
        choices=PaymentStatus.choices,
        default=PaymentStatus.INITIATED,
        db_index=True,
    )
    reference = models.CharField(
        _("gateway reference"),
        max_length=128,
        blank=True,
        default="",
    )
    gateway_payload = models.JSONField(
        _("gateway payload"),
        default=dict,
        blank=True,
    )
    paid_at = models.DateTimeField(_("paid at"), null=True, blank=True)
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)
    updated_at = models.DateTimeField(_("updated at"), auto_now=True)

    class Meta:
        db_table = "payments"
        verbose_name = _("payment")
        verbose_name_plural = _("payments")
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=("status", "created_at"), name="payment_status_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gte=0),
                name="payment_amount_non_negative",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.authority} ({self.status})"
