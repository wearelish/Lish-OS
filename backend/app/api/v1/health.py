"""Health check endpoint — /api/v1/health"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import get_redis
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.logging import get_logger

logger = get_logger(__name__)
router = APIRouter()


async def _check_database(db: AsyncSession) -> str:
    try:
        await db.execute(text("SELECT 1"))
        return "healthy"
    except Exception as exc:
        logger.warning("database health check failed", error=str(exc))
        return "unhealthy"


async def _check_cache(redis: Redis) -> str:
    try:
        await redis.ping()
        return "healthy"
    except Exception as exc:
        logger.warning("cache health check failed", error=str(exc))
        return "unhealthy"


@router.get(
    "/health",
    summary="Health check",
    response_description="Current health status of the API and its dependencies",
    tags=["system"],
)
async def health_check(
    db: Annotated[AsyncSession, Depends(get_db)],
    redis: Annotated[Redis, Depends(get_redis)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    """Return the health status of the API and its service dependencies."""

    db_status = await _check_database(db)
    cache_status = await _check_cache(redis)

    overall = (
        "healthy"
        if db_status == "healthy" and cache_status == "healthy"
        else "degraded"
    )

    response: dict[str, Any] = {
        "status": overall,
        "version": settings.app_version,
        "environment": settings.app_env,
        "services": {
            "database": db_status,
            "cache": cache_status,
        },
    }

    logger.info("health check", **response)
    return response
