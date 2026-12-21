"""Helpers shared by every module's api.py."""

from math import ceil
from typing import Callable

DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 100


def paginate(queryset, page: int = 1, size: int = DEFAULT_PAGE_SIZE, serialize: Callable | None = None) -> dict:
    """Standard list envelope: {"items", "count", "page", "pages"}.

    `serialize(obj)` turns each object into a dict (or schema instance). If
    omitted the objects are returned as-is (ninja will serialize them with the
    response schema).
    """
    size = max(1, min(int(size or DEFAULT_PAGE_SIZE), MAX_PAGE_SIZE))
    count = queryset.count()
    pages = max(1, ceil(count / size))
    page = max(1, min(int(page or 1), pages))
    start = (page - 1) * size
    items = list(queryset[start : start + size])
    if serialize:
        items = [serialize(obj) for obj in items]
    return {"items": items, "count": count, "page": page, "pages": pages}
