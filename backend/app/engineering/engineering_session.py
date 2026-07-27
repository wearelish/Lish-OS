"""EngineeringSession — complete state of an autonomous engineering run.

The EngineeringSession is the central data object for Sprint 17's
Autonomous Engineering Pipeline.  It owns:

- The original goal and its :class:`GoalInterpretation`.
- The full ordered stage history (:class:`StageRecord`).
- Worker progress snapshots from the :class:`ExecutionSupervisor`.
- The :class:`ValidationResult` from the ValidationEngine.
- The final :class:`EngineeringReport` from the EngineeringReporter.
- A chronological timeline of events for the API /timeline endpoint.
- Memory of files modified and tests executed.

Status transitions
------------------
PENDING → INTERPRETING → PLANNING → EXECUTING → VALIDATING → REPORTING
                                                           ↘ FAILED (at any stage)
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum, StrEnum, auto
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.engineering.engineering_reporter import EngineeringReport
    from app.engineering.execution_supervisor import WorkerProgress
    from app.engineering.goal_interpreter import GoalInterpretation
    from app.engineering.validation_engine import ValidationResult


# ── Enums ─────────────────────────────────────────────────────────────────────


class EngineeringStatus(Enum):
    """Top-level lifecycle status of an engineering session."""

    PENDING = auto()
    INTERPRETING = auto()
    PLANNING = auto()
    EXECUTING = auto()
    VALIDATING = auto()
    REPORTING = auto()
    COMPLETED = auto()
    FAILED = auto()


class EngineeringStage(StrEnum):
    """Named stages of the engineering pipeline.

    Used in stage records and the timeline for fine-grained progress.
    """

    GOAL_INTERPRETATION = "GOAL_INTERPRETATION"
    REPOSITORY_ANALYSIS = "REPOSITORY_ANALYSIS"
    MEMORY_RETRIEVAL = "MEMORY_RETRIEVAL"
    PLANNING = "PLANNING"
    AGENT_COLLABORATION = "AGENT_COLLABORATION"
    EXECUTION_SUPERVISION = "EXECUTION_SUPERVISION"
    VALIDATION = "VALIDATION"
    REPORT_GENERATION = "REPORT_GENERATION"


# ── Stage record ──────────────────────────────────────────────────────────────


@dataclass
class StageRecord:
    """A record of a single pipeline stage execution.

    Attributes:
        stage:        Which pipeline stage this record covers.
        started_at:   UTC timestamp when the stage began.
        completed_at: UTC timestamp when the stage ended (``None`` if running).
        duration_ms:  Wall-clock duration in milliseconds.
        success:      Whether the stage completed without error.
        summary:      Human-readable one-line summary.
        details:      Arbitrary structured details (varies per stage).
        error:        Error message if ``success`` is ``False``.
    """

    stage: EngineeringStage
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None
    duration_ms: float = 0.0
    success: bool = True
    summary: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    def finish(
        self, *, success: bool = True, summary: str = "", error: str | None = None
    ) -> None:
        """Mark this stage as finished and compute duration."""
        self.completed_at = datetime.now(UTC)
        self.duration_ms = (self.completed_at - self.started_at).total_seconds() * 1000
        self.success = success
        self.summary = summary
        self.error = error

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage.value,
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat()
            if self.completed_at
            else None,
            "duration_ms": round(self.duration_ms, 1),
            "success": self.success,
            "summary": self.summary,
            "details": self.details,
            "error": self.error,
        }


# ── EngineeringSession ────────────────────────────────────────────────────────


@dataclass
class EngineeringSession:
    """Complete state of a single autonomous engineering session.

    Attributes:
        session_id:         Unique identifier (UUID string).
        goal:               The original user goal.
        status:             Current lifecycle status.
        interpretation:     Parsed goal interpretation (set after INTERPRETING).
        stages:             Ordered list of completed/running stage records.
        workers:            Worker progress snapshots keyed by worker_id.
        completed_tasks:    IDs of successfully completed tasks.
        failed_tasks:       IDs of failed tasks (with error details).
        retries:            Total retry count across all workers.
        files_modified:     Paths of files the engine modified or created.
        tests_executed:     Names/IDs of tests executed during validation.
        validation_result:  Output of the ValidationEngine.
        report:             Final EngineeringReport.
        timeline:           Chronological event log (dicts) for API.
        created_at:         Session creation timestamp.
        started_at:         Execution start timestamp.
        completed_at:       Execution completion timestamp.
        wall_duration_ms:   Total wall-clock time.
        error:              Top-level error message (when FAILED).
        metadata:           Arbitrary extra metadata.
    """

    session_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    goal: str = ""
    status: EngineeringStatus = EngineeringStatus.PENDING
    interpretation: GoalInterpretation | None = None
    stages: list[StageRecord] = field(default_factory=list)
    workers: dict[str, WorkerProgress] = field(default_factory=dict)
    completed_tasks: list[str] = field(default_factory=list)
    failed_tasks: list[dict[str, Any]] = field(default_factory=list)
    retries: int = 0
    files_modified: list[str] = field(default_factory=list)
    tests_executed: list[str] = field(default_factory=list)
    validation_result: ValidationResult | None = None
    report: EngineeringReport | None = None
    timeline: list[dict[str, Any]] = field(default_factory=list)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    started_at: datetime | None = None
    completed_at: datetime | None = None
    wall_duration_ms: float = 0.0
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    # ── Convenience helpers ───────────────────────────────────────────────────

    @property
    def is_terminal(self) -> bool:
        """True if the session has reached a terminal state."""
        return self.status in (EngineeringStatus.COMPLETED, EngineeringStatus.FAILED)

    @property
    def current_stage(self) -> EngineeringStage | None:
        """The stage currently running, or None if none is active."""
        for record in reversed(self.stages):
            if record.completed_at is None:
                return record.stage
        return None

    def add_timeline_event(self, event: str, **data: Any) -> None:
        """Append a timestamped event to the timeline.

        Args:
            event: Short event name (e.g. ``"stage_started"``).
            **data: Arbitrary event payload fields.
        """
        self.timeline.append(
            {
                "event": event,
                "occurred_at": datetime.now(UTC).isoformat(),
                "data": dict(data),
            }
        )

    def start_stage(self, stage: EngineeringStage) -> StageRecord:
        """Create and register a new stage record.

        Args:
            stage: The stage to start.

        Returns:
            The new :class:`StageRecord` (also appended to ``self.stages``).
        """
        record = StageRecord(stage=stage)
        self.stages.append(record)
        self.add_timeline_event("stage_started", stage=stage.value)
        return record

    def finish_stage(
        self,
        record: StageRecord,
        *,
        success: bool = True,
        summary: str = "",
        error: str | None = None,
        **details: Any,
    ) -> None:
        """Mark a stage record as complete.

        Args:
            record:  The :class:`StageRecord` to close.
            success: Whether the stage succeeded.
            summary: One-line human-readable result.
            error:   Error message on failure.
            **details: Extra detail fields stored in ``record.details``.
        """
        record.details.update(details)
        record.finish(success=success, summary=summary, error=error)
        self.add_timeline_event(
            "stage_completed",
            stage=record.stage.value,
            success=success,
            duration_ms=round(record.duration_ms, 1),
            summary=summary,
        )

    # ── Serialisation ─────────────────────────────────────────────────────────

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable snapshot of the session."""
        return {
            "session_id": self.session_id,
            "goal": self.goal,
            "status": self.status.name,
            "current_stage": self.current_stage.value if self.current_stage else None,
            "interpretation": self.interpretation.to_dict()
            if self.interpretation
            else None,
            "stages": [s.to_dict() for s in self.stages],
            "workers": {k: v.to_dict() for k, v in self.workers.items()},
            "completed_tasks": self.completed_tasks,
            "failed_tasks": self.failed_tasks,
            "retries": self.retries,
            "files_modified": self.files_modified,
            "tests_executed": self.tests_executed,
            "validation_result": self.validation_result.to_dict()
            if self.validation_result
            else None,
            "report": self.report.to_dict() if self.report else None,
            "created_at": self.created_at.isoformat(),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat()
            if self.completed_at
            else None,
            "wall_duration_ms": round(self.wall_duration_ms, 1),
            "error": self.error,
            "metadata": self.metadata,
        }
