from __future__ import annotations

from rest_framework import serializers

from apps.accounts.models import User

from .models import Facility


class FacilitySerializer(serializers.ModelSerializer):
    """Public facility shape returned by search."""

    price = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        coerce_to_string=False,
        help_text="Bookable price per session in Toman.",
    )
    rating = serializers.DecimalField(
        max_digits=2,
        decimal_places=1,
        coerce_to_string=False,
    )

    class Meta:
        model = Facility
        fields = (
            "id",
            "name",
            "description",
            "category",
            "type",
            "location",
            "price",
            "picture",
            "rating",
            "availability",
        )


class FacilityDetailSerializer(serializers.ModelSerializer):
    """Full facility details including coordinates, pricing, hours, sports, and amenities."""

    price = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        coerce_to_string=False,
        help_text="Bookable price per session in Toman.",
    )
    price_irr = serializers.IntegerField(
        allow_null=True,
        read_only=True,
        help_text="Original source price in IRR, when available.",
    )
    rating = serializers.DecimalField(
        max_digits=2,
        decimal_places=1,
        coerce_to_string=False,
    )
    sports = serializers.ListField(
        child=serializers.CharField(),
        read_only=True,
        help_text="Sports available at this facility.",
    )
    amenities = serializers.ListField(
        child=serializers.CharField(),
        read_only=True,
        help_text="Amenities available at this facility.",
    )
    images = serializers.SerializerMethodField(
        help_text="Deduplicated gallery URLs derived from the source data.",
    )

    def get_images(self, facility: Facility) -> list[str]:
        return list(
            dict.fromkeys(
                url
                for url in (facility.picture, facility.image_url)
                if url
            )
        )

    class Meta:
        model = Facility
        fields = (
            "id",
            "name",
            "description",
            "category",
            "type",
            "location",
            "price",
            "picture",
            "rating",
            "availability",
            "city",
            "province",
            "district",
            "address",
            "latitude",
            "longitude",
            "phone",
            "price_irr",
            "price_display",
            "rating_count",
            "opening_hours",
            "sports",
            "amenities",
            "images",
            "gender",
            "image_url",
            "source_name",
            "source_url",
        )


class FacilityListResponseSerializer(serializers.Serializer):
    """Paginated facility search envelope."""

    count = serializers.IntegerField()
    next = serializers.CharField(allow_null=True)
    previous = serializers.CharField(allow_null=True)
    results = FacilitySerializer(many=True, read_only=True)


class FacilitySearchQuerySerializer(serializers.Serializer):
    """Validated public facility search filters."""

    q = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=200,
        help_text="Partial search text in Persian or English.",
    )
    city = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=100,
        help_text="Optional city filter.",
    )
    type = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=100,
        help_text="Optional facility type filter.",
    )
    category = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=100,
        help_text="Optional category filter.",
    )
    sport = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=100,
        help_text=(
            "Optional sport-family filter such as football, paddle, "
            "basketball, or pool. Persian names are also accepted."
        ),
    )
    min_rating = serializers.DecimalField(
        required=False,
        max_digits=2,
        decimal_places=1,
        min_value=0,
        max_value=5,
    )
    max_price = serializers.DecimalField(
        required=False,
        max_digits=12,
        decimal_places=2,
        min_value=0,
    )
    available = serializers.BooleanField(
        required=False,
        help_text="When true, only facilities currently marked available.",
    )
    ordering = serializers.ChoiceField(
        required=False,
        choices=(
            "relevance",
            "name",
            "-name",
            "rating",
            "-rating",
            "price",
            "-price",
        ),
        help_text=(
            "Result order. Relevance is the default when q is supplied; "
            "otherwise name is used."
        ),
    )


class ProfileUpdateSerializer(serializers.ModelSerializer):
    """Fields the authenticated user may update."""

    nickName = serializers.CharField(
        source="nick_name",
        required=False,
        allow_blank=True,
        max_length=64,
        help_text="Optional display name; an empty string clears it.",
    )
    avatar = serializers.URLField(
        required=False,
        allow_blank=True,
        max_length=500,
        help_text="Optional avatar URL; an empty string clears it.",
    )

    class Meta:
        model = User
        fields = ("nickName", "avatar")
