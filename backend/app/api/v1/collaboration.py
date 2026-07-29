"""Collaboration API — /api/v1/collaboration

Multi-Agent Collaboration Engine endpoints.

Routes
------
POST /api/v1/collaboration/start
    Start a new multi-agent collaboration session.

GET  /api/v1/collaboration/{id}
    Poll session status and worker roster.

GET  /api/v1/collaboration/{id}/timeline
    Chronological event log from the TaskCoordinator.

GET  /api/v1/collaboration/{id}/results
    Final merged result once the session is COMPLETED.

GET  /api/v1/collaboration
    List all sessions (most recent first).

GET  /api/v1/collaboration/{id}/workspace
    Snapshot of the SharedWorkspace entries and activity.
"""

from __future__ import annotations

from datetime import UTC
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, status
from pydantic import Field

from app.core.logging import get_logger
from app.schemas.base import BaseSchema

router = APIRouter(prefix="/collaboration", tags=["collaboration"])
logger = get_logger(__name__)


# ── Schemas ───────────────────────────────────────────────────────────────────


class StartCollaborationRequest(BaseSchema):
    goal: str = Field(
        min_length=1, description="Natural-language goal for the collaboration."
    )
    session_id: str | None = Field(
        default=None, description="Optional session ID for memory continuity."
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict, description="Arbitrary caller metadata."
    )


class CollaborationTaskResponse(BaseSchema):
    id: str
    title: str
    description: str
    employee_type: str
    dependencies: list[str]
    workspace_key: str
    priority: int
    status: str
    worker_id: str | None
    output: str
    error: str | None
    started_at: str | None
    completed_at: str | None
    duration_ms: float


class WorkerInfoResponse(BaseSchema):
    worker_id: str
    worker_type: str
    task_id: str
    task_title: str
    status: str
    started_at: str | None


class CollaborationStatusResponse(BaseSchema):
    collaboration_id: str
    goal: str
    status: str
    total_tasks: int
    successful_tasks: int
    failed_tasks: int
    skipped_tasks: int
    created_at: str
    started_at: str | None
    completed_at: str | None
    wall_duration_ms: float
    error: str | None
    tasks: list[CollaborationTaskResponse]


class TimelineEventResponse(BaseSchema):
    event: str
    occurred_at: str
    data: dict[str, Any]


class TimelineResponse(BaseSchema):
    collaboration_id: str
    goal: str
    status: str
    total_events: int
    events: list[TimelineEventResponse]


class ConflictResponse(BaseSchema):
    conflict_id: str
    conflict_type: str
    task_ids: list[str]
    worker_ids: list[str]
    description: str
    resolution: str
    resolution_detail: str
    resolved: bool


class MergedSectionResponse(BaseSchema):
    task_id: str
    task_title: str
    employee_type: str
    content: str
    status: str
    duration_ms: float


class CollaborationResultResponse(BaseSchema):
    collaboration_id: str
    goal: str
    status: str
    narrative: str
    sections: list[MergedSectionResponse]
    is_successful: bool
    total_tasks: int
    successful_count: int
    failed_count: int
    skipped_count: int
    duplicates_removed: int
    total_duration_ms: float
    wall_duration_ms: float
    error_summary: str | None
    conflicts: list[ConflictResponse]
    merged_at: str | None


class WorkspaceEntryResponse(BaseSchema):
    key: str
    worker_id: str
    worker_type: str
    content: str
    revision: int
    published_at: str


class WorkspaceActivityResponse(BaseSchema):
    action: str
    worker_id: str
    subject: str
    detail: str
    occurred_at: str


class WorkspaceResponse(BaseSchema):
    collaboration_id: str
    entries: list[WorkspaceEntryResponse]
    resource_claims: dict[str, str]
    activity: list[WorkspaceActivityResponse]
    progress_notes: list[dict[str, Any]]


class CollaborationListItem(BaseSchema):
    collaboration_id: str
    goal: str
    status: str
    total_tasks: int
    created_at: str
    completed_at: str | None
    wall_duration_ms: float
    error: str | None


# ── Kernel accessor ───────────────────────────────────────────────────────────


def _get_collaboration_manager():
    """Return the CollaborationManager from the kernel singleton."""
    from app.kernel import kernel as _k

    if not _k.is_initialized:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Kernel not yet initialized.",
        )
    mgr = _k.collaboration_manager
    if mgr is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="CollaborationManager not yet initialized.",
        )
    return mgr


def _get_session_or_404(collaboration_id: str):
    """Return a CollaborationSession or raise 404."""
    mgr = _get_collaboration_manager()
    session = mgr.get_session(collaboration_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Collaboration session '{collaboration_id}' not found.",
        )
    return session


# ── Serialisation helpers ─────────────────────────────────────────────────────


def _task_to_response(task: Any) -> CollaborationTaskResponse:
    return CollaborationTaskResponse(
        id=task.id,
        title=task.title,
        description=task.description,
        employee_type=task.employee_type,
        dependencies=list(task.dependencies),
        workspace_key=task.workspace_key,
        priority=task.priority,
        status=task.status.name,
        worker_id=task.worker_id,
        output=task.output or "",
        error=task.error,
        started_at=task.started_at.isoformat() if task.started_at else None,
        completed_at=task.completed_at.isoformat() if task.completed_at else None,
        duration_ms=task.duration_ms,
    )


def _session_to_status(session: Any) -> CollaborationStatusResponse:
    coord = session.coordination_result
    successful = coord.successful if coord else 0
    failed = coord.failed if coord else 0
    skipped = coord.skipped if coord else 0

    return CollaborationStatusResponse(
        collaboration_id=session.collaboration_id,
        goal=session.goal,
        status=session.status.name,
        total_tasks=len(session.tasks),
        successful_tasks=successful,
        failed_tasks=failed,
        skipped_tasks=skipped,
        created_at=session.created_at.isoformat(),
        started_at=session.started_at.isoformat() if session.started_at else None,
        completed_at=session.completed_at.isoformat() if session.completed_at else None,
        wall_duration_ms=round(session.wall_duration_ms, 1),
        error=session.error,
        tasks=[_task_to_response(t) for t in session.tasks],
    )


# ── Endpoints ─────────────────────────────────────────────────────────────────


@router.post(
    "/start",
    response_model=CollaborationStatusResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start a multi-agent collaboration session",
)
async def start_collaboration(
    body: StartCollaborationRequest,
    background_tasks: BackgroundTasks,
) -> CollaborationStatusResponse:
    """Start a new multi-agent collaboration session.

    The session runs asynchronously in a background task.
    Poll ``GET /collaboration/{id}`` to track progress.
    """
    mgr = _get_collaboration_manager()

    # Create a placeholder session by kicking off the run in the background.
    # We need the collaboration_id immediately to return 202, so we pre-create
    # a session stub then run the actual pipeline in the background.
    import uuid
    from datetime import datetime

    from app.collaboration.collaboration_manager import (
        CollaborationSession,
    )

    collaboration_id = str(uuid.uuid4())
    session = CollaborationSession(
        collaboration_id=collaboration_id,
        goal=body.goal,
        metadata=body.metadata,
    )
    mgr._sessions[collaboration_id] = session

    async def _run():
        try:
            await mgr._run_session(session, session_id=body.session_id)
        except Exception as exc:
            from app.collaboration.collaboration_manager import CollaborationStatus

            session.status = CollaborationStatus.FAILED
            session.error = str(exc)
            session.completed_at = datetime.now(UTC)
            logger.error(
                "background collaboration failed",
                collaboration_id=collaboration_id,
                error=str(exc),
            )

    background_tasks.add_task(_run)

    logger.info(
        "collaboration session queued",
        collaboration_id=collaboration_id,
        goal=body.goal[:80],
    )
    return _session_to_status(session)


@router.get(
    "/{collaboration_id}",
    response_model=CollaborationStatusResponse,
    summary="Get collaboration session status",
)
async def get_collaboration(collaboration_id: str) -> CollaborationStatusResponse:
    """Return current status and task breakdown for a collaboration session."""
    session = _get_session_or_404(collaboration_id)
    return _session_to_status(session)


@router.get(
    "/{collaboration_id}/timeline",
    response_model=TimelineResponse,
    summary="Get collaboration timeline events",
)
async def get_collaboration_timeline(collaboration_id: str) -> TimelineResponse:
    """Return the chronological event log from the TaskCoordinator."""
    session = _get_session_or_404(collaboration_id)

    events = [
        TimelineEventResponse(
            event=e.get("event", ""),
            occurred_at=e.get("occurred_at", ""),
            data=e.get("data", {}),
        )
        for e in session.timeline
    ]

    return TimelineResponse(
        collaboration_id=collaboration_id,
        goal=session.goal,
        status=session.status.name,
        total_events=len(events),
        events=events,
    )


@router.get(
    "/{collaboration_id}/results",
    response_model=CollaborationResultResponse,
    summary="Get final merged collaboration result",
)
async def get_collaboration_results(
    collaboration_id: str,
) -> CollaborationResultResponse:
    """Return the final merged result for a completed collaboration session.

    Returns 409 if the session has not yet completed.
    """
    session = _get_session_or_404(collaboration_id)

    from app.collaboration.collaboration_manager import CollaborationStatus

    if session.status not in (
        CollaborationStatus.COMPLETED,
        CollaborationStatus.FAILED,
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Session '{collaboration_id}' is still {session.status.name}. "
            "Wait for COMPLETED status before fetching results.",
        )

    merged = session.merged_result
    conflicts_raw = session.conflict_report.conflicts if session.conflict_report else []

    narrative = ""
    sections: list[MergedSectionResponse] = []
    is_successful = False
    total_tasks = len(session.tasks)
    successful_count = 0
    failed_count = 0
    skipped_count = 0
    duplicates_removed = 0
    total_duration_ms = 0.0
    error_summary = session.error
    merged_at = None

    if merged:
        narrative = merged.narrative
        sections = [
            MergedSectionResponse(
                task_id=s.task_id,
                task_title=s.task_title,
                employee_type=s.employee_type,
                content=s.content,
                status=s.status,
                duration_ms=s.duration_ms,
            )
            for s in merged.sections
        ]
        is_successful = merged.is_successful
        successful_count = merged.successful_count
        failed_count = merged.failed_count
        skipped_count = merged.skipped_count
        duplicates_removed = merged.duplicates_removed
        total_duration_ms = merged.total_duration_ms
        error_summary = merged.error_summary
        merged_at = merged.merged_at.isoformat()

    conflicts = [
        ConflictResponse(
            conflict_id=c.conflict_id,
            conflict_type=c.conflict_type.name,
            task_ids=list(c.task_ids),
            worker_ids=list(c.worker_ids),
            description=c.description,
            resolution=c.resolution.name,
            resolution_detail=c.resolution_detail,
            resolved=c.resolved,
        )
        for c in conflicts_raw
    ]

    return CollaborationResultResponse(
        collaboration_id=collaboration_id,
        goal=session.goal,
        status=session.status.name,
        narrative=narrative,
        sections=sections,
        is_successful=is_successful,
        total_tasks=total_tasks,
        successful_count=successful_count,
        failed_count=failed_count,
        skipped_count=skipped_count,
        duplicates_removed=duplicates_removed,
        total_duration_ms=total_duration_ms,
        wall_duration_ms=round(session.wall_duration_ms, 1),
        error_summary=error_summary,
        conflicts=conflicts,
        merged_at=merged_at,
    )


@router.get(
    "/{collaboration_id}/workspace",
    response_model=WorkspaceResponse,
    summary="Get shared workspace snapshot",
)
async def get_collaboration_workspace(collaboration_id: str) -> WorkspaceResponse:
    """Return a snapshot of the SharedWorkspace for a session."""
    session = _get_session_or_404(collaboration_id)

    if session.workspace is None:
        return WorkspaceResponse(
            collaboration_id=collaboration_id,
            entries=[],
            resource_claims={},
            activity=[],
            progress_notes=[],
        )

    ws = session.workspace
    entries_raw = await ws.read_all()
    activity_raw = await ws.activity_log()
    progress_raw = await ws.progress_notes()
    claims = await ws.all_resource_claims()

    entries = [
        WorkspaceEntryResponse(
            key=e.key,
            worker_id=e.worker_id,
            worker_type=e.worker_type,
            content=e.content,
            revision=e.revision,
            published_at=e.published_at.isoformat(),
        )
        for e in entries_raw.values()
    ]

    activity = [
        WorkspaceActivityResponse(
            action=a.action,
            worker_id=a.worker_id,
            subject=a.subject,
            detail=a.detail,
            occurred_at=a.occurred_at.isoformat(),
        )
        for a in activity_raw
    ]

    progress_notes = [p.to_dict() for p in progress_raw]

    return WorkspaceResponse(
        collaboration_id=collaboration_id,
        entries=entries,
        resource_claims=claims,
        activity=activity,
        progress_notes=progress_notes,
    )


@router.get(
    "",
    response_model=list[CollaborationListItem],
    summary="List all collaboration sessions",
)
async def list_collaborations() -> list[CollaborationListItem]:
    """Return all collaboration sessions, most recent first."""
    mgr = _get_collaboration_manager()
    sessions = mgr.list_sessions()
    sessions_sorted = sorted(sessions, key=lambda s: s.created_at, reverse=True)

    return [
        CollaborationListItem(
            collaboration_id=s.collaboration_id,
            goal=s.goal,
            status=s.status.name,
            total_tasks=len(s.tasks),
            created_at=s.created_at.isoformat(),
            completed_at=s.completed_at.isoformat() if s.completed_at else None,
            wall_duration_ms=round(s.wall_duration_ms, 1),
            error=s.error,
        )
        for s in sessions_sorted
    ]
