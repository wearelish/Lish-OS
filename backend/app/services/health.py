"""Health service — orchestrates infrastructure liveness checks.

This service is the single place that decides what "healthy" means for
the application.  It delegates the actual probes to ``HealthRepository``
and assembles the typed response schema.

The API layer (health endpoint) calls this service and never touches the
repository or the database directly.
"""

from app.core.config import get_settings
from app.repositories.health import HealthRepository
from app.schemas.health import HealthResponseSchema, ServiceHealthSchema
from app.services.base import BaseService


class HealthService(BaseService):
    """Assembles a full health report for the application.

    Args:
        repo: A ``HealthRepository`` pre-wired with active DB / Redis clients.
    """

    def __init__(self, repo: HealthRepository) -> None:
        super().__init__()
        self._repo = repo
        self._settings = get_settings()

    async def check(self) -> HealthResponseSchema:
        """Run all infrastructure probes and return a typed health response.

        Probes the database and cache in parallel-friendly sequential calls.
        The overall status is ``"healthy"`` only when every dependency passes;
        otherwise it is ``"degraded"``.

        Returns:
            A fully populated :class:`HealthResponseSchema`.
        """
        db_ok = await self._repo.ping_database()
        cache_ok = await self._repo.ping_cache()

        db_status = "healthy" if db_ok else "unhealthy"
        cache_status = "healthy" if cache_ok else "unhealthy"
        overall = "healthy" if (db_ok and cache_ok) else "degraded"

        response = HealthResponseSchema(
            status=overall,
            version=self._settings.app_version,
            environment=self._settings.app_env,
            services=ServiceHealthSchema(
                database=db_status,
                cache=cache_status,
            ),
        )

        self._logger.info(
            "health check completed",
            status=overall,
            database=db_status,
            cache=cache_status,
        )
        return response
