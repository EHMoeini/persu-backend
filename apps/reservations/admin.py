from django.contrib import admin

from .models import Payment, Reservation, ReservationSlot


class ReservationSlotInline(admin.TabularInline):
    model = ReservationSlot
    extra = 0
    can_delete = False
    readonly_fields = ("id", "facility", "start_at", "is_active")

    def has_add_permission(self, request, obj=None) -> bool:
        return False


@admin.register(Reservation)
class ReservationAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "user",
        "facility",
        "start_at",
        "end_at",
        "sessions",
        "players",
        "total_price",
        "status",
        "created_at",
    )
    list_filter = ("status", "facility")
    search_fields = ("id", "user__phone_e164", "facility__name")
    date_hierarchy = "start_at"
    ordering = ("-created_at",)
    readonly_fields = (
        "id",
        "user",
        "facility",
        "start_at",
        "end_at",
        "sessions",
        "players",
        "price_per_session",
        "total_price",
        "status",
        "expires_at",
        "confirmed_at",
        "cancelled_at",
        "cancelled_by",
        "cancellation_reason",
        "created_at",
        "updated_at",
    )
    inlines = (ReservationSlotInline,)

    def has_add_permission(self, request) -> bool:
        # Reservations must be created through the booking service.
        return False


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = (
        "authority",
        "reservation",
        "gateway",
        "amount",
        "status",
        "paid_at",
        "created_at",
    )
    list_filter = ("status", "gateway")
    search_fields = ("authority", "reference", "reservation__id")
    ordering = ("-created_at",)
    readonly_fields = (
        "id",
        "reservation",
        "gateway",
        "authority",
        "amount",
        "status",
        "reference",
        "gateway_payload",
        "paid_at",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request) -> bool:
        return False
