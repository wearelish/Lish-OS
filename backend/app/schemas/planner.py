"""Pydantic schemas for the Planner V2 API layer.

These are the HTTP-facing data shapes for execution plans produced by the
:class:`~app.employees.planner.TaskPlanner`.  Business logic lives in the
planner/executor; these are pure serialisation contracts.

Enums
-----
PlanTaskStatus    — API-level lifecycle state of a single planned task.
PlanTaskPriority  — API-level importance level of a task within a plan.

Schemas
-------
PlanTaskSchema    — a single unit of work assigned to one employee type.
ExecutionPlanSchema — an ordered collection of tasks for a user goal.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import Field

from app.schemas.base import BaseSchema


# ── Enums ─────────────────────────────────────────────────────────────────────


class PlanTaskStatus(str, Enum):
    """Lifecycle state of a single task within an ExecutionPlan.

    Mirrors :class:`~app.employees.task.TaskStatus` but uses ``str`` as a
    mixin so values serialise as plain strings in JSON responses.

    Transitions (managed by the future dispatcher/executor)::

        PENDING     → IN_PROGRESS  (task started)
        IN_PROGRESS → COMPLETED    (task finished successfully)
        IN_PROGRESS → FAILED       (task raised an error)
        PENDING     → SKIPPED      (dependency failed; task bypassed)
        Any         → CANCELLED    (plan cancelled before task ran)
    """

    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    CANCELLED = "CANCELLED"


class PlanTaskPriority(str, Enum):
    """Relative importance of a task within an ExecutionPlan.

    Mirrors :class:`~app.employees.task.TaskPriority` as a ``str`` enum so
    values serialise as human-readable labels in JSON responses.

    Higher-priority tasks should be surfaced to the executor first when
    multiple tasks are available to run.
    """

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


# ── Task schema ───────────────────────────────────────────────────────────────


class PlanTaskSchema(BaseSchema):
    """A single unit of work assigned to one employee type.

    This is the API representation of
    :class:`~app.employees.task.EmployeeTask`.
    """

    id: str = Field(description="Unique task identifier (UUID string).")
    title: str = Field(description="Short human-readable title.")
    description: str = Field(
        description="Detailed description of what the employee must do."
    )
    assigned_employee: str = Field(
        description=(
            "Registered employee type name that will execute this task "
            "(e.g. ``'researcher'``, ``'developer'``)."
        )
    )
    priority: PlanTaskPriority = Field(
        default=PlanTaskPriority.MEDIUM,
        description="Relative importance of this task within the plan.",
    )
    status: PlanTaskStatus = Field(
        default=PlanTaskStatus.PENDING,
        description="Current lifecycle state of this task.",
    )
    dependencies: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of tasks that must reach COMPLETED status before this "
            "task may start."
        ),
    )


# ── Plan schema ───────────────────────────────────────────────────────────────


class ExecutionPlanSchema(BaseSchema):
    """An ordered sequence of tasks produced by the planner for a user goal.

    This is the API representation of
    :class:`~app.employees.task.ExecutionPlan`.
    """

    id: str = Field(description="Unique plan identifier (UUID string).")
    goal: str = Field(description="The original user goal that triggered planning.")
    summary: str = Field(
        default="",
        description=(
            "Human-readable summary of the plan — what will be done and why."
        ),
    )
    tasks: list[PlanTaskSchema] = Field(
        default_factory=list,
        description="Ordered list of tasks to execute.",
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Arbitrary extra data attached at planning time "
            "(e.g. category hints, model used, planner version)."
        ),
    )
    created_at: datetime = Field(
        description="UTC timestamp when this plan was created."
    )
