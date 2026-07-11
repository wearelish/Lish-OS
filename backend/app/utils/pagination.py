"""Pagination helpers.

Provides a ``PaginationParams`` dependency and an ``apply_pagination``
helper so every list endpoint uses the same query-parameter conventions
without copy-pasting limit/offset logic.

Usage::

    from app.utils.pagination import PaginationParams, paginate

    @router.get("/items")
    async def list_items(
        pagination: Annotated[PaginationParams, Depends(PaginationParams)],
        db: Annotated[AsyncSession, Depends(get_db)],
    ) -> PaginatedResponse[ItemSchema]:
        items, total = await repo.list_paginated(
            offset=pagination.offset,
            limit=pagination.limit,
        )
        return paginate(items, total, pagination)
"""

from dataclasses import dataclass

from fastapi import Query

from app.schemas.common import PaginatedResponse, PaginationMeta

# Maximum number of items allowed per page (prevents accidental full-table reads)
MAX_PAGE_SIZE: int = 100
DEFAULT_PAGE_SIZE: int = 20


class PaginationParams:
    """FastAPI dependency that parses ``page`` and ``page_size`` query params.

    Attributes:
        page:      1-indexed page number (minimum 1).
        page_size: Items per page (1–MAX_PAGE_SIZE).
        offset:    Derived SQL OFFSET value.
        limit:     Alias for ``page_size`` (SQL LIMIT value).
    """

    def __init__(
        self,
        page: int = Query(default=1, ge=1, description="Page number (1-indexed)."),
        page_size: int = Query(
            default=DEFAULT_PAGE_SIZE,
            ge=1,
            le=MAX_PAGE_SIZE,
            description=f"Items per page (max {MAX_PAGE_SIZE}).",
        ),
    ) -> None:
        self.page = page
        self.page_size = page_size

    @property
    def offset(self) -> int:
        """SQL OFFSET derived from ``page`` and ``page_size``."""
        return (self.page - 1) * self.page_size

    @property
    def limit(self) -> int:
        """SQL LIMIT — alias for ``page_size``."""
        return self.page_size


def paginate(
    items: list,
    total: int,
    params: PaginationParams,
) -> PaginatedResponse:
    """Wrap a list of items and total count in a ``PaginatedResponse`` envelope.

    Args:
        items:  The items for the current page.
        total:  Total number of items across all pages.
        params: The pagination parameters for the current request.

    Returns:
        A ``PaginatedResponse`` with ``items`` and ``pagination`` metadata.
    """
    return PaginatedResponse(
        items=items,
        pagination=PaginationMeta(
            page=params.page,
            page_size=params.page_size,
            total=total,
        ),
    )
