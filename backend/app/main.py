"""Lish OS — FastAPI application entry point."""

from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import ORJSONResponse

from app.api.v1.router import router as v1_router
from app.core.cache import close_redis, get_redis
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger

# ── Bootstrap ──────────────────────────────────────────────────
configure_logging()
settings = get_settings()
logger = get_logger(__name__)


# ── Lifespan ───────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Manage startup and shutdown events."""
    logger.info(
        "starting up",
        app=settings.app_name,
        version=settings.app_version,
        env=settings.app_env,
    )

    # Warm up the Redis connection
    await get_redis()

    yield

    logger.info("shutting down")
    await close_redis()


# ── Application ────────────────────────────────────────────────
app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="AI Workforce Operating System — API",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
    default_response_class=ORJSONResponse,
    lifespan=lifespan,
)

# ── Middleware ─────────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Routers ────────────────────────────────────────────────────
app.include_router(v1_router, prefix="/api")


# ── Root redirect ──────────────────────────────────────────────
@app.get("/", include_in_schema=False)
async def root() -> dict[str, str]:
    return {"message": f"Welcome to {settings.app_name} API", "docs": "/api/docs"}
