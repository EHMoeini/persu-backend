from __future__ import annotations

from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.authentication import BearerAuthentication
from apps.accounts.permissions import IsAuthenticatedUser
from apps.accounts.schema import UserResponseSerializer
from apps.accounts.serializers import UserSerializer
from apps.common.pagination import DefaultPagination
from apps.common.schema import error_response

from .models import Facility
from .search import search_facilities
from .serializers import (
    FacilityDetailSerializer,
    FacilityListResponseSerializer,
    FacilitySerializer,
    ProfileUpdateSerializer,
)


class FacilityListView(APIView):
    """Public facility search endpoint."""

    authentication_classes = []
    permission_classes = [AllowAny]
    pagination_class = DefaultPagination

    @extend_schema(
        tags=["Facilities"],
        summary="Search facilities",
        description=(
            "Searches facility name, description, category, type, and location "
            "in Persian or English. Matches are partial, case-insensitive, and "
            "tolerant of Persian/Arabic character variants (`ي`/`ی`, `ك`/`ک`), "
            "extra spaces, and ZWNJ, and small spelling variations. Related "
            "terms are recognized, so `شنا` finds pools and `فوتبال` finds "
            "artificial turf. Results are ordered by relevance. Each result "
            "includes its price, picture, rating, and availability. "
            "A missing or blank `q` returns every facility. Results are "
            "paginated; use `page` and `page_size` to navigate. No "
            "authentication is required."
        ),
        parameters=[
            OpenApiParameter(
                name="q",
                type=str,
                location=OpenApiParameter.QUERY,
                required=False,
                description="Partial, case-insensitive search text.",
            ),
            OpenApiParameter(
                name="city",
                type=str,
                location=OpenApiParameter.QUERY,
                required=False,
                description="Optional exact city filter (e.g. تهران).",
            ),
            OpenApiParameter(
                name="type",
                type=str,
                location=OpenApiParameter.QUERY,
                required=False,
                description="Optional facility type filter (e.g. فوتسال, استخر).",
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
                response=FacilityListResponseSerializer,
                description="Matching facilities.",
            ),
            500: error_response("Unhandled server error (`internal_error`)."),
        },
    )
    def get(self, request) -> Response:
        query = (request.query_params.get("q") or "").strip()
        city = (request.query_params.get("city") or "").strip()
        fac_type = (request.query_params.get("type") or "").strip()

        qs = Facility.objects.all()
        if city:
            qs = qs.filter(city__icontains=city)
        if fac_type:
            qs = qs.filter(type__icontains=fac_type)

        if query:
            facilities = search_facilities(qs, query)
        else:
            # Explicit tie-breaker keeps pages stable when names repeat.
            facilities = qs.order_by("name", "id")

        paginator = self.pagination_class()
        page = paginator.paginate_queryset(facilities, request, view=self)
        serializer = FacilitySerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class FacilityDetailView(APIView):
    """Public facility detail endpoint."""

    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["Facilities"],
        summary="Get facility details",
        description="Returns full metadata for a single sports facility.",
        responses={
            200: OpenApiResponse(
                response=FacilityDetailSerializer,
                description="Facility details.",
            ),
            404: error_response("Facility not found."),
        },
    )
    def get(self, request, facility_id) -> Response:
        facility = get_object_or_404(Facility, pk=facility_id)
        return Response(FacilityDetailSerializer(facility).data)


class MeView(APIView):
    """Authenticated profile endpoints."""

    authentication_classes = [BearerAuthentication]
    permission_classes = [IsAuthenticatedUser]

    @extend_schema(
        tags=["Profile"],
        summary="Get the authenticated user's profile",
        description=(
            "Returns the public user payload identified by the Bearer access "
            "token. Requires an active authenticated user. Optional `nickName` "
            "and `avatar` fields are omitted when empty."
        ),
        responses={
            200: OpenApiResponse(
                response=UserResponseSerializer,
                description="Authenticated user's profile.",
            ),
            401: error_response(
                "Missing, invalid, expired, or inactive-user access token "
                "(`unauthorized`)."
            ),
            500: error_response("Unhandled server error (`internal_error`)."),
        },
    )
    def get(self, request) -> Response:
        return Response({"user": UserSerializer(request.user).data})

    @extend_schema(
        tags=["Profile"],
        summary="Update the authenticated user's profile",
        description=(
            "Partially updates `nickName` and/or `avatar` and returns the "
            "updated public user payload. Both fields are optional; an empty "
            "string clears a field, and `{}` is a valid no-op. Identity, phone, "
            "password, and unknown fields are ignored."
        ),
        request=ProfileUpdateSerializer,
        responses={
            200: OpenApiResponse(
                response=UserResponseSerializer,
                description="Updated authenticated user's profile.",
            ),
            400: error_response(
                "Invalid profile fields, such as a malformed avatar URL "
                "(`validation_error`)."
            ),
            401: error_response(
                "Missing, invalid, expired, or inactive-user access token "
                "(`unauthorized`)."
            ),
            415: error_response(
                "Unsupported request media type (`unsupported_media_type`)."
            ),
            500: error_response("Unhandled server error (`internal_error`)."),
        },
    )
    def patch(self, request) -> Response:
        serializer = ProfileUpdateSerializer(
            request.user,
            data=request.data,
            partial=True,
        )
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response({"user": UserSerializer(user).data})
