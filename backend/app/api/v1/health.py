"""Health check endpoint — GET /api/v1/health

Thin API layer: validates the request, constructs dependencies, delegates
all logic to ``HealthService``, and returns the typed response.

The endpoint is intentionally free of database queries and business rules —
those live in the service and repository layers respectively.
"""

from typing import Annotated

from fastapi import APIRouter, Depends
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import get_redis
from app.core.database import get_db
from app.repositories.health import HealthRepository
from app.schemas.health import HealthResponseSchema
from app.services.health import HealthService

router = APIRouter()


def _get_health_service(
    db: Annotated[AsyncSession, Depends(get_db)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> HealthService:
    """FastAPI dependency that constructs a ``HealthService`` for the request.

    Wires the repository with the injected DB session and Redis client,
    then injects the repository into the service.  This keeps the service
    constructor clean and makes unit-testing trivial (just mock the repo).

    Args:
        db:    The per-request async database session.
        redis: The shared async Redis client.

    Returns:
        A ready-to-use ``HealthService`` instance.
    """
    repo = HealthRepository(db=db, redis=redis)
    return HealthService(repo=repo)


@router.get(
    "/health",
    response_model=HealthResponseSchema,
    summary="Health check",
    response_description="Current health status of the API and its dependencies.",
    tags=["system"],
)
async def health_check(
    service: Annotated[HealthService, Depends(_get_health_service)],
) -> HealthResponseSchema:
    """Return the liveness and readiness status of the Lish OS API.

    Probes PostgreSQL and Redis connectivity and returns a structured
    JSON report.  The overall ``status`` field is:

    - ``"healthy"``  — all dependencies are reachable.
    - ``"degraded"`` — one or more dependencies are unreachable.

    This endpoint is used by:
    - Docker health checks (``HEALTHCHECK`` in the backend Dockerfile).
    - Nginx upstream health monitoring.
    - Monitoring / alerting pipelines.
    """
    return await service.check()
