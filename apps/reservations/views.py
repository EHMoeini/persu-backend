"""Reservation, availability, and payment API views."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from datetime import timezone as dt_timezone
from urllib.parse import urlencode
from uuid import UUID

from django.conf import settings
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.html import escape
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    inline_serializer,
)
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.authentication import BearerAuthentication
from apps.accounts.permissions import IsAuthenticatedUser
from apps.common.exceptions import ApiError
from apps.common.pagination import DefaultPagination
from apps.common.schema import error_response
from apps.resources.models import Facility

from .hours import reservation_timezone
from .jalali import format_jalali_date, parse_jalali_date
from .models import Payment, PaymentStatus, Reservation, ReservationStatus
from .permissions import IsPaymentOwnerOrStaff, IsReservationOwnerOrStaff
from .serializers import (
    AvailabilityFacilitySerializer,
    AvailabilityQuerySerializer,
    AvailabilityResponseSerializer,
    PaginatedReservationResponseSerializer,
    PaymentCallbackResponseSerializer,
    PaymentCallbackSerializer,
    PaymentInitiateSerializer,
    PaymentSerializer,
    ReservationCreateResponseSerializer,
    ReservationCreateSerializer,
    ReservationSerializer,
)
from .services import (
    FacilityUnavailable,
    InvalidBooking,
    InvalidPaymentCallback,
    PaymentAmountMismatch,
    PaymentExpired,
    PaymentGatewayUnavailable,
    PaymentNotFound,
    PaymentNotPayable,
    PaymentVerificationUnavailable,
    ReservationError,
    ReservationNotCancellable,
    ReservationNotFound,
    SlotUnavailable,
    cancel_reservation,
    complete_past_reservations,
    create_reservation,
    expire_stale_reservations,
    get_payment_session,
    handle_payment_callback,
    handle_provider_callback,
    prepare_availability,
    verify_payment_with_provider,
)


def _raise_api_error(exc: ReservationError) -> None:
    status_code = status.HTTP_400_BAD_REQUEST
    if isinstance(exc, (ReservationNotFound, PaymentNotFound)):
        status_code = status.HTTP_404_NOT_FOUND
    elif isinstance(
        exc,
        (SlotUnavailable, FacilityUnavailable, ReservationNotCancellable),
    ):
        status_code = status.HTTP_409_CONFLICT
    elif isinstance(exc, (PaymentExpired, PaymentNotPayable)):
        status_code = status.HTTP_409_CONFLICT
    elif isinstance(
        exc,
        (PaymentGatewayUnavailable, PaymentVerificationUnavailable),
    ):
        status_code = status.HTTP_502_BAD_GATEWAY
    raise ApiError(str(exc), code=exc.code, status_code=status_code)


def _iso_utc(value: datetime) -> str:
    return value.astimezone(dt_timezone.utc).isoformat().replace("+00:00", "Z")


def _payment_url(payment: Payment) -> str:
    """Only expose a redirect while the payment can still be completed."""

    if payment.status != PaymentStatus.INITIATED:
        return ""
    return payment.gateway_payload.get("payment_url", "")


def _payment_result_redirect(payment: Payment) -> str:
    base = settings.RESERVATION_PAYMENT_REDIRECT_URL
    separator = "&" if "?" in base else "?"
    query = urlencode(
        {
            "paymentId": str(payment.pk),
            "reservationId": str(payment.reservation_id),
            "status": payment.status,
        }
    )
    return f"{base}{separator}{query}"


def _provider_callback_redirect(
    *,
    authority: str,
    provider_status: str,
) -> HttpResponseRedirect:
    try:
        payment = handle_provider_callback(
            authority=authority,
            provider_status=provider_status,
        )
    except (PaymentExpired, PaymentNotPayable) as exc:
        # A late browser return should still land on a usable result page.
        payment = Payment.objects.filter(authority=authority).first()
        if payment is None:
            _raise_api_error(exc)
    except ReservationError as exc:
        _raise_api_error(exc)

    payment.refresh_from_db()
    return HttpResponseRedirect(_payment_result_redirect(payment))


class FacilityAvailabilityView(APIView):
    """Public availability for one facility on a Jalali date."""

    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["Facilities"],
        operation_id="facility_availability",
        summary="Get facility availability",
        description=(
            "Returns bookable start times for one facility on a Jalali date. "
            "Each slot is a block of `sessions` consecutive one-hour sessions "
            "inside the facility's opening hours. Slots already taken by a "
            "pending or confirmed reservation are marked `available: false`. "
            "Times are in the reservation timezone (Asia/Tehran by default); "
            "`startAt`/`endAt` are UTC instants. Abandoned payment holds are "
            "expired before availability is calculated. No authentication is "
            "required."
        ),
        parameters=[
            OpenApiParameter(
                name="date",
                type=str,
                location=OpenApiParameter.QUERY,
                required=True,
                description="Jalali date in YYYY-MM-DD format (e.g. 1405-09-22).",
            ),
            OpenApiParameter(
                name="sessions",
                type=int,
                location=OpenApiParameter.QUERY,
                required=False,
                description=(
                    "Number of consecutive one-hour sessions (default 1, "
                    f"max {settings.RESERVATION_MAX_SESSIONS})."
                ),
            ),
        ],
        responses={
            200: OpenApiResponse(
                response=AvailabilityResponseSerializer,
                description="Availability for the requested date.",
            ),
            400: error_response("Invalid Jalali date or session count."),
            404: error_response("Facility not found."),
        },
    )
    def get(self, request, facility_id) -> Response:
        facility = get_object_or_404(Facility, pk=facility_id)
        query = AvailabilityQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        booking_date = query.validated_data["date"]
        sessions = query.validated_data["sessions"]

        result = prepare_availability(
            facility=facility,
            local_date=booking_date,
            sessions=sessions,
        )
        slots = [
            {
                "start": item.slot.start.strftime("%H:%M"),
                "end": item.slot.end.strftime("%H:%M"),
                "startAt": _iso_utc(item.slot.start_at),
                "endAt": _iso_utc(item.slot.end_at),
                "available": item.available,
            }
            for item in result.slots
        ]
        payload = {
            "facility": AvailabilityFacilitySerializer(facility).data,
            "date": format_jalali_date(booking_date),
            "gregorianDate": booking_date.isoformat(),
            "timezone": settings.RESERVATION_TIMEZONE,
            "sessions": sessions,
            "durationMinutes": sessions * 60,
            "pricePerSession": result.price_per_session,
            "totalPrice": result.total_price,
            "slots": slots,
        }
        return Response(AvailabilityResponseSerializer(payload).data)


class ReservationListCreateView(APIView):
    """List the current user's reservations or create a new one."""

    authentication_classes = [BearerAuthentication]
    permission_classes = [IsAuthenticatedUser]
    pagination_class = DefaultPagination

    @extend_schema(
        tags=["Reservations"],
        operation_id="reservations_list",
        summary="List reservations",
        description=(
            "Returns the authenticated user's reservations, newest start time "
            "first, in the standard paginated envelope. Staff users see all "
            "reservations. Optional filters: `status`, `facility`, and `date` "
            "(Jalali YYYY-MM-DD). Pending holds past their payment deadline are "
            "expired before the list is returned."
        ),
        parameters=[
            OpenApiParameter(
                name="status",
                type=str,
                location=OpenApiParameter.QUERY,
                required=False,
                description=(
                    "Filter by reservation status: pending_payment, confirmed, "
                    "cancelled, completed, or expired."
                ),
            ),
            OpenApiParameter(
                name="facility",
                type=str,
                location=OpenApiParameter.QUERY,
                required=False,
                description="Filter by facility UUID.",
            ),
            OpenApiParameter(
                name="date",
                type=str,
                location=OpenApiParameter.QUERY,
                required=False,
                description="Filter by local booking date in Jalali YYYY-MM-DD.",
            ),
            OpenApiParameter(
                name="page",
                type=int,
                location=OpenApiParameter.QUERY,
                required=False,
                description="Page number (1-based).",
            ),
            OpenApiParameter(
                name="page_size",
                type=int,
                location=OpenApiParameter.QUERY,
                required=False,
                description="Results per page (maximum 100).",
            ),
        ],
        responses={
            200: OpenApiResponse(
                response=PaginatedReservationResponseSerializer,
                description="Paginated reservations.",
            ),
            400: error_response("Invalid query filter (`validation_error`)."),
            401: error_response("Authentication required (`unauthorized`)."),
        },
    )
    def get(self, request) -> Response:
        complete_past_reservations()
        expire_stale_reservations()

        queryset = Reservation.objects.select_related("facility", "payment")
        if not request.user.is_staff:
            queryset = queryset.filter(user=request.user)

        status_filter = (request.query_params.get("status") or "").strip()
        if status_filter:
            if status_filter not in ReservationStatus.values:
                raise ApiError(
                    "Invalid reservation status filter.",
                    code="validation_error",
                    status_code=status.HTTP_400_BAD_REQUEST,
                )
            queryset = queryset.filter(status=status_filter)

        facility_filter = (request.query_params.get("facility") or "").strip()
        if facility_filter:
            try:
                facility_id = UUID(facility_filter)
            except ValueError as exc:
                raise ApiError(
                    "Facility filter must be a UUID.",
                    code="validation_error",
                    status_code=status.HTTP_400_BAD_REQUEST,
                ) from exc
            queryset = queryset.filter(facility_id=facility_id)

        date_filter = (request.query_params.get("date") or "").strip()
        if date_filter:
            try:
                local_date = parse_jalali_date(date_filter)
            except ValueError as exc:
                raise ApiError(
                    str(exc),
                    code="validation_error",
                    status_code=status.HTTP_400_BAD_REQUEST,
                ) from exc
            tz = reservation_timezone()
            start = datetime.combine(local_date, time.min, tzinfo=tz)
            end = start + timedelta(days=1)
            queryset = queryset.filter(
                start_at__gte=start.astimezone(dt_timezone.utc),
                start_at__lt=end.astimezone(dt_timezone.utc),
            )

        queryset = queryset.order_by("-start_at", "id")
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = ReservationSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    @extend_schema(
        tags=["Reservations"],
        operation_id="reservations_create",
        summary="Create a reservation",
        description=(
            "Creates a pending reservation for the whole facility and initiates "
            "payment. `date` is Jalali, `startTime` is local (Asia/Tehran by "
            "default), and `sessions` is the number of consecutive one-hour "
            "blocks. The backend validates opening hours, the future start "
            "time, availability, player count, and price; the client cannot "
            "submit a price. Payment must be verified through the signed "
            "callback before the reservation is confirmed."
        ),
        request=ReservationCreateSerializer,
        responses={
            201: OpenApiResponse(
                response=ReservationCreateResponseSerializer,
                description="Pending reservation and initiated payment.",
            ),
            400: error_response(
                "Invalid date, time, players, sessions, or field "
                "(`invalid_booking` / `validation_error`)."
            ),
            401: error_response("Authentication required (`unauthorized`)."),
            409: error_response(
                "Facility unavailable or slot already taken "
                "(`facility_unavailable` / `slot_unavailable`)."
            ),
            502: error_response(
                "The payment gateway is unavailable "
                "(`payment_gateway_unavailable`)."
            ),
        },
    )
    def post(self, request) -> Response:
        serializer = ReservationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            reservation, payment = create_reservation(
                user=request.user,
                facility=serializer.validated_data["facility"],
                local_start=serializer.validated_data["local_start"],
                sessions=serializer.validated_data["sessions"],
                players=serializer.validated_data["players"],
            )
        except ReservationError as exc:
            _raise_api_error(exc)

        payload = {
            "reservation": reservation,
            "payment": payment,
            "paymentUrl": _payment_url(payment),
        }
        return Response(
            ReservationCreateResponseSerializer(payload).data,
            status=status.HTTP_201_CREATED,
        )


class ReservationDetailView(APIView):
    """Retrieve one reservation owned by the user (or any, for staff)."""

    authentication_classes = [BearerAuthentication]
    permission_classes = [IsAuthenticatedUser, IsReservationOwnerOrStaff]

    def _get_reservation(self, reservation_id) -> Reservation:
        reservation = get_object_or_404(
            Reservation.objects.select_related("facility", "payment"),
            pk=reservation_id,
        )
        self.check_object_permissions(self.request, reservation)
        return reservation

    @extend_schema(
        tags=["Reservations"],
        operation_id="reservations_retrieve",
        summary="Get reservation details",
        description=(
            "Returns one reservation. Owners and staff only. Times include "
            "Jalali date, local `startTime`/`endTime`, and UTC "
            "`startAt`/`endAt`."
        ),
        responses={
            200: OpenApiResponse(
                response=ReservationSerializer,
                description="Reservation details.",
            ),
            401: error_response("Authentication required (`unauthorized`)."),
            403: error_response("Not the owner or staff (`forbidden`)."),
            404: error_response("Reservation not found."),
        },
    )
    def get(self, request, reservation_id) -> Response:
        expire_stale_reservations()
        reservation = self._get_reservation(reservation_id)
        reservation.refresh_from_db()
        return Response(ReservationSerializer(reservation).data)


class ReservationCancelView(APIView):
    """Cancel a reservation before it starts."""

    authentication_classes = [BearerAuthentication]
    permission_classes = [IsAuthenticatedUser, IsReservationOwnerOrStaff]

    @extend_schema(
        tags=["Reservations"],
        operation_id="reservations_cancel",
        summary="Cancel a reservation",
        description=(
            "Cancels a pending or confirmed reservation before its start time "
            "and releases its slots. Owners and staff only. The mock payment "
            "adapter does not process refunds; a paid reservation remains paid "
            "after cancellation."
        ),
        request=None,
        responses={
            200: OpenApiResponse(
                response=ReservationSerializer,
                description="Cancelled reservation.",
            ),
            401: error_response("Authentication required (`unauthorized`)."),
            403: error_response("Not the owner or staff (`forbidden`)."),
            404: error_response("Reservation not found."),
            409: error_response(
                "Reservation already started or is not cancellable "
                "(`reservation_not_cancellable`)."
            ),
        },
    )
    def post(self, request, reservation_id) -> Response:
        reservation = get_object_or_404(Reservation, pk=reservation_id)
        self.check_object_permissions(request, reservation)
        try:
            reservation = cancel_reservation(
                reservation_id=reservation.pk,
                actor=request.user,
            )
        except ReservationError as exc:
            _raise_api_error(exc)
        return Response(ReservationSerializer(reservation).data)


class MockCheckoutView(APIView):
    """Backend-hosted checkout page for the local/test mock gateway."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "payment_callback"

    def _ensure_mock_gateway(self) -> None:
        if settings.PAYMENT_GATEWAY != "mock":
            raise ApiError(
                "Mock payment checkout is not available.",
                code="not_found",
                status_code=status.HTTP_404_NOT_FOUND,
            )

    def _get_payment(self, authority: str) -> Payment:
        if not authority:
            raise ApiError(
                "Payment authority is required.",
                code="validation_error",
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        try:
            return Payment.objects.select_related("reservation").get(
                authority=authority
            )
        except Payment.DoesNotExist as exc:
            raise ApiError(
                "Payment not found.",
                code="not_found",
                status_code=status.HTTP_404_NOT_FOUND,
            ) from exc

    @extend_schema(
        tags=["Payments"],
        operation_id="payments_mock_checkout_retrieve",
        summary="Mock payment checkout page",
        description=(
            "Available only when `PAYMENT_GATEWAY=mock`. Renders a backend-hosted "
            "page with explicit Pay and Cancel buttons, so the browser can "
            "complete a mock payment without frontend signing or knowledge of "
            "`RESERVATION_PAYMENT_SECRET`."
        ),
        parameters=[
            OpenApiParameter(
                name="authority",
                type=str,
                location=OpenApiParameter.QUERY,
                required=True,
                description="Mock payment authority returned by reservation creation.",
            ),
        ],
        responses={
            200: OpenApiResponse(description="HTML mock checkout page."),
            302: OpenApiResponse(
                description="Already paid/failed payment redirects to the frontend result page."
            ),
            400: error_response("Missing payment authority."),
            404: error_response("Mock checkout disabled or payment not found."),
        },
    )
    def get(self, request) -> HttpResponse:
        self._ensure_mock_gateway()
        authority = (request.query_params.get("authority") or "").strip()
        payment = self._get_payment(authority)

        if payment.status != PaymentStatus.INITIATED:
            return HttpResponseRedirect(_payment_result_redirect(payment))

        action = escape(request.path)
        authority_html = escape(payment.authority)
        amount = escape(payment.amount)
        reservation_id = escape(str(payment.reservation_id))
        html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Persu mock payment</title>
  <style>
    body {{ font-family: system-ui, sans-serif; background: #f4f1ea; color: #17211b; margin: 0; }}
    main {{ max-width: 32rem; margin: 3rem auto; padding: 2rem; background: #fff; border: 1px solid #d9d3c7; border-radius: 12px; }}
    h1 {{ margin-top: 0; }}
    .meta {{ background: #f7f5ef; padding: 1rem; border-radius: 8px; overflow-wrap: anywhere; }}
    .actions {{ display: flex; gap: 0.75rem; margin-top: 1.5rem; flex-wrap: wrap; }}
    button {{ border: 0; border-radius: 8px; padding: 0.8rem 1.2rem; font: inherit; cursor: pointer; }}
    .pay {{ background: #176b4d; color: #fff; }}
    .cancel {{ background: #ece7dc; color: #17211b; }}
  </style>
</head>
<body>
  <main>
    <h1>Mock payment</h1>
    <p>This is the local mock gateway. No real money will be charged.</p>
    <div class="meta">
      <div><strong>Reservation:</strong> {reservation_id}</div>
      <div><strong>Authority:</strong> {authority_html}</div>
      <div><strong>Amount:</strong> {amount} Toman</div>
    </div>
    <div class="actions">
      <form method="post" action="{action}">
        <input type="hidden" name="authority" value="{authority_html}">
        <input type="hidden" name="result" value="success">
        <button class="pay" type="submit">Pay now</button>
      </form>
      <form method="post" action="{action}">
        <input type="hidden" name="authority" value="{authority_html}">
        <input type="hidden" name="result" value="failed">
        <button class="cancel" type="submit">Cancel payment</button>
      </form>
    </div>
  </main>
</body>
</html>
"""
        return HttpResponse(html, content_type="text/html; charset=utf-8")

    @extend_schema(
        tags=["Payments"],
        operation_id="payments_mock_checkout_complete",
        summary="Complete or cancel a mock payment",
        description=(
            "Available only when `PAYMENT_GATEWAY=mock`. Applies a browser "
            "success/failure choice server-side and redirects to the frontend "
            "result page with `paymentId`, `reservationId`, and `status`."
        ),
        request=inline_serializer(
            name="MockCheckoutRequest",
            fields={
                "authority": serializers.CharField(),
                "result": serializers.ChoiceField(
                    choices=["success", "failed", "cancel"]
                ),
            },
        ),
        responses={
            302: OpenApiResponse(
                description="Redirect to the frontend payment result page."
            ),
            400: error_response("Invalid mock checkout parameters."),
            404: error_response("Mock checkout disabled or payment not found."),
        },
    )
    def post(self, request) -> HttpResponseRedirect:
        self._ensure_mock_gateway()
        authority = str(request.data.get("authority") or "").strip()
        result = str(request.data.get("result") or "").strip().lower()
        if not authority or result not in {"success", "failed", "cancel"}:
            raise ApiError(
                "Mock payment parameters are invalid.",
                code="validation_error",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        provider_status = "OK" if result == "success" else "NOK"
        return _provider_callback_redirect(
            authority=authority,
            provider_status=provider_status,
        )


class PaymentCallbackView(APIView):
    """Public payment callback for the mock and real gateway adapters."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "payment_callback"

    @extend_schema(
        tags=["Payments"],
        operation_id="payments_callback_get",
        summary="Payment provider browser callback",
        description=(
            "Receives the provider's browser redirect (`Authority` and "
            "`Status=OK|NOK`), verifies successful payments server-to-server, "
            "applies the result idempotently, and redirects to the frontend "
            "payment result URL with the server-side payment id and status. "
            "Query-string status alone is never trusted."
        ),
        parameters=[
            OpenApiParameter(
                name="Authority",
                type=str,
                location=OpenApiParameter.QUERY,
                required=True,
                description="Provider authority for the payment.",
            ),
            OpenApiParameter(
                name="Status",
                type=str,
                location=OpenApiParameter.QUERY,
                required=True,
                description="Provider browser result: `OK` or `NOK`.",
            ),
        ],
        request=None,
        responses={
            302: OpenApiResponse(
                description="Redirect to the frontend payment result page.",
            ),
            400: error_response(
                "Invalid callback parameters or unverified payment "
                "(`invalid_payment_callback`)."
            ),
            404: error_response("Payment not found."),
            502: error_response(
                "The provider could not verify the payment "
                "(`payment_gateway_unavailable` / "
                "`payment_verification_unavailable`)."
            ),
        },
    )
    def get(self, request) -> Response:
        authority = (
            request.query_params.get("Authority")
            or request.query_params.get("authority")
            or ""
        ).strip()
        provider_status = (
            request.query_params.get("Status")
            or request.query_params.get("status")
            or ""
        ).strip().upper()

        if not authority or provider_status not in {"OK", "NOK"}:
            raise ApiError(
                "Payment callback parameters are invalid.",
                code="validation_error",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        return _provider_callback_redirect(
            authority=authority,
            provider_status=provider_status,
        )

    @extend_schema(
        tags=["Payments"],
        operation_id="payments_callback",
        summary="Payment gateway callback (mock JSON)",
        description=(
            "Receives a signed mock-gateway JSON callback. The backend verifies "
            "the HMAC signature and amount, checks the hold expiry, and only "
            "then confirms the reservation. Repeated successful callbacks are "
            "idempotent. This route is public because the gateway calls it, "
            "but a valid signature is required. Real providers use the GET "
            "browser callback and server-to-server verification instead."
        ),
        request=PaymentCallbackSerializer,
        responses={
            200: OpenApiResponse(
                response=PaymentCallbackResponseSerializer,
                description="Verified payment state.",
            ),
            400: error_response(
                "Invalid signature, amount, or callback payload "
                "(`invalid_payment_callback` / `payment_amount_mismatch`)."
            ),
            404: error_response("Payment not found."),
            409: error_response(
                "Payment expired or reservation no longer payable "
                "(`payment_expired` / `payment_not_payable`)."
            ),
            502: error_response(
                "The payment provider is unavailable "
                "(`payment_gateway_unavailable`)."
            ),
        },
    )
    def post(self, request) -> Response:
        serializer = PaymentCallbackSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            payment = handle_payment_callback(
                authority=serializer.validated_data["authority"],
                status=serializer.validated_data["status"],
                amount=serializer.validated_data["amount"],
                signature=serializer.validated_data["signature"],
                reference=serializer.validated_data.get("reference", ""),
            )
        except ReservationError as exc:
            _raise_api_error(exc)

        payment.refresh_from_db()
        reservation = get_object_or_404(
            Reservation.objects.select_related("facility", "payment"),
            pk=payment.reservation_id,
        )
        payload = {"payment": payment, "reservation": reservation}
        return Response(PaymentCallbackResponseSerializer(payload).data)


class PaymentInitiateView(APIView):
    """Idempotently return the payment session for a pending reservation."""

    authentication_classes = [BearerAuthentication]
    permission_classes = [IsAuthenticatedUser, IsReservationOwnerOrStaff]

    @extend_schema(
        tags=["Payments"],
        summary="Initiate or resume payment",
        description=(
            "Reservation creation already initiates payment. This endpoint "
            "returns the existing payment authority and redirect URL for a "
            "pending reservation so the client can resume an abandoned "
            "redirect. It never creates a second payment and never confirms a "
            "reservation. Owners and staff only."
        ),
        request=PaymentInitiateSerializer,
        responses={
            200: OpenApiResponse(
                response=ReservationCreateResponseSerializer,
                description="Existing pending payment session.",
            ),
            400: error_response("Invalid reservation id (`validation_error`)."),
            401: error_response("Authentication required (`unauthorized`)."),
            403: error_response("Not the owner or staff (`forbidden`)."),
            404: error_response("Reservation or payment not found."),
            409: error_response(
                "Payment is no longer payable (`payment_not_payable`)."
            ),
        },
    )
    def post(self, request) -> Response:
        serializer = PaymentInitiateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reservation_id = serializer.validated_data["reservationId"]
        reservation = get_object_or_404(Reservation, pk=reservation_id)
        self.check_object_permissions(request, reservation)
        try:
            reservation, payment = get_payment_session(
                reservation_id=reservation_id,
                actor=request.user,
            )
        except ReservationError as exc:
            _raise_api_error(exc)

        payload = {
            "reservation": reservation,
            "payment": payment,
            "paymentUrl": _payment_url(payment),
        }
        return Response(ReservationCreateResponseSerializer(payload).data)


class PaymentDetailView(APIView):
    """Retrieve payment status for the reservation owner or staff."""

    authentication_classes = [BearerAuthentication]
    permission_classes = [IsAuthenticatedUser, IsPaymentOwnerOrStaff]

    def _get_payment(self, payment_id) -> Payment:
        payment = get_object_or_404(
            Payment.objects.select_related(
                "reservation",
                "reservation__facility",
            ),
            pk=payment_id,
        )
        self.check_object_permissions(self.request, payment)
        return payment

    @extend_schema(
        tags=["Payments"],
        operation_id="payments_retrieve",
        summary="Get payment status",
        description=(
            "Returns payment status for the reservation owner or staff. This "
            "endpoint is read-only; confirmation happens through a verified "
            "provider callback or server-side provider inquiry."
        ),
        responses={
            200: OpenApiResponse(
                response=PaymentSerializer,
                description="Payment state.",
            ),
            401: error_response("Authentication required (`unauthorized`)."),
            403: error_response("Not the owner or staff (`forbidden`)."),
            404: error_response("Payment not found."),
        },
    )
    def get(self, request, payment_id) -> Response:
        payment = self._get_payment(payment_id)
        return Response(PaymentSerializer(payment).data)


class PaymentVerifyView(APIView):
    """Report server-side verification state (callback remains authoritative)."""

    authentication_classes = [BearerAuthentication]
    permission_classes = [IsAuthenticatedUser, IsPaymentOwnerOrStaff]

    @extend_schema(
        tags=["Payments"],
        operation_id="payments_verify",
        summary="Verify payment status",
        description=(
            "Expires the hold if its deadline passed and returns the current "
            "server-side payment and reservation state. When a real provider "
            "is configured, this endpoint also performs a server-to-server "
            "inquiry to recover a missed success callback; a status query "
            "from the browser alone never confirms a payment."
        ),
        request=None,
        responses={
            200: OpenApiResponse(
                response=PaymentCallbackResponseSerializer,
                description="Current payment and reservation state.",
            ),
            401: error_response("Authentication required (`unauthorized`)."),
            403: error_response("Not the owner or staff (`forbidden`)."),
            404: error_response("Payment not found."),
            502: error_response(
                "The payment provider inquiry failed "
                "(`payment_verification_unavailable`)."
            ),
        },
    )
    def post(self, request, payment_id) -> Response:
        payment = get_object_or_404(
            Payment.objects.select_related("reservation"),
            pk=payment_id,
        )
        self.check_object_permissions(request, payment)
        expire_stale_reservations(facility=payment.reservation.facility_id)
        payment.refresh_from_db()
        try:
            payment = verify_payment_with_provider(payment)
        except ReservationError as exc:
            _raise_api_error(exc)
        reservation = get_object_or_404(
            Reservation.objects.select_related("facility", "payment"),
            pk=payment.reservation_id,
        )
        payload = {"payment": payment, "reservation": reservation}
        return Response(PaymentCallbackResponseSerializer(payload).data)
