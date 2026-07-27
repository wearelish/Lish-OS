"""WorkflowStep — a single executable unit within a WorkflowPlan.

Each step maps to exactly one tool invocation managed by ToolManager.
Steps carry dependency IDs so the WorkflowExecutor can honour ordering.

Classes
-------
StepStatus     — lifecycle state of a single workflow step.
RetryPolicy    — configurable retry behaviour for a step.
WorkflowStep   — full definition and runtime state of one step.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum, auto
from typing import Any


# ── Enums ─────────────────────────────────────────────────────────────────────


class StepStatus(Enum):
    """Lifecycle state of a single workflow step.

    Transitions::

        PENDING → RUNNING → COMPLETED
                          → FAILED     (retriable)
                          → SKIPPED    (dependency failed, skip_on_failure=True)
        Any     → CANCELLED
    """

    PENDING = auto()
    RUNNING = auto()
    COMPLETED = auto()
    FAILED = auto()
    SKIPPED = auto()
    CANCELLED = auto()


# ── RetryPolicy ───────────────────────────────────────────────────────────────


@dataclass
class RetryPolicy:
    """Configurable retry behaviour for a single step.

    Attributes:
        max_attempts:     Total attempts including the first (minimum 1).
        retry_delay_s:    Base delay in seconds between attempts.
        retry_on_failure: Whether to retry at all.  Setting this to
                          ``False`` with ``max_attempts > 1`` is treated
                          as ``max_attempts = 1``.
    """

    max_attempts: int = 1
    retry_delay_s: float = 1.0
    retry_on_failure: bool = True

    @property
    def effective_max_attempts(self) -> int:
        """Actual maximum attempts after policy reconciliation."""
        if not self.retry_on_failure:
            return 1
        return max(1, self.max_attempts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_attempts": self.max_attempts,
            "retry_delay_s": self.retry_delay_s,
            "retry_on_failure": self.retry_on_failure,
        }


# ── WorkflowStep ──────────────────────────────────────────────────────────────


@dataclass
class WorkflowStep:
    """A single unit of work within a :class:`~app.workflows.workflow_plan.WorkflowPlan`.

    Attributes:
        step_id:            Unique identifier (UUID string).
        tool_name:          Name of the tool to invoke (must be registered).
        reason:             Human-readable explanation for selecting this tool.
        parameters:         Raw input parameters forwarded to the tool.
        dependencies:       ``step_id`` values that must COMPLETE before
                            this step may run.
        retry_policy:       How to handle tool failures.
        skip_on_dep_failure: If ``True`` and a dependency FAILED (not just
                             incomplete), skip this step rather than aborting
                             the whole workflow.
        condition:          Optional key in the workflow context that must be
                            truthy for this step to execute (``None`` = always).
        estimated_cost:     Relative cost string from the capability model.
        estimated_duration_ms: Rough wall-clock estimate in milliseconds (0 = unknown).
        metadata:           Arbitrary extra data (selection score, confidence…).
        status:             Current lifecycle state.
        attempts:           Number of execution attempts performed so far.
        output:             Captured tool output after execution.
        error:              Error message if the step FAILED.
        started_at:         UTC timestamp when execution began.
        completed_at:       UTC timestamp when execution finished.
        duration_ms:        Actual measured wall-clock duration in milliseconds.
    """

    tool_name: str
    reason: str
    step_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    parameters: dict[str, Any] = field(default_factory=dict)
    dependencies: list[str] = field(default_factory=list)
    retry_policy: RetryPolicy = field(default_factory=RetryPolicy)
    skip_on_dep_failure: bool = False
    condition: str | None = None
    estimated_cost: str = "unknown"
    estimated_duration_ms: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)
    # ── Runtime state (mutated by WorkflowExecutor) ───────────────────────────
    status: StepStatus = field(default=StepStatus.PENDING)
    attempts: int = 0
    output: str = ""
    error: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_ms: float = 0.0

    # ── Helpers ───────────────────────────────────────────────────────────────

    @property
    def is_done(self) -> bool:
        """``True`` when the step has reached a terminal state."""
        return self.status in (
            StepStatus.COMPLETED,
            StepStatus.FAILED,
            StepStatus.SKIPPED,
            StepStatus.CANCELLED,
        )

    @property
    def is_successful(self) -> bool:
        """``True`` when the step completed without error."""
        return self.status == StepStatus.COMPLETED

    @property
    def can_retry(self) -> bool:
        """``True`` if the step may be attempted again."""
        return (
            self.status == StepStatus.FAILED
            and self.retry_policy.retry_on_failure
            and self.attempts < self.retry_policy.effective_max_attempts
        )

    def mark_running(self) -> None:
        """Transition step to RUNNING state and record start time."""
        self.status = StepStatus.RUNNING
        self.started_at = datetime.now(timezone.utc)
        self.attempts += 1

    def mark_completed(self, output: str, duration_ms: float) -> None:
        """Transition step to COMPLETED state."""
        self.status = StepStatus.COMPLETED
        self.output = output
        self.duration_ms = duration_ms
        self.completed_at = datetime.now(timezone.utc)

    def mark_failed(self, error: str, duration_ms: float) -> None:
        """Transition step to FAILED state."""
        self.status = StepStatus.FAILED
        self.error = error
        self.duration_ms = duration_ms
        self.completed_at = datetime.now(timezone.utc)

    def mark_skipped(self, reason: str) -> None:
        """Transition step to SKIPPED state."""
        self.status = StepStatus.SKIPPED
        self.error = reason
        self.completed_at = datetime.now(timezone.utc)

    def mark_cancelled(self) -> None:
        """Transition step to CANCELLED state."""
        self.status = StepStatus.CANCELLED
        self.completed_at = datetime.now(timezone.utc)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "step_id": self.step_id,
            "tool_name": self.tool_name,
            "reason": self.reason,
            "parameters": self.parameters,
            "dependencies": list(self.dependencies),
            "retry_policy": self.retry_policy.to_dict(),
            "skip_on_dep_failure": self.skip_on_dep_failure,
            "condition": self.condition,
            "estimated_cost": self.estimated_cost,
            "estimated_duration_ms": self.estimated_duration_ms,
            "metadata": self.metadata,
            "status": self.status.name,
            "attempts": self.attempts,
            "output": self.output,
            "error": self.error,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "duration_ms": self.duration_ms,
        }

    def __repr__(self) -> str:
        return (
            f"<WorkflowStep id={self.step_id[:8]!r} "
            f"tool={self.tool_name!r} "
            f"status={self.status.name}>"
        )
