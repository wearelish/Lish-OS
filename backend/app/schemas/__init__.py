"""Schemas package — Pydantic models for API request/response validation.

Public API::

    from app.schemas import BaseSchema, TimestampSchema
    from app.schemas import PaginatedResponse, PaginationMeta, MessageResponse
    from app.schemas import HealthResponseSchema, ServiceHealthSchema
"""

from app.schemas.base import BaseSchema, TimestampSchema
from app.schemas.common import (
    ErrorDetail,
    MessageResponse,
    PaginatedResponse,
    PaginationMeta,
)
from app.schemas.health import HealthResponseSchema, ServiceHealthSchema

__all__ = [
    "BaseSchema",
    "TimestampSchema",
    "ErrorDetail",
    "MessageResponse",
    "PaginatedResponse",
    "PaginationMeta",
    "HealthResponseSchema",
    "ServiceHealthSchema",
]
