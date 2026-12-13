"""Object-level permissions for reservations and payments."""

from __future__ import annotations

from rest_framework.permissions import BasePermission


class IsReservationOwnerOrStaff(BasePermission):
    """Allow the reservation owner or a staff user."""

    message = "You do not have permission to access this reservation."

    def has_object_permission(self, request, view, obj) -> bool:
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and (user.is_staff or obj.user_id == user.pk)
        )


class IsPaymentOwnerOrStaff(BasePermission):
    """Allow the owner of the payment's reservation or a staff user."""

    message = "You do not have permission to access this payment."

    def has_object_permission(self, request, view, obj) -> bool:
        user = request.user
        if not (user and user.is_authenticated):
            return False
        return bool(
            user.is_staff
            or obj.reservation.user_id == user.pk
        )
