"""Engineering API — /api/v1/engineering

Autonomous Software Engineering Engine endpoints.

Routes
------
POST /api/v1/engineering/start
    Start a new autonomous engineering session.

GET  /api/v1/engineering/{id}
    Get full session details.

GET  /api/v1/engineering/{id}/status
    Poll lightweight session status.

GET  /api/v1/engineering/{id}/timeline
    Chronological event log from the session pipeline.

GET  /api/v1/engineering/{id}/report
    Final engineering report (once session is COMPLETED or FAILED).

GET  /api/v1/engineering
    List all engineering sessions (most recent first).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, status
from pydantic import Field

from app.core.logging import get_logger
from app.schemas.base import BaseSchema

router = APIRouter(prefix="/engineering", tags=["engineering"])
logger = get_logger(__name__)


# ── Request schemas ───────────────────────────────────────────────────────────


class StartEngineeringRequest(BaseSchema):
    goal: str = Field(
        min_length=1, description="Natural-language software engineering goal."
    )
    session_id: str | None = Field(
        default=None, description="Optional session ID for memory continuity."
    )
    run_tests: bool = Field(
        default=False,
        description="Whether to execute the test suite during validation.",
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict, description="Arbitrary caller metadata."
    )


# ── Response schemas ──────────────────────────────────────────────────────────


class GoalInterpretationResponse(BaseSchema):
    goal: str
    category: str
    complexity: str
    required_agents: list[str]
    estimated_duration_min: int
    keywords_matched: list[str]
    complexity_score: int


class StageRecordResponse(BaseSchema):
    stage: str
    started_at: str
    completed_at: str | None
    duration_ms: float
    success: bool
    summary: str
    error: str | None


class WorkerProgressResponse(BaseSchema):
    worker_id: str
    worker_type: str
    task_id: str
    task_title: str
    status: str
    started_at: str | None
    completed_at: str | None
    duration_ms: float
    output: str
    error: str | None
    retries: int


class ValidationCheckResponse(BaseSchema):
    name: str
    status: str
    severity: str
    message: str
    duration_ms: float


class ValidationResultResponse(BaseSchema):
    is_passing: bool
    total_checks: int
    passed_checks: int
    failed_checks: int
    warning_checks: int
    skipped_checks: int
    test_count: int
    test_passed: int
    test_failed: int
    summary: str
    checks: list[ValidationCheckResponse]


class EngineeringSessionResponse(BaseSchema):
    session_id: str
    goal: str
    status: str
    current_stage: str | None
    interpretation: GoalInterpretationResponse | None
    stages: list[StageRecordResponse]
    workers: list[WorkerProgressResponse]
    completed_tasks: list[str]
    failed_tasks: list[dict[str, Any]]
    retries: int
    files_modified: list[str]
    tests_executed: list[str]
    validation_result: ValidationResultResponse | None
    created_at: str
    started_at: str | None
    completed_at: str | None
    wall_duration_ms: float
    error: str | None
    metadata: dict[str, Any]


class EngineeringStatusResponse(BaseSchema):
    session_id: str
    goal: str
    status: str
    current_stage: str | None
    created_at: str
    started_at: str | None
    completed_at: str | None
    wall_duration_ms: float
    error: str | None
    category: str | None
    complexity: str | None
    completed_tasks: int
    failed_tasks: int
    retries: int
    is_passing: bool | None


class TimelineEventResponse(BaseSchema):
    event: str
    occurred_at: str
    data: dict[str, Any]


class EngineeringTimelineResponse(BaseSchema):
    session_id: str
    goal: str
    status: str
    total_events: int
    events: list[TimelineEventResponse]


class EngineeringReportResponse(BaseSchema):
    session_id: str
    goal: str
    final_status: str
    execution_summary: str
    plan_steps: list[dict[str, Any]]
    workers_used: list[dict[str, Any]]
    files_modified: list[str]
    validation_summary: str
    tests_executed: list[str]
    test_passed: int
    test_failed: int
    warnings: list[str]
    risks: list[str]
    recommendations: list[str]
    wall_duration_ms: float
    generated_at: str
    metadata: dict[str, Any]


class EngineeringListItem(BaseSchema):
    session_id: str
    goal: str
    status: str
    category: str | None
    complexity: str | None
    created_at: str
    completed_at: str | None
    wall_duration_ms: float
    error: str | None
    final_status: str | None


# ── Kernel accessor ───────────────────────────────────────────────────────────


def _get_engineering_manager() -> Any:
    """Return the EngineeringManager from the kernel singleton."""
    from app.kernel import kernel as _k

    if not _k.is_initialized:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Kernel not yet initialized.",
        )
    mgr = _k.engineering_manager
    if mgr is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="EngineeringManager not yet initialized.",
        )
    return mgr


def _get_session_or_404(session_id: str) -> Any:
    """Return an EngineeringSession or raise 404."""
    mgr = _get_engineering_manager()
    session = mgr.get_session(session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Engineering session '{session_id}' not found.",
        )
    return session


# ── Serialisation helpers ─────────────────────────────────────────────────────


def _session_to_full(session: Any) -> EngineeringSessionResponse:
    interp = None
    if session.interpretation:
        i = session.interpretation
        interp = GoalInterpretationResponse(
            goal=i.goal,
            category=i.category.value,
            complexity=i.complexity.value,
            required_agents=i.required_agents,
            estimated_duration_min=i.estimated_duration_min,
            keywords_matched=i.keywords_matched,
            complexity_score=i.complexity_score,
        )

    stages = [
        StageRecordResponse(
            stage=s.stage.value,
            started_at=s.started_at.isoformat(),
            completed_at=s.completed_at.isoformat() if s.completed_at else None,
            duration_ms=round(s.duration_ms, 1),
            success=s.success,
            summary=s.summary,
            error=s.error,
        )
        for s in session.stages
    ]

    workers = [
        WorkerProgressResponse(
            worker_id=w.worker_id,
            worker_type=w.worker_type,
            task_id=w.task_id,
            task_title=w.task_title,
            status=w.status.value,
            started_at=w.started_at.isoformat() if w.started_at else None,
            completed_at=w.completed_at.isoformat() if w.completed_at else None,
            duration_ms=round(w.duration_ms, 1),
            output=w.output[:500],
            error=w.error,
            retries=w.retries,
        )
        for w in session.workers.values()
    ]

    vr_resp = None
    if session.validation_result:
        vr = session.validation_result
        vr_resp = ValidationResultResponse(
            is_passing=vr.is_passing,
            total_checks=vr.total_checks,
            passed_checks=vr.passed_checks,
            failed_checks=vr.failed_checks,
            warning_checks=vr.warning_checks,
            skipped_checks=vr.skipped_checks,
            test_count=vr.test_count,
            test_passed=vr.test_passed,
            test_failed=vr.test_failed,
            summary=vr.summary,
            checks=[
                ValidationCheckResponse(
                    name=c.name,
                    status=c.status.value,
                    severity=c.severity.value,
                    message=c.message,
                    duration_ms=round(c.duration_ms, 1),
                )
                for c in vr.checks
            ],
        )

    current = session.current_stage
    return EngineeringSessionResponse(
        session_id=session.session_id,
        goal=session.goal,
        status=session.status.name,
        current_stage=current.value if current else None,
        interpretation=interp,
        stages=stages,
        workers=workers,
        completed_tasks=session.completed_tasks,
        failed_tasks=session.failed_tasks,
        retries=session.retries,
        files_modified=session.files_modified,
        tests_executed=session.tests_executed,
        validation_result=vr_resp,
        created_at=session.created_at.isoformat(),
        started_at=session.started_at.isoformat() if session.started_at else None,
        completed_at=session.completed_at.isoformat() if session.completed_at else None,
        wall_duration_ms=round(session.wall_duration_ms, 1),
        error=session.error,
        metadata=session.metadata,
    )


def _session_to_status(session: Any) -> EngineeringStatusResponse:
    interp = session.interpretation
    vr = session.validation_result
    current = session.current_stage
    return EngineeringStatusResponse(
        session_id=session.session_id,
        goal=session.goal,
        status=session.status.name,
        current_stage=current.value if current else None,
        created_at=session.created_at.isoformat(),
        started_at=session.started_at.isoformat() if session.started_at else None,
        completed_at=session.completed_at.isoformat() if session.completed_at else None,
        wall_duration_ms=round(session.wall_duration_ms, 1),
        error=session.error,
        category=interp.category.value if interp else None,
        complexity=interp.complexity.value if interp else None,
        completed_tasks=len(session.completed_tasks),
        failed_tasks=len(session.failed_tasks),
        retries=session.retries,
        is_passing=vr.is_passing if vr else None,
    )


def _session_to_list_item(session: Any) -> EngineeringListItem:
    interp = session.interpretation
    report = session.report
    return EngineeringListItem(
        session_id=session.session_id,
        goal=session.goal,
        status=session.status.name,
        category=interp.category.value if interp else None,
        complexity=interp.complexity.value if interp else None,
        created_at=session.created_at.isoformat(),
        completed_at=session.completed_at.isoformat() if session.completed_at else None,
        wall_duration_ms=round(session.wall_duration_ms, 1),
        error=session.error,
        final_status=report.final_status if report else None,
    )


# ── Endpoints ─────────────────────────────────────────────────────────────────


@router.post(
    "/start",
    response_model=EngineeringStatusResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start an autonomous engineering session",
)
async def start_engineering(
    body: StartEngineeringRequest,
    background_tasks: BackgroundTasks,
) -> EngineeringStatusResponse:
    """Start a new autonomous engineering session.

    The session runs asynchronously in a background task.
    Poll ``GET /engineering/{id}/status`` to track progress.
    """
    mgr = _get_engineering_manager()

    # Pre-create the session stub so we can return the ID immediately.
    import uuid

    from app.engineering.engineering_session import (
        EngineeringSession,
    )

    session_id = body.session_id or str(uuid.uuid4())
    session = EngineeringSession(
        session_id=session_id,
        goal=body.goal.strip(),
        metadata=body.metadata,
    )
    mgr._sessions[session_id] = session

    async def _run() -> None:
        try:
            await mgr._run_session(session, run_tests=body.run_tests)
        except Exception as exc:
            from app.engineering.engineering_session import EngineeringStatus

            session.status = EngineeringStatus.FAILED
            session.error = str(exc)
            session.completed_at = datetime.now(UTC)
            logger.error(
                "background engineering session failed",
                session_id=session_id,
                error=str(exc),
            )

    background_tasks.add_task(_run)

    logger.info(
        "engineering session queued",
        session_id=session_id,
        goal=body.goal[:80],
    )
    return _session_to_status(session)


@router.get(
    "",
    response_model=list[EngineeringListItem],
    summary="List all engineering sessions",
)
async def list_engineering_sessions() -> list[EngineeringListItem]:
    """Return all engineering sessions, most recent first."""
    mgr = _get_engineering_manager()
    sessions = mgr.list_sessions()
    return [_session_to_list_item(s) for s in reversed(sessions)]


@router.get(
    "/{session_id}",
    response_model=EngineeringSessionResponse,
    summary="Get full engineering session details",
)
async def get_engineering_session(session_id: str) -> EngineeringSessionResponse:
    """Return complete session state including all stages and workers."""
    session = _get_session_or_404(session_id)
    return _session_to_full(session)


@router.get(
    "/{session_id}/status",
    response_model=EngineeringStatusResponse,
    summary="Poll lightweight engineering session status",
)
async def get_engineering_status(session_id: str) -> EngineeringStatusResponse:
    """Return a lightweight status snapshot — useful for polling."""
    session = _get_session_or_404(session_id)
    return _session_to_status(session)


@router.get(
    "/{session_id}/timeline",
    response_model=EngineeringTimelineResponse,
    summary="Get engineering session timeline events",
)
async def get_engineering_timeline(session_id: str) -> EngineeringTimelineResponse:
    """Return the chronological event log from the engineering pipeline."""
    session = _get_session_or_404(session_id)
    events = [
        TimelineEventResponse(
            event=e.get("event", ""),
            occurred_at=e.get("occurred_at", ""),
            data=e.get("data", {}),
        )
        for e in session.timeline
    ]
    return EngineeringTimelineResponse(
        session_id=session_id,
        goal=session.goal,
        status=session.status.name,
        total_events=len(events),
        events=events,
    )


@router.get(
    "/{session_id}/report",
    response_model=EngineeringReportResponse,
    summary="Get the final engineering report",
)
async def get_engineering_report(session_id: str) -> EngineeringReportResponse:
    """Return the final engineering report.

    Returns 409 if the session has not yet completed.
    """
    session = _get_session_or_404(session_id)

    from app.engineering.engineering_session import EngineeringStatus

    if session.status not in (EngineeringStatus.COMPLETED, EngineeringStatus.FAILED):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Session '{session_id}' is still {session.status.name}. "
            "Wait for COMPLETED or FAILED status before fetching the report.",
        )

    report = session.report
    if report is None:
        # Session failed before report generation — build a minimal report on-the-fly
        from app.engineering.engineering_reporter import EngineeringReporter

        reporter = EngineeringReporter()
        report = reporter.generate(session)

    return EngineeringReportResponse(
        session_id=report.session_id,
        goal=report.goal,
        final_status=report.final_status,
        execution_summary=report.execution_summary,
        plan_steps=report.plan_steps,
        workers_used=report.workers_used,
        files_modified=report.files_modified,
        validation_summary=report.validation_summary,
        tests_executed=report.tests_executed,
        test_passed=report.test_passed,
        test_failed=report.test_failed,
        warnings=report.warnings,
        risks=report.risks,
        recommendations=report.recommendations,
        wall_duration_ms=round(report.wall_duration_ms, 1),
        generated_at=report.generated_at.isoformat(),
        metadata=report.metadata,
    )
