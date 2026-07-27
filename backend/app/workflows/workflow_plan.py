"""WorkflowPlan — an ordered, dependency-tracked sequence of tool steps.

A WorkflowPlan is produced by :class:`~app.workflows.workflow_builder.WorkflowBuilder`
and consumed by :class:`~app.workflows.workflow_executor.WorkflowExecutor`.

Classes
-------
WorkflowPlan — container for WorkflowSteps with dependency helpers.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.workflows.workflow_step import StepStatus, WorkflowStep


@dataclass
class WorkflowPlan:
    """An ordered sequence of :class:`WorkflowStep` objects for a given task.

    Attributes:
        plan_id:     Unique identifier (UUID string).
        task:        The original task description this plan was built for.
        steps:       Ordered list of steps.
        metadata:    Arbitrary extra data (tool scores, selection reasons…).
        created_at:  UTC timestamp when this plan was created.
    """

    task: str
    steps: list[WorkflowStep] = field(default_factory=list)
    plan_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    # ── Introspection ─────────────────────────────────────────────────────────

    @property
    def total_steps(self) -> int:
        """Total number of steps in the plan."""
        return len(self.steps)

    @property
    def completed_steps(self) -> int:
        """Steps that reached COMPLETED status."""
        return sum(1 for s in self.steps if s.status == StepStatus.COMPLETED)

    @property
    def failed_steps(self) -> int:
        """Steps that reached FAILED status."""
        return sum(1 for s in self.steps if s.status == StepStatus.FAILED)

    @property
    def skipped_steps(self) -> int:
        """Steps that were SKIPPED."""
        return sum(1 for s in self.steps if s.status == StepStatus.SKIPPED)

    @property
    def is_complete(self) -> bool:
        """``True`` when every step has reached a terminal state."""
        return all(s.is_done for s in self.steps)

    @property
    def is_successful(self) -> bool:
        """``True`` when every step completed without failure."""
        return (
            self.is_complete
            and self.failed_steps == 0
            and self.skipped_steps == 0
            and self.total_steps > 0
        )

    @property
    def total_duration_ms(self) -> float:
        """Sum of all individual step durations in milliseconds."""
        return sum(s.duration_ms for s in self.steps)

    # ── Step access ───────────────────────────────────────────────────────────

    def get_step(self, step_id: str) -> WorkflowStep | None:
        """Return the step with the given ID, or ``None``."""
        for step in self.steps:
            if step.step_id == step_id:
                return step
        return None

    def ready_steps(self, completed_ids: set[str] | None = None) -> list[WorkflowStep]:
        """Return steps whose dependencies are all satisfied.

        A step is "ready" when:
        - Its status is PENDING.
        - Every step_id in its ``dependencies`` list is in ``completed_ids``.

        Args:
            completed_ids: Set of step IDs that have reached COMPLETED.
                           Defaults to an empty set.

        Returns:
            Steps ready to execute, in plan order.
        """
        done = completed_ids or set()
        result: list[WorkflowStep] = []
        for step in self.steps:
            if step.status != StepStatus.PENDING:
                continue
            if all(dep_id in done for dep_id in step.dependencies):
                result.append(step)
        return result

    def dependency_graph(self) -> dict[str, list[str]]:
        """Return the dependency graph as ``{step_id: [dep_step_id, …]}``.

        Useful for visualisation and debugging.
        """
        return {s.step_id: list(s.dependencies) for s in self.steps}

    def tool_usage_summary(self) -> dict[str, int]:
        """Return a ``{tool_name: invocation_count}`` summary."""
        counts: dict[str, int] = {}
        for step in self.steps:
            counts[step.tool_name] = counts.get(step.tool_name, 0) + 1
        return counts

    # ── Serialisation ─────────────────────────────────────────────────────────

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "plan_id": self.plan_id,
            "task": self.task,
            "total_steps": self.total_steps,
            "completed_steps": self.completed_steps,
            "failed_steps": self.failed_steps,
            "skipped_steps": self.skipped_steps,
            "is_complete": self.is_complete,
            "is_successful": self.is_successful,
            "total_duration_ms": self.total_duration_ms,
            "tool_usage": self.tool_usage_summary(),
            "dependency_graph": self.dependency_graph(),
            "metadata": self.metadata,
            "created_at": self.created_at.isoformat(),
            "steps": [s.to_dict() for s in self.steps],
        }

    def __repr__(self) -> str:
        return (
            f"<WorkflowPlan id={self.plan_id[:8]!r} "
            f"task={self.task[:40]!r} "
            f"steps={self.total_steps} "
            f"done={self.is_complete}>"
        )
