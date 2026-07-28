"""API v1 router — aggregates all v1 sub-routers.

Mount order determines OpenAPI tag order in the docs UI.
"""

from fastapi import APIRouter

from app.api.v1 import (
    chat,
    collaboration,
    employees,
    engineering,
    git,
    github,
    health,
    kernel,
    memory,
    repository,
    review,
    task,
    workforce,
)

router = APIRouter(prefix="/v1")

# ── System ─────────────────────────────────────────────────────
router.include_router(health.router)        # GET  /api/v1/health
router.include_router(kernel.router)        # GET  /api/v1/kernel/*

# ── Employees ──────────────────────────────────────────────────
router.include_router(employees.router)     # CRUD /api/v1/employees

# ── Chat ───────────────────────────────────────────────────────
router.include_router(chat.router)          # POST /api/v1/chat, GET /api/v1/chat/models

# ── Workforce ──────────────────────────────────────────────────
router.include_router(workforce.router)     # POST /api/v1/workforce/execute

# ── Task (MVP UI) ───────────────────────────────────────────────
router.include_router(task.router)          # POST/GET /api/v1/task/*

# ── Repository Intelligence ─────────────────────────────────────
router.include_router(repository.router)    # POST/GET /api/v1/repository/*

# ── Memory / Knowledge Engine ───────────────────────────────────
router.include_router(memory.router)        # POST/GET /api/v1/memory/*

# ── Collaboration Engine (Sprint 16) ───────────────────────────
router.include_router(collaboration.router) # POST/GET /api/v1/collaboration/*

# ── Autonomous Engineering Engine (Sprint 17) ──────────────────
router.include_router(engineering.router)   # POST/GET /api/v1/engineering/*

# ── Git & Pull Request Engine (Sprint 18) ──────────────────────
router.include_router(git.router)           # POST/GET /api/v1/git/*

# ── GitHub Pull Request Engine (Sprint 19) ─────────────────────
router.include_router(github.router)        # POST/PATCH/GET /api/v1/github/*

# ── Autonomous Review Engine (Sprint 20) ───────────────────────
router.include_router(review.router)        # POST/GET /api/v1/review/*
