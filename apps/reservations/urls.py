from django.urls import path

from .views import (
    FacilityAvailabilityView,
    MockCheckoutView,
    PaymentCallbackView,
    PaymentDetailView,
    PaymentInitiateView,
    PaymentVerifyView,
    ReservationCancelView,
    ReservationDetailView,
    ReservationListCreateView,
)

app_name = "reservations"

urlpatterns = [
    path(
        "facilities/<uuid:facility_id>/availability",
        FacilityAvailabilityView.as_view(),
        name="facility-availability",
    ),
    path(
        "reservations",
        ReservationListCreateView.as_view(),
        name="reservation-list",
    ),
    path(
        "reservations/<uuid:reservation_id>",
        ReservationDetailView.as_view(),
        name="reservation-detail",
    ),
    path(
        "reservations/<uuid:reservation_id>/cancel",
        ReservationCancelView.as_view(),
        name="reservation-cancel",
    ),
    path(
        "payments/callback",
        PaymentCallbackView.as_view(),
        name="payment-callback",
    ),
    path(
        "payments/mock-checkout",
        MockCheckoutView.as_view(),
        name="payment-mock-checkout",
    ),
    path(
        "payments/initiate",
        PaymentInitiateView.as_view(),
        name="payment-initiate",
    ),
    path(
        "payments/<uuid:payment_id>",
        PaymentDetailView.as_view(),
        name="payment-detail",
    ),
    path(
        "payments/<uuid:payment_id>/verify",
        PaymentVerifyView.as_view(),
        name="payment-verify",
    ),
]
