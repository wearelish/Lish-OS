"""Common reusable schemas shared across multiple features.

These are generic building blocks (pagination, error envelopes, etc.)
that avoid duplication in feature-specific schema files.
"""

from typing import Generic, TypeVar

from pydantic import Field

from app.schemas.base import BaseSchema

T = TypeVar("T")


class PaginationMeta(BaseSchema):
    """Pagination metadata included in paginated list responses."""

    page: int = Field(ge=1, description="Current page number (1-indexed).")
    page_size: int = Field(ge=1, le=500, description="Number of items per page.")
    total: int = Field(ge=0, description="Total number of items across all pages.")

    @property
    def total_pages(self) -> int:
        """Derived total page count."""
        if self.page_size == 0:
            return 0
        return -(-self.total // self.page_size)  # ceiling division


class PaginatedResponse(BaseSchema, Generic[T]):
    """Generic envelope for paginated list endpoints.

    Usage::

        @router.get("/items", response_model=PaginatedResponse[ItemSchema])
        async def list_items(...) -> PaginatedResponse[ItemSchema]:
            ...
    """

    items: list[T]
    pagination: PaginationMeta


class ErrorDetail(BaseSchema):
    """Standard error response body."""

    code: str = Field(description="Machine-readable error code.")
    message: str = Field(description="Human-readable error description.")
    field: str | None = Field(
        default=None,
        description="Field name if the error is field-specific.",
    )


class MessageResponse(BaseSchema):
    """Simple acknowledgement response for write operations."""

    message: str = Field(description="Human-readable result message.")
    success: bool = Field(default=True)
