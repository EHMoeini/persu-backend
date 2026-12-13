"""Pagination contract tests for the facility list endpoint."""

from __future__ import annotations

import pytest
from django.conf import settings
from rest_framework.settings import api_settings

from apps.common.pagination import DefaultPagination
from apps.resources.models import Facility

pytestmark = pytest.mark.django_db


def create_facilities(count: int, **overrides) -> list[Facility]:
    return [
        Facility.objects.create(name=f"Facility {index:03d}", **overrides)
        for index in range(count)
    ]


def get_page(client, **params):
    return client.get("/api/facilities", params)


def test_global_pagination_class_is_configured():
    assert api_settings.DEFAULT_PAGINATION_CLASS is DefaultPagination


def test_first_page_envelope(api_client):
    create_facilities(5)

    response = get_page(api_client, page_size=2)

    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"count", "next", "previous", "results"}
    assert payload["count"] == 5
    assert payload["previous"] is None
    assert payload["next"] is not None
    assert [item["name"] for item in payload["results"]] == [
        "Facility 000",
        "Facility 001",
    ]


def test_middle_page_has_previous_and_next(api_client):
    create_facilities(5)

    response = get_page(api_client, page=2, page_size=2)

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 5
    assert payload["previous"] is not None
    assert payload["next"] is not None
    assert [item["name"] for item in payload["results"]] == [
        "Facility 002",
        "Facility 003",
    ]


def test_last_page_has_no_next(api_client):
    create_facilities(5)

    response = get_page(api_client, page=3, page_size=2)

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 5
    assert payload["previous"] is not None
    assert payload["next"] is None
    assert [item["name"] for item in payload["results"]] == ["Facility 004"]


def test_out_of_range_page_returns_not_found(api_client):
    create_facilities(3)

    response = get_page(api_client, page=99)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_default_page_size_is_used_without_a_query_parameter(api_client):
    create_facilities(settings.API_PAGE_SIZE + 5)

    response = get_page(api_client)

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == settings.API_PAGE_SIZE + 5
    assert len(payload["results"]) == settings.API_PAGE_SIZE
    assert payload["next"] is not None


def test_custom_page_size_is_honoured(api_client):
    create_facilities(10)

    response = get_page(api_client, page_size=3)

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 10
    assert len(payload["results"]) == 3


def test_page_size_above_maximum_is_capped(api_client):
    create_facilities(settings.API_MAX_PAGE_SIZE + 5)

    response = get_page(api_client, page_size=settings.API_MAX_PAGE_SIZE + 1)

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == settings.API_MAX_PAGE_SIZE + 5
    assert len(payload["results"]) == settings.API_MAX_PAGE_SIZE


def test_ordering_is_stable_across_requests(api_client):
    # Duplicate names force the primary-key tie-breaker to decide the order.
    for _ in range(3):
        Facility.objects.create(name="Same Name")

    first = get_page(api_client, page_size=1)
    second = get_page(api_client, page_size=1)

    assert first.json()["results"] == second.json()["results"]

    seen = []
    for page in (1, 2, 3):
        response = get_page(api_client, page=page, page_size=1)
        assert response.status_code == 200
        seen.extend(item["id"] for item in response.json()["results"])

    assert len(seen) == len(set(seen)) == 3
    assert set(seen) == {
        str(facility_id)
        for facility_id in Facility.objects.values_list("id", flat=True)
    }


def test_filters_apply_before_pagination(api_client):
    create_facilities(3, city="Tehran", type="Swimming Pool")
    Facility.objects.create(name="Other Facility", city="Shiraz", type="Yoga")

    response = get_page(
        api_client,
        city="Tehran",
        type="Swimming",
        page_size=2,
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 3
    assert len(payload["results"]) == 2
    assert {item["name"] for item in payload["results"]} <= {
        "Facility 000",
        "Facility 001",
        "Facility 002",
    }


def test_search_results_are_paginated_after_relevance_ordering(api_client):
    create_facilities(3, description="swimming pool")
    Facility.objects.create(name="Unrelated", description="yoga studio")

    response = get_page(api_client, q="swimming", page_size=2)

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 3
    assert len(payload["results"]) == 2
    assert payload["next"] is not None
