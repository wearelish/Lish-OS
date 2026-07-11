"""Pydantic schemas for the health check endpoint.

Kept here rather than inside the API layer so the service layer can
construct and return typed objects instead of raw dicts.
"""

from typing import Literal

from app.schemas.base import BaseSchema


ServiceStatus = Literal["healthy", "unhealthy", "degraded"]
OverallStatus = Literal["healthy", "degraded", "unhealthy"]


class ServiceHealthSchema(BaseSchema):
    """Health status of a single backing service."""

    database: ServiceStatus
    cache: ServiceStatus


class HealthResponseSchema(BaseSchema):
    """Full health check response returned by GET /api/v1/health."""

    status: OverallStatus
    version: str
    environment: str
    services: ServiceHealthSchema
