"""API v1 router — aggregates all v1 sub-routers.

Mount order determines OpenAPI tag order in the docs UI.
"""

from fastapi import APIRouter

from app.api.v1 import health, kernel

router = APIRouter(prefix="/v1")

# ── System ─────────────────────────────────────────────────────
router.include_router(health.router)   # GET /api/v1/health
router.include_router(kernel.router)   # GET /api/v1/kernel/*
