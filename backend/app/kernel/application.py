"""FastAPI application factory.

Centralises application construction so that tests, CLI tooling, and
production entrypoints all get the same configured instance.

Usage::

    from app.kernel.application import create_app
    app = create_app()

The factory is idempotent — calling it multiple times produces
independent application instances (useful in tests).
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import ORJSONResponse

from app.api.v1.router import router as v1_router
from app.core.config import get_settings
from app.kernel.lifespan import lifespan


def create_app() -> FastAPI:
    """Construct and configure the FastAPI application.

    Steps
    -----
    1. Instantiate ``FastAPI`` with project metadata and lifespan.
    2. Register middleware (CORS, future: rate-limit, tracing).
    3. Mount versioned API routers.
    4. Add a bare root route for liveness probes.

    Returns:
        A fully configured ``FastAPI`` instance ready to be served.
    """
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "**Lish OS** — AI Workforce Operating System API.\n\n"
            "Use the endpoints below to interact with the platform."
        ),
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
        # ORJSONResponse is significantly faster than the default JSONResponse
        default_response_class=ORJSONResponse,
        lifespan=lifespan,
    )

    # ── Middleware ─────────────────────────────────────────────
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── Routers ────────────────────────────────────────────────
    # All API routes are versioned; /api prefix is added here so router
    # files stay prefix-free and are easier to test in isolation.
    app.include_router(v1_router, prefix="/api")

    # ── Root probe ─────────────────────────────────────────────
    @app.get("/", include_in_schema=False, tags=["system"])
    async def root() -> dict[str, str]:
        """Minimal liveness probe — returns app name and docs URL."""
        return {
            "app": settings.app_name,
            "version": settings.app_version,
            "docs": "/api/docs",
        }

    return app
