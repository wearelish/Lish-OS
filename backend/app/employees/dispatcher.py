"""TaskDispatcher — assigns ExecutionPlan tasks to registered employees.

The TaskDispatcher is the bridge between the :class:`TaskPlanner` and the
future executor.  Its sole responsibility is to validate each
:class:`~app.employees.task.EmployeeTask` in an
:class:`~app.employees.task.ExecutionPlan`, confirm that the assigned
employee type is registered, and produce a structured
:class:`DispatchResult` that the executor can consume directly.

The dispatcher does **NOT** execute tasks, spawn employee instances, call
runtimes, or manage state beyond tracking dispatch statistics.

Design
------
- ``dispatch(plan)``  — validates and annotates every task in the plan.
- ``dispatch_task()`` — validate and dispatch a single task in isolation.
- :class:`DispatchStatus` — outcome of dispatching a single task.
- :class:`DispatchError`  — structured error for a failed dispatch.
- :class:`DispatchResult` — result for one :class:`EmployeeTask`.
- :class:`DispatchSummary`— aggregate result for a whole :class:`ExecutionPlan`.

Usage::

    registry = EmployeeRegistry()
    registry.discover()

    dispatcher = TaskDispatcher(registry=registry)

    planner = TaskPlanner(registered_types=set(registry.list_types()))
    plan = planner.plan("Build me a SaaS landing page.")

    summary = dispatcher.dispatch(plan)
    print(summary.is_fully_dispatched)   # True when all tasks dispatched
    for result in summary.results:
        print(result.task_id, result.status.name, result.employee_type)
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum, auto
from typing import TYPE_CHECKING, Any

from app.core.logging import get_logger
from app.employees.task import EmployeeTask, ExecutionPlan

if TYPE_CHECKING:
    from app.employees.employee_registry import EmployeeRegistry

logger = get_logger(__name__)


# ── Enums ─────────────────────────────────────────────────────────────────────


class DispatchStatus(Enum):
    """Outcome of dispatching a single :class:`EmployeeTask`.

    Values
    ------
    DISPATCHED     The task is valid and ready for the executor to pick up.
    FAILED         The task could not be dispatched (validation error, unknown type).
    SKIPPED        The task was intentionally not dispatched (e.g. plan not valid).
    """

    DISPATCHED = auto()   # Task validated and queued for execution
    FAILED = auto()       # Dispatch failed — see DispatchError for details
    SKIPPED = auto()      # Task deliberately skipped (e.g. plan-level failure)


# ── Value objects ─────────────────────────────────────────────────────────────


@dataclass
class DispatchError:
    """Structured error produced when a task cannot be dispatched.

    Attributes:
        code:     Machine-readable error code (e.g. ``"UNKNOWN_EMPLOYEE_TYPE"``).
        message:  Human-readable description of what went wrong.
        task_id:  ID of the task that caused the error.
        metadata: Optional extra context (e.g. available types).
    """

    code: str
    message: str
    task_id: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "task_id": self.task_id,
            "metadata": self.metadata,
        }

    def __repr__(self) -> str:
        return f"<DispatchError code={self.code!r} task={self.task_id!r}>"


@dataclass
class DispatchResult:
    """The dispatch outcome for a single :class:`EmployeeTask`.

    Produced by :meth:`TaskDispatcher.dispatch_task` for each task in the
    plan.  The executor reads these results to know which employee type to
    instantiate and what instruction to pass.

    Attributes:
        task_id:       The ID of the dispatched :class:`EmployeeTask`.
        status:        Whether the task was dispatched, failed, or skipped.
        employee_type: The registered employee type name (``None`` if FAILED).
        employee_class_name: Python class name of the employee (for logging).
        task_title:    Short title of the task (copied for executor convenience).
        task_description: Full task description (the instruction for the employee).
        dependencies:  Task IDs this task depends on (copied from the task).
        error:         Present if ``status == FAILED``; ``None`` otherwise.
        dispatched_at: UTC timestamp when this result was produced.
        metadata:      Extra context forwarded from the task's metadata.
    """

    task_id: str
    status: DispatchStatus
    employee_type: str | None
    employee_class_name: str | None
    task_title: str
    task_description: str
    dependencies: list[str] = field(default_factory=list)
    error: DispatchError | None = None
    dispatched_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def is_dispatched(self) -> bool:
        """``True`` if this result represents a successfully dispatched task."""
        return self.status == DispatchStatus.DISPATCHED

    @property
    def is_failed(self) -> bool:
        """``True`` if this result represents a dispatch failure."""
        return self.status == DispatchStatus.FAILED

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "task_id": self.task_id,
            "status": self.status.name,
            "employee_type": self.employee_type,
            "employee_class_name": self.employee_class_name,
            "task_title": self.task_title,
            "task_description": self.task_description,
            "dependencies": list(self.dependencies),
            "error": self.error.to_dict() if self.error else None,
            "dispatched_at": self.dispatched_at.isoformat(),
            "metadata": self.metadata,
        }

    def __repr__(self) -> str:
        return (
            f"<DispatchResult task={self.task_id!r} "
            f"status={self.status.name} "
            f"employee={self.employee_type!r}>"
        )


@dataclass
class DispatchSummary:
    """Aggregate dispatch outcome for a whole :class:`ExecutionPlan`.

    Produced by :meth:`TaskDispatcher.dispatch`.  Each task in the plan
    maps to exactly one :class:`DispatchResult` entry.

    Attributes:
        plan_id:           ID of the dispatched :class:`ExecutionPlan`.
        plan_goal:         The original user goal string.
        results:           Ordered list of per-task dispatch results.
        dispatched_at:     UTC timestamp when the dispatch began.
        run_context:       Plan-level caller context forwarded from the
                           Orchestrator and threaded through to the executor.
                           Contains at minimum the keys produced by the
                           Orchestrator: ``session_id``, ``tools_allowed``,
                           and ``metadata`` (from ``Instruction.metadata``).
                           Defaults to empty dict when dispatched outside
                           the Orchestrator (e.g. in tests).
        is_fully_dispatched: ``True`` if every task was DISPATCHED.
        errors:            Summary of all dispatch errors.
    """

    plan_id: str
    plan_goal: str
    results: list[DispatchResult] = field(default_factory=list)
    dispatched_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    run_context: dict[str, Any] = field(default_factory=dict)

    # ── Derived properties ────────────────────────────────────────────────────

    @property
    def total_tasks(self) -> int:
        """Total tasks in this dispatch."""
        return len(self.results)

    @property
    def dispatched_count(self) -> int:
        """Number of tasks with DISPATCHED status."""
        return sum(1 for r in self.results if r.status == DispatchStatus.DISPATCHED)

    @property
    def failed_count(self) -> int:
        """Number of tasks with FAILED status."""
        return sum(1 for r in self.results if r.status == DispatchStatus.FAILED)

    @property
    def skipped_count(self) -> int:
        """Number of tasks with SKIPPED status."""
        return sum(1 for r in self.results if r.status == DispatchStatus.SKIPPED)

    @property
    def is_fully_dispatched(self) -> bool:
        """``True`` if every task was DISPATCHED successfully."""
        return self.failed_count == 0 and self.skipped_count == 0 and self.total_tasks > 0

    @property
    def errors(self) -> list[DispatchError]:
        """All errors from failed tasks, in task order."""
        return [r.error for r in self.results if r.error is not None]

    def get_result(self, task_id: str) -> DispatchResult | None:
        """Return the result for a specific task ID, or ``None``."""
        for result in self.results:
            if result.task_id == task_id:
                return result
        return None

    def dispatched_results(self) -> list[DispatchResult]:
        """Return only the successfully dispatched results."""
        return [r for r in self.results if r.status == DispatchStatus.DISPATCHED]

    def failed_results(self) -> list[DispatchResult]:
        """Return only the failed results."""
        return [r for r in self.results if r.status == DispatchStatus.FAILED]

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "plan_id": self.plan_id,
            "plan_goal": self.plan_goal,
            "total_tasks": self.total_tasks,
            "dispatched_count": self.dispatched_count,
            "failed_count": self.failed_count,
            "skipped_count": self.skipped_count,
            "is_fully_dispatched": self.is_fully_dispatched,
            "errors": [e.to_dict() for e in self.errors],
            "results": [r.to_dict() for r in self.results],
            "dispatched_at": self.dispatched_at.isoformat(),
            "run_context": self.run_context,
        }

    def __repr__(self) -> str:
        return (
            f"<DispatchSummary plan={self.plan_id!r} "
            f"total={self.total_tasks} "
            f"dispatched={self.dispatched_count} "
            f"failed={self.failed_count}>"
        )


# ── Error codes ───────────────────────────────────────────────────────────────

_ERR_UNKNOWN_EMPLOYEE = "UNKNOWN_EMPLOYEE_TYPE"
_ERR_EMPTY_TITLE = "EMPTY_TASK_TITLE"
_ERR_EMPTY_DESCRIPTION = "EMPTY_TASK_DESCRIPTION"
_ERR_EMPTY_EMPLOYEE = "EMPTY_EMPLOYEE_TYPE"
_ERR_INVALID_PLAN = "INVALID_PLAN"


# ── TaskDispatcher ────────────────────────────────────────────────────────────


class TaskDispatcher:
    """Validates ExecutionPlan tasks and prepares them for execution.

    The TaskDispatcher is injected with an :class:`EmployeeRegistry` at
    construction time.  Each call to :meth:`dispatch` iterates the tasks
    in a plan, validates each one, resolves the employee class, and
    produces a :class:`DispatchSummary` ready for the executor.

    The dispatcher is intentionally **stateless per dispatch** — it does
    not hold plan state between calls.  Counters (``dispatched_plans``,
    ``dispatched_tasks``, ``failed_dispatches``) accumulate across calls
    for health reporting.

    Args:
        registry: The :class:`EmployeeRegistry` to resolve employee types
                  from.  May be ``None`` before kernel initialization; all
                  dispatch calls will fail gracefully until it is set.
    """

    def __init__(self, registry: "EmployeeRegistry | None" = None) -> None:
        self._registry = registry
        self._dispatched_plans: int = 0
        self._dispatched_tasks: int = 0
        self._failed_dispatches: int = 0

    # ── Dependency injection ──────────────────────────────────────────────────

    def set_registry(self, registry: "EmployeeRegistry") -> None:
        """Inject or update the EmployeeRegistry.

        Args:
            registry: A fully initialised :class:`EmployeeRegistry`.
        """
        self._registry = registry
        logger.debug(
            "task dispatcher registry updated",
            types=registry.list_types(),
        )

    # ── Public API ────────────────────────────────────────────────────────────

    def dispatch(
        self,
        plan: ExecutionPlan,
        run_context: dict[str, Any] | None = None,
    ) -> DispatchSummary:
        """Dispatch all tasks in an ExecutionPlan.

        Steps for each task:
        1. Validate required fields (title, description, employee type).
        2. Confirm the employee type is registered in the EmployeeRegistry.
        3. Resolve the employee class name.
        4. Produce a :class:`DispatchResult`.

        If the plan itself is marked invalid (``plan.is_valid == False``),
        all tasks are SKIPPED with a plan-level error.

        Args:
            plan:        The :class:`ExecutionPlan` to dispatch.
            run_context: Optional plan-level caller context (session_id,
                         tools_allowed, metadata) passed through from the
                         Orchestrator.  Stored on the returned
                         :class:`DispatchSummary` and forwarded to the
                         executor.  Defaults to an empty dict.

        Returns:
            A :class:`DispatchSummary` with one result per task.
        """
        logger.info(
            "dispatching plan",
            plan_id=plan.id,
            goal=plan.goal[:80],
            tasks=plan.total_tasks,
            is_valid=plan.is_valid,
        )

        summary = DispatchSummary(
            plan_id=plan.id,
            plan_goal=plan.goal,
            run_context=dict(run_context) if run_context else {},
        )

        # If the plan failed validation, skip all tasks
        if not plan.is_valid:
            for task in plan.tasks:
                result = self._make_skipped(
                    task=task,
                    reason=f"Plan {plan.id!r} is invalid: {'; '.join(plan.errors)}",
                )
                summary.results.append(result)
                self._failed_dispatches += 1
            logger.warning(
                "plan dispatch skipped — plan is invalid",
                plan_id=plan.id,
                errors=plan.errors,
            )
            self._dispatched_plans += 1
            return summary

        # Dispatch each task individually
        for task in plan.tasks:
            result = self.dispatch_task(task)
            summary.results.append(result)
            if result.is_dispatched:
                self._dispatched_tasks += 1
            else:
                self._failed_dispatches += 1

        self._dispatched_plans += 1

        logger.info(
            "plan dispatched",
            plan_id=plan.id,
            total=summary.total_tasks,
            dispatched=summary.dispatched_count,
            failed=summary.failed_count,
            is_fully_dispatched=summary.is_fully_dispatched,
        )
        return summary

    def dispatch_task(self, task: EmployeeTask) -> DispatchResult:
        """Validate and dispatch a single :class:`EmployeeTask`.

        Validation checks (in order):
        1. ``title`` is non-empty.
        2. ``description`` is non-empty.
        3. ``assigned_employee`` is non-empty.
        4. ``assigned_employee`` is registered in the EmployeeRegistry.

        Args:
            task: The task to dispatch.

        Returns:
            A :class:`DispatchResult` with DISPATCHED or FAILED status.
        """
        # 1. Non-empty title
        if not task.title.strip():
            return self._make_failed(
                task=task,
                code=_ERR_EMPTY_TITLE,
                message=f"Task {task.id!r} has an empty title.",
            )

        # 2. Non-empty description
        if not task.description.strip():
            return self._make_failed(
                task=task,
                code=_ERR_EMPTY_DESCRIPTION,
                message=f"Task {task.id!r} has an empty description.",
            )

        # 3. Non-empty employee type
        if not task.assigned_employee.strip():
            return self._make_failed(
                task=task,
                code=_ERR_EMPTY_EMPLOYEE,
                message=f"Task {task.id!r} has no assigned employee type.",
            )

        # 4. Employee type registered
        if self._registry is None:
            return self._make_failed(
                task=task,
                code=_ERR_UNKNOWN_EMPLOYEE,
                message=(
                    f"Task {task.id!r}: EmployeeRegistry is not available. "
                    "Ensure TaskDispatcher has been initialized."
                ),
            )

        if not self._registry.is_type_registered(task.assigned_employee):
            available = self._registry.list_types()
            return self._make_failed(
                task=task,
                code=_ERR_UNKNOWN_EMPLOYEE,
                message=(
                    f"Task {task.id!r}: employee type {task.assigned_employee!r} "
                    f"is not registered. Available: {available}"
                ),
                metadata={"available_types": available},
            )

        # Resolve class name for the executor
        try:
            cls = self._registry.get_type(task.assigned_employee)
            class_name = cls.__name__
        except KeyError:
            class_name = None

        logger.debug(
            "task dispatched",
            task_id=task.id,
            employee=task.assigned_employee,
            title=task.title,
        )

        return DispatchResult(
            task_id=task.id,
            status=DispatchStatus.DISPATCHED,
            employee_type=task.assigned_employee,
            employee_class_name=class_name,
            task_title=task.title,
            task_description=task.description,
            dependencies=list(task.dependencies),
            metadata=dict(task.metadata),
        )

    # ── Health ────────────────────────────────────────────────────────────────

    async def health(self) -> dict[str, Any]:
        """Return a health summary for the dispatcher.

        Includes cumulative counters and the current registered type list.

        Returns:
            Dict compatible with the Kernel health report.
        """
        registered_types = (
            self._registry.list_types() if self._registry is not None else []
        )
        return {
            "status": "healthy",
            "dispatched_plans": self._dispatched_plans,
            "dispatched_tasks": self._dispatched_tasks,
            "failed_dispatches": self._failed_dispatches,
            "registered_employee_types": registered_types,
        }

    # ── Private helpers ───────────────────────────────────────────────────────

    @staticmethod
    def _make_failed(
        task: EmployeeTask,
        code: str,
        message: str,
        metadata: dict[str, Any] | None = None,
    ) -> DispatchResult:
        """Build a FAILED DispatchResult."""
        error = DispatchError(
            code=code,
            message=message,
            task_id=task.id,
            metadata=metadata or {},
        )
        logger.warning(
            "task dispatch failed",
            task_id=task.id,
            code=code,
            message=message,
        )
        return DispatchResult(
            task_id=task.id,
            status=DispatchStatus.FAILED,
            employee_type=None,
            employee_class_name=None,
            task_title=task.title,
            task_description=task.description,
            dependencies=list(task.dependencies),
            error=error,
            metadata=dict(task.metadata),
        )

    @staticmethod
    def _make_skipped(
        task: EmployeeTask,
        reason: str,
    ) -> DispatchResult:
        """Build a SKIPPED DispatchResult."""
        error = DispatchError(
            code=_ERR_INVALID_PLAN,
            message=reason,
            task_id=task.id,
        )
        return DispatchResult(
            task_id=task.id,
            status=DispatchStatus.SKIPPED,
            employee_type=task.assigned_employee or None,
            employee_class_name=None,
            task_title=task.title,
            task_description=task.description,
            dependencies=list(task.dependencies),
            error=error,
            metadata=dict(task.metadata),
        )

    def __repr__(self) -> str:
        types = self._registry.list_types() if self._registry else []
        return (
            f"<TaskDispatcher "
            f"plans={self._dispatched_plans} "
            f"tasks={self._dispatched_tasks} "
            f"failed={self._failed_dispatches} "
            f"types={types}>"
        )
