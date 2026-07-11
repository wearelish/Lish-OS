"""Application lifespan manager.

Manages the full startup and shutdown sequence for the FastAPI application,
including the AI Kernel and all infrastructure connections.

Startup order
-------------
1. Logging (configured in main.py before app creation)
2. Redis connection pool (warmed up)
3. AI Kernel (initialises RuntimeManager, MemoryManager, ToolManager,
               EmployeeRegistry, Orchestrator, and registers Ollama)

Shutdown order (reverse)
------------------------
1. AI Kernel (shuts down all subsystems cleanly)
2. Redis connection pool (closed)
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

    Imports ``kernel`` from ``app.kernel`` here (not at module level) to
    avoid circular imports — ``app.kernel.__init__`` imports from
    ``app.kernel.application`` which imports this module.

    Args:
        app: The FastAPI application instance (injected by FastAPI).
    """
    # Late import breaks the circular dependency:
    # lifespan.py ← application.py ← kernel/__init__.py → kernel.py
    from app.kernel import kernel  # noqa: PLC0415

    settings = get_settings()

    # ── Startup ───────────────────────────────────────────────────────────────
    logger.info(
        "lish os starting",
        app=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
    )

    # 1. Warm up Redis
    await get_redis()
    logger.info("redis connection pool ready")

    # 2. Initialise the AI Kernel
    await kernel.initialize()
    logger.info("ai kernel ready")

    yield  # ── Application serves requests here ──────────────────────────────

    # ── Shutdown ──────────────────────────────────────────────────────────────
    logger.info("lish os shutting down")

    # 1. Shut down the AI Kernel (reverse of startup)
    await kernel.shutdown()
    logger.info("ai kernel stopped")

    # 2. Close Redis
    await close_redis()
    logger.info("shutdown complete")
