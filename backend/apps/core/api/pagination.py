"""Paginação: `?page=1&page_size=25` (máx. 100) — API_SPECIFICATION.md §1.4."""
from rest_framework.pagination import PageNumberPagination


class StandardPagination(PageNumberPagination):
    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100
