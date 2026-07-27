"""Workforce API endpoints — /api/v1/workforce

Exposes the Orchestrator workforce pipeline through the REST API.

Routes
------
POST /api/v1/workforce/execute — submit a goal through the full
    TaskPlanner → TaskDispatcher → TaskExecutor pipeline and return
    the aggregated ExecutionResult.

All routes use the kernel-owned Orchestrator via a FastAPI dependency
that performs a late import of the kernel singleton.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import Field

from app.core.logging import get_logger
from app.schemas.base import BaseSchema

router = APIRouter(prefix="/workforce", tags=["workforce"])
logger = get_logger(__name__)


# ── Schemas ───────────────────────────────────────────────────────────────────


class WorkforceExecuteRequest(BaseSchema):
    """Request body for POST /api/v1/workforce/execute."""

    goal: str = Field(
        min_length=1,
        description="Natural-language goal to decompose and execute.",
    )
    session_id: str | None = Field(
        default=None,
        description="Session ID for memory continuity across calls.",
    )
    priority: int = Field(
        default=5,
        ge=1,
        le=10,
        description="Instruction priority (1 = lowest, 10 = highest).",
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Arbitrary caller-supplied context forwarded to employees.",
    )


class WorkforceExecuteResponse(BaseSchema):
    """Response body for POST /api/v1/workforce/execute."""

    instruction_id: str = Field(description="UUID of the submitted instruction.")
    status: str = Field(description="Final status: COMPLETED or FAILED.")
    output: str = Field(description="Concatenated output from all successful tasks.")
    error: str | None = Field(
        default=None,
        description="Error summary if status is FAILED.",
    )
    duration_ms: float = Field(description="Total wall-clock time in milliseconds.")
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Pipeline metadata: plan_id, task counts, category, etc.",
    )


# ── Dependency ────────────────────────────────────────────────────────────────


def _get_orchestrator() -> Any:
    """Return the kernel-owned Orchestrator.

    Late-imports the kernel singleton to avoid circular imports at module
    load time, and guards against the kernel not yet being initialized.
    """
    from app.kernel import kernel

    if not kernel.is_initialized or kernel.orchestrator is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Orchestrator is not yet initialized. Retry after startup.",
        )
    return kernel.orchestrator


# ── Endpoints ─────────────────────────────────────────────────────────────────


@router.post(
    "/execute",
    response_model=WorkforceExecuteResponse,
    summary="Execute a goal through the workforce pipeline",
    response_description="Aggregated result from TaskPlanner → TaskDispatcher → TaskExecutor.",
)
async def execute(body: WorkforceExecuteRequest) -> WorkforceExecuteResponse:
    """Submit a natural-language goal to the full workforce pipeline.

    The Orchestrator decomposes the goal into tasks via TaskPlanner,
    validates and routes them via TaskDispatcher, then executes each
    task via TaskExecutor using the assigned employee type.

    Returns 200 for both COMPLETED and FAILED outcomes — inspect the
    ``status`` field.  Returns 503 if the kernel is not yet initialized.
    """
    from app.kernel.orchestrator import Instruction

    orchestrator = _get_orchestrator()

    instruction = Instruction(
        content=body.goal,
        session_id=body.session_id,
        priority=body.priority,
        metadata=body.metadata,
    )

    logger.info(
        "workforce execute request received",
        instruction_id=instruction.id,
        goal=body.goal[:80],
        session_id=body.session_id,
        priority=body.priority,
    )

    result = await orchestrator.submit(instruction)

    logger.info(
        "workforce execute request complete",
        instruction_id=result.instruction_id,
        status=result.status.name,
        duration_ms=round(result.duration_ms, 1),
    )

    return WorkforceExecuteResponse(
        instruction_id=result.instruction_id,
        status=result.status.name,
        output=result.output,
        error=result.error,
        duration_ms=result.duration_ms,
        metadata=result.metadata,
    )
