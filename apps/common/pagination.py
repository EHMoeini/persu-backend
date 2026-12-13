"""Shared DRF pagination configuration.

All collection endpoints should use the same page-number based envelope so the
frontend can rely on ``count``, ``next``, ``previous``, and ``results``. Page
size is client-selectable through ``page_size`` within a server-defined limit.
"""

from __future__ import annotations

from django.conf import settings
from rest_framework.pagination import PageNumberPagination


class DefaultPagination(PageNumberPagination):
    """Project-wide page-number pagination.

    Defaults and limits are configurable through the ``API_PAGE_SIZE`` and
    ``API_MAX_PAGE_SIZE`` Django settings.
    """

    page_size = settings.API_PAGE_SIZE
    page_size_query_param = "page_size"
    max_page_size = settings.API_MAX_PAGE_SIZE
