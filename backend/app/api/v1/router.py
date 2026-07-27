"""API v1 router — aggregates all v1 sub-routers.

Mount order determines OpenAPI tag order in the docs UI.
"""

from fastapi import APIRouter

from app.api.v1 import chat, employees, health, kernel, task, workforce

router = APIRouter(prefix="/v1")

# ── System ─────────────────────────────────────────────────────
router.include_router(health.router)      # GET  /api/v1/health
router.include_router(kernel.router)      # GET  /api/v1/kernel/*

# ── Employees ──────────────────────────────────────────────────
router.include_router(employees.router)   # CRUD /api/v1/employees

# ── Chat ───────────────────────────────────────────────────────
router.include_router(chat.router)        # POST /api/v1/chat, GET /api/v1/chat/models

# ── Workforce ──────────────────────────────────────────────────
router.include_router(workforce.router)   # POST /api/v1/workforce/execute

# ── Task (MVP UI) ───────────────────────────────────────────────
router.include_router(task.router)        # POST/GET /api/v1/task/*
