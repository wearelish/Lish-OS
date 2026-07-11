"""Application lifespan manager.

Handles startup and shutdown events for the FastAPI application.
All resource initialisation (warming connections, etc.) and teardown
(flushing pools, closing clients) lives here — not in main.py.

Usage::

    from app.kernel.lifespan import lifespan
    app = FastAPI(lifespan=lifespan, ...)
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.cache import close_redis, get_redis
from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Async context manager that owns the full application lifecycle.

    Startup
    -------
    - Logs the boot banner with app name, version, and environment.
    - Warms up the Redis connection pool so the first request is not slow.

    Shutdown
    --------
    - Closes the Redis connection pool gracefully.
    - Future: flush pending task queues, close HTTPX client, etc.

    Args:
        app: The FastAPI application instance (injected by FastAPI).
    """
    settings = get_settings()

    # ── Startup ───────────────────────────────────────────────
    logger.info(
        "lish os starting",
        app=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
    )

    # Pre-warm the Redis connection so the pool is ready immediately
    await get_redis()
    logger.info("redis connection pool ready")

    yield  # Application runs here

    # ── Shutdown ──────────────────────────────────────────────
    logger.info("lish os shutting down — closing connections")
    await close_redis()
    logger.info("shutdown complete")
