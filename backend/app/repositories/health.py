"""Health repository — low-level probes for infrastructure dependencies.

This repository is used exclusively by ``HealthService`` to verify
that each backing service is reachable.  It contains no ORM models;
it issues raw SQL/Redis commands to test connectivity.
"""

from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger

logger = get_logger(__name__)


class HealthRepository:
    """Probes database and cache connectivity.

    Args:
        db:    An open async SQLAlchemy session.
        redis: The shared async Redis client.
    """

    def __init__(self, db: AsyncSession, redis: Redis) -> None:
        self._db = db
        self._redis = redis

    async def ping_database(self) -> bool:
        """Execute a lightweight SELECT 1 to verify PostgreSQL is reachable.

        Returns:
            ``True`` if the query succeeds, ``False`` otherwise.
        """
        try:
            await self._db.execute(text("SELECT 1"))
            return True
        except Exception as exc:
            logger.warning("database ping failed", error=str(exc))
            return False

    async def ping_cache(self) -> bool:
        """Send a PING command to verify Redis is reachable.

        Returns:
            ``True`` if Redis responds, ``False`` otherwise.
        """
        try:
            await self._redis.ping()
            return True
        except Exception as exc:
            logger.warning("cache ping failed", error=str(exc))
            return False
