"""Reservation, availability, and payment serializers."""

from __future__ import annotations

from datetime import datetime, time, timezone as dt_timezone

from django.conf import settings
from django.utils import timezone as django_timezone
from rest_framework import serializers

from apps.resources.models import Facility

from .gateways import CALLBACK_STATUSES
from .hours import reservation_timezone
from .jalali import format_jalali_date, parse_jalali_date
from .models import Payment, Reservation, ReservationStatus


def _iso_utc(value: datetime) -> str:
    return (
        value.astimezone(dt_timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _payment_for(instance: Reservation) -> Payment | None:
    try:
        return instance.payment
    except Payment.DoesNotExist:
        return None


class ReservationFacilitySerializer(serializers.ModelSerializer):
    """Compact facility summary embedded in reservation responses."""

    price = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        coerce_to_string=False,
        read_only=True,
        help_text="Price per session in Toman.",
    )

    class Meta:
        model = Facility
        fields = ("id", "name", "type", "city", "picture", "price")


class PaymentSerializer(serializers.ModelSerializer):
    """Public payment state. Gateway payloads and secrets are never exposed."""

    amount = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        coerce_to_string=False,
        read_only=True,
        help_text="Amount charged in Toman.",
    )
    createdAt = serializers.DateTimeField(source="created_at", read_only=True)
    paidAt = serializers.DateTimeField(source="paid_at", read_only=True)

    class Meta:
        model = Payment
        fields = (
            "id",
            "gateway",
            "authority",
            "amount",
            "status",
            "reference",
            "createdAt",
            "paidAt",
        )


class ReservationSerializer(serializers.ModelSerializer):
    """Reservation representation with Jalali and local-time helpers."""

    facility = ReservationFacilitySerializer(read_only=True)
    date = serializers.SerializerMethodField()
    gregorianDate = serializers.SerializerMethodField()
    startTime = serializers.SerializerMethodField()
    endTime = serializers.SerializerMethodField()
    startAt = serializers.SerializerMethodField()
    endAt = serializers.SerializerMethodField()
    pricePerSession = serializers.DecimalField(
        source="price_per_session",
        max_digits=12,
        decimal_places=2,
        coerce_to_string=False,
        read_only=True,
        help_text="Price per session in Toman.",
    )
    totalPrice = serializers.DecimalField(
        source="total_price",
        max_digits=12,
        decimal_places=2,
        coerce_to_string=False,
        read_only=True,
        help_text="Total reservation price in Toman.",
    )
    statusDisplay = serializers.CharField(
        source="get_status_display",
        read_only=True,
    )
    paymentStatus = serializers.SerializerMethodField()
    paymentId = serializers.SerializerMethodField()
    canCancel = serializers.SerializerMethodField()
    createdAt = serializers.DateTimeField(source="created_at", read_only=True)
    confirmedAt = serializers.DateTimeField(source="confirmed_at", read_only=True)
    cancelledAt = serializers.DateTimeField(source="cancelled_at", read_only=True)
    cancellationReason = serializers.CharField(
        source="cancellation_reason",
        read_only=True,
    )

    class Meta:
        model = Reservation
        fields = (
            "id",
            "status",
            "statusDisplay",
            "facility",
            "date",
            "gregorianDate",
            "startTime",
            "endTime",
            "startAt",
            "endAt",
            "sessions",
            "players",
            "pricePerSession",
            "totalPrice",
            "paymentStatus",
            "paymentId",
            "canCancel",
            "createdAt",
            "confirmedAt",
            "cancelledAt",
            "cancellationReason",
        )

    def _local_start(self, instance: Reservation) -> datetime:
        return instance.start_at.astimezone(reservation_timezone())

    def _local_end(self, instance: Reservation) -> datetime:
        return instance.end_at.astimezone(reservation_timezone())

    def get_date(self, instance: Reservation) -> str:
        return format_jalali_date(self._local_start(instance).date())

    def get_gregorianDate(self, instance: Reservation) -> str:
        return self._local_start(instance).date().isoformat()

    def get_startTime(self, instance: Reservation) -> str:
        return self._local_start(instance).strftime("%H:%M")

    def get_endTime(self, instance: Reservation) -> str:
        return self._local_end(instance).strftime("%H:%M")

    def get_startAt(self, instance: Reservation) -> str:
        return _iso_utc(instance.start_at)

    def get_endAt(self, instance: Reservation) -> str:
        return _iso_utc(instance.end_at)

    def get_paymentStatus(self, instance: Reservation) -> str | None:
        payment = _payment_for(instance)
        return payment.status if payment else None

    def get_paymentId(self, instance: Reservation) -> str | None:
        payment = _payment_for(instance)
        return str(payment.pk) if payment else None

    def get_canCancel(self, instance: Reservation) -> bool:
        return (
            instance.status
            in {ReservationStatus.PENDING_PAYMENT, ReservationStatus.CONFIRMED}
            and instance.start_at > django_timezone.now()
        )


class ReservationCreateSerializer(serializers.Serializer):
    """Create a consecutive hourly booking on a Jalali date."""

    facility = serializers.PrimaryKeyRelatedField(
        queryset=Facility.objects.all(),
    )
    date = serializers.CharField(
        help_text="Booking date in the Jalali calendar (YYYY-MM-DD).",
    )
    startTime = serializers.RegexField(
        r"^([01]\d|2[0-3]):[0-5]\d$",
        help_text="Local start time in HH:MM (Asia/Tehran by default).",
    )
    sessions = serializers.IntegerField(
        min_value=1,
        max_value=settings.RESERVATION_MAX_SESSIONS,
        help_text="Number of consecutive one-hour sessions.",
    )
    players = serializers.IntegerField(
        min_value=1,
        max_value=settings.RESERVATION_MAX_PLAYERS,
        help_text="Number of players.",
    )

    def validate_date(self, value: str):
        try:
            return parse_jalali_date(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def validate(self, attrs: dict) -> dict:
        hour, minute = (int(part) for part in attrs["startTime"].split(":"))
        attrs["local_start"] = datetime.combine(
            attrs.pop("date"),
            time(hour=hour, minute=minute),
            tzinfo=reservation_timezone(),
        )
        return attrs


class AvailabilityQuerySerializer(serializers.Serializer):
    """Validate availability query parameters."""

    date = serializers.CharField(
        help_text="Booking date in the Jalali calendar (YYYY-MM-DD).",
    )
    sessions = serializers.IntegerField(
        min_value=1,
        max_value=settings.RESERVATION_MAX_SESSIONS,
        default=1,
    )

    def validate_date(self, value: str):
        try:
            return parse_jalali_date(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc


class AvailabilitySlotSerializer(serializers.Serializer):
    start = serializers.CharField()
    end = serializers.CharField()
    startAt = serializers.CharField()
    endAt = serializers.CharField()
    available = serializers.BooleanField()


class AvailabilityFacilitySerializer(serializers.ModelSerializer):
    openingHours = serializers.CharField(source="opening_hours", read_only=True)
    price = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        coerce_to_string=False,
        read_only=True,
        help_text="Price per session in Toman.",
    )

    class Meta:
        model = Facility
        fields = (
            "id",
            "name",
            "type",
            "city",
            "openingHours",
            "price",
            "availability",
        )


class AvailabilityResponseSerializer(serializers.Serializer):
    facility = AvailabilityFacilitySerializer()
    date = serializers.CharField()
    gregorianDate = serializers.CharField()
    timezone = serializers.CharField()
    sessions = serializers.IntegerField()
    durationMinutes = serializers.IntegerField()
    pricePerSession = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        coerce_to_string=False,
        help_text="Price per session in Toman.",
    )
    totalPrice = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        coerce_to_string=False,
        help_text="Total price for the requested sessions in Toman.",
    )
    slots = AvailabilitySlotSerializer(many=True)


class ReservationCreateResponseSerializer(serializers.Serializer):
    reservation = ReservationSerializer()
    payment = PaymentSerializer()
    paymentUrl = serializers.CharField(
        allow_blank=True,
        help_text=(
            "Server-provided payment page URL. The client must open this value "
            "and must not construct payment URLs itself."
        ),
    )


class PaginatedReservationResponseSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.CharField(allow_null=True)
    previous = serializers.CharField(allow_null=True)
    results = ReservationSerializer(many=True)


class PaymentCallbackSerializer(serializers.Serializer):
    authority = serializers.CharField(max_length=128)
    status = serializers.ChoiceField(choices=sorted(CALLBACK_STATUSES))
    amount = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        help_text="Callback-confirmed amount in Toman.",
    )
    signature = serializers.CharField(max_length=128)
    reference = serializers.CharField(
        max_length=128,
        required=False,
        allow_blank=True,
        default="",
    )


class PaymentInitiateSerializer(serializers.Serializer):
    reservationId = serializers.UUIDField()


class PaymentCallbackResponseSerializer(serializers.Serializer):
    payment = PaymentSerializer()
    reservation = ReservationSerializer()
