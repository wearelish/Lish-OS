"""Task planning domain models.

Defines the data structures used by the :class:`TaskPlanner` to represent
a structured execution plan for a user goal.

Classes
-------
TaskStatus    — lifecycle state of a single planned task.
TaskPriority  — importance level of a task within a plan.
EmployeeTask  — a single unit of work assigned to one employee type.
ExecutionPlan — an ordered collection of tasks with validation helpers.

Note on naming
--------------
``TaskStatus`` here describes planning-level task states (PENDING →
IN_PROGRESS → COMPLETED / FAILED / SKIPPED).  It is distinct from the
orchestrator's ``TaskStatus`` enum which describes submission-level
states (PENDING → EXECUTING → COMPLETED / FAILED).  Both can coexist
because they live in separate modules and serve different concerns.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum, auto
from typing import Any


# ── Enums ─────────────────────────────────────────────────────────────────────


class TaskStatus(Enum):
    """Lifecycle state of a single task within an ExecutionPlan.

    Transitions (managed by the future dispatcher/executor):
        PENDING     → IN_PROGRESS  (task started)
        IN_PROGRESS → COMPLETED    (task finished successfully)
        IN_PROGRESS → FAILED       (task raised an error)
        PENDING     → SKIPPED      (dependency failed; task bypassed)
        Any         → CANCELLED    (plan cancelled before task started)
    """

    PENDING = auto()       # Waiting for dependencies to complete
    IN_PROGRESS = auto()   # Currently being executed
    COMPLETED = auto()     # Finished successfully
    FAILED = auto()        # Finished with an error
    SKIPPED = auto()       # Bypassed because a dependency failed
    CANCELLED = auto()     # Plan was cancelled before this task ran


class TaskPriority(Enum):
    """Relative importance of a task within an ExecutionPlan.

    Higher-priority tasks should be surfaced to the executor first
    when multiple tasks are available to run.
    """

    LOW = 1
    MEDIUM = 5
    HIGH = 8
    CRITICAL = 10

    def __lt__(self, other: "TaskPriority") -> bool:
        return self.value < other.value

    def __le__(self, other: "TaskPriority") -> bool:
        return self.value <= other.value

    def __gt__(self, other: "TaskPriority") -> bool:
        return self.value > other.value

    def __ge__(self, other: "TaskPriority") -> bool:
        return self.value >= other.value


# ── EmployeeTask ──────────────────────────────────────────────────────────────


@dataclass
class EmployeeTask:
    """A single unit of work assigned to one employee type.

    Attributes:
        id:                   Unique task identifier (UUID string).
        title:                Short human-readable title.
        description:          Detailed description of what the employee must do.
        assigned_employee:    The registered employee type name (e.g. ``"researcher"``).
        priority:             Relative importance of this task.
        status:               Current lifecycle state.
        dependencies:         IDs of tasks that must complete before this one starts.
        estimated_duration:   Rough time estimate in minutes (0 = unknown).
        metadata:             Arbitrary extra data (category hints, tags, etc.).
        created_at:           UTC timestamp when the task was created.
        started_at:           UTC timestamp when execution began (``None`` if not started).
        completed_at:         UTC timestamp when execution finished (``None`` if not done).
    """

    title: str
    description: str
    assigned_employee: str
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    priority: TaskPriority = TaskPriority.MEDIUM
    status: TaskStatus = TaskStatus.PENDING
    dependencies: list[str] = field(default_factory=list)
    estimated_duration: int = 0          # minutes; 0 = unknown
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    started_at: datetime | None = None
    completed_at: datetime | None = None

    # ── Convenience helpers ───────────────────────────────────────────────────

    def is_ready(self, completed_ids: set[str]) -> bool:
        """Return ``True`` if all dependencies have completed.

        Args:
            completed_ids: Set of task IDs whose status is COMPLETED.

        Returns:
            ``True`` if this task's dependencies are all satisfied.
        """
        return all(dep in completed_ids for dep in self.dependencies)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation of this task."""
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "assigned_employee": self.assigned_employee,
            "priority": self.priority.name,
            "priority_value": self.priority.value,
            "status": self.status.name,
            "dependencies": list(self.dependencies),
            "estimated_duration": self.estimated_duration,
            "metadata": self.metadata,
            "created_at": self.created_at.isoformat(),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }

    def __repr__(self) -> str:
        return (
            f"<EmployeeTask id={self.id!r} "
            f"title={self.title!r} "
            f"employee={self.assigned_employee!r} "
            f"status={self.status.name}>"
        )


# ── ExecutionPlan ─────────────────────────────────────────────────────────────


@dataclass
class ExecutionPlan:
    """An ordered sequence of :class:`EmployeeTask` objects for a user goal.

    The plan is produced by :class:`~app.employees.planner.TaskPlanner`
    and consumed by the future dispatcher/executor.

    Attributes:
        id:          Unique plan identifier (UUID string).
        goal:        The original user goal string.
        tasks:       Ordered list of tasks to execute.
        category:    The goal category detected by the planner
                     (e.g. ``"website"``, ``"api"``, ``"research"``).
        metadata:    Arbitrary extra data attached at planning time.
        created_at:  UTC timestamp when the plan was created.
        is_valid:    Whether the plan passed validation (set by planner).
        errors:      Validation errors found during plan creation.
    """

    goal: str
    tasks: list[EmployeeTask] = field(default_factory=list)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    category: str = "unknown"
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    is_valid: bool = True
    errors: list[str] = field(default_factory=list)

    # ── Task access ───────────────────────────────────────────────────────────

    def get_task(self, task_id: str) -> EmployeeTask | None:
        """Return the task with the given ID, or ``None``."""
        for task in self.tasks:
            if task.id == task_id:
                return task
        return None

    def tasks_for_employee(self, employee_type: str) -> list[EmployeeTask]:
        """Return all tasks assigned to a specific employee type.

        Args:
            employee_type: The registered type name to filter by.

        Returns:
            List of matching tasks in plan order.
        """
        return [t for t in self.tasks if t.assigned_employee == employee_type]

    def ready_tasks(self, completed_ids: set[str] | None = None) -> list[EmployeeTask]:
        """Return tasks whose dependencies are all satisfied.

        Args:
            completed_ids: Set of completed task IDs.
                           Defaults to empty set (only no-dependency tasks).

        Returns:
            Tasks in PENDING status whose dependencies are met.
        """
        done = completed_ids or set()
        return [
            t for t in self.tasks
            if t.status == TaskStatus.PENDING and t.is_ready(done)
        ]

    def employee_sequence(self) -> list[str]:
        """Return the ordered list of assigned employee types (preserving order, no duplicates).

        Returns:
            e.g. ``["researcher", "designer", "developer", "ceo"]``
        """
        seen: set[str] = set()
        result: list[str] = []
        for task in self.tasks:
            if task.assigned_employee not in seen:
                result.append(task.assigned_employee)
                seen.add(task.assigned_employee)
        return result

    @property
    def total_tasks(self) -> int:
        """Total number of tasks in the plan."""
        return len(self.tasks)

    @property
    def estimated_total_duration(self) -> int:
        """Sum of all task estimated durations in minutes."""
        return sum(t.estimated_duration for t in self.tasks)

    # ── Serialisation ─────────────────────────────────────────────────────────

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation of the plan."""
        return {
            "id": self.id,
            "goal": self.goal,
            "category": self.category,
            "is_valid": self.is_valid,
            "errors": self.errors,
            "total_tasks": self.total_tasks,
            "estimated_total_duration": self.estimated_total_duration,
            "employee_sequence": self.employee_sequence(),
            "tasks": [t.to_dict() for t in self.tasks],
            "metadata": self.metadata,
            "created_at": self.created_at.isoformat(),
        }

    def __repr__(self) -> str:
        return (
            f"<ExecutionPlan id={self.id!r} "
            f"goal={self.goal!r} "
            f"category={self.category!r} "
            f"tasks={self.total_tasks} "
            f"valid={self.is_valid}>"
        )
