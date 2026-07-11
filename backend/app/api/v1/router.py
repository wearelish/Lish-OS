"""API v1 router — aggregates all v1 sub-routers."""

from fastapi import APIRouter

from app.api.v1 import health

router = APIRouter(prefix="/v1")

router.include_router(health.router)
