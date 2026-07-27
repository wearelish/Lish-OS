"""TaskExecutor — executes dispatched tasks via the assigned employee.

The TaskExecutor receives a :class:`~app.employees.dispatcher.DispatchSummary`
from the :class:`~app.employees.dispatcher.TaskDispatcher` and runs each
DISPATCHED task sequentially by:

1. Spawning (or reusing) the assigned employee via :class:`EmployeeManager`.
2. Calling ``employee.run(instruction)`` with the task description.
3. Capturing output, duration, status, errors, and retry count.
4. Returning a structured :class:`ExecutionSummary`.

The executor does **NOT** plan, dispatch, or decide which employee to use —
those concerns belong to the planner and dispatcher respectively.

Design
------
- ``execute(summary)``       — run all DISPATCHED tasks in a DispatchSummary.
- ``execute_one(result)``    — run a single DispatchResult in isolation.
- Configurable per-task retry with exponential back-off.
- Temporary employee instances are spawned per task and torn down after.
- Counters accumulate across calls for health reporting.

Usage::

    executor = TaskExecutor(employee_manager=manager, max_retries=2)

    planner    = TaskPlanner(...)
    dispatcher = TaskDispatcher(registry=registry)

    plan    = planner.plan("Build a website")
    summary = dispatcher.dispatch(plan)
    result  = await executor.execute(summary)

    print(result.is_fully_successful)
    for er in result.results:
        print(er.task_title, er.status.name, er.output[:80])
"""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum, auto
from typing import TYPE_CHECKING, Any

from app.core.logging import get_logger
from app.employees.dispatcher import DispatchResult, DispatchStatus, DispatchSummary

if TYPE_CHECKING:
    from app.employees.employee_manager import EmployeeManager

logger = get_logger(__name__)

# Retry defaults
_DEFAULT_MAX_RETRIES = 2
_DEFAULT_RETRY_DELAY = 1.0   # seconds; doubles each attempt


# ── Enums ─────────────────────────────────────────────────────────────────────


class ExecutionStatus(Enum):
    """Lifecycle status of a single task execution.

    Values
    ------
    PENDING   Task is queued but not yet started.
    RUNNING   Task is currently executing.
    SUCCESS   Task completed and the employee returned a successful result.
    FAILED    Task finished with an error (after all retries exhausted).
    SKIPPED   Task was not executed (dispatch was FAILED or SKIPPED).
    """

    PENDING = auto()
    RUNNING = auto()
    SUCCESS = auto()
    FAILED = auto()
    SKIPPED = auto()


# ── Value objects ─────────────────────────────────────────────────────────────


@dataclass
class ExecutionError:
    """Structured error produced when a task fails during execution.

    Attributes:
        code:       Machine-readable error code.
        message:    Human-readable description.
        task_id:    The task that failed.
        attempt:    Which attempt (1-indexed) raised this error.
        metadata:   Optional extra context.
    """

    code: str
    message: str
    task_id: str
    attempt: int = 1
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "task_id": self.task_id,
            "attempt": self.attempt,
            "metadata": self.metadata,
        }

    def __repr__(self) -> str:
        return (
            f"<ExecutionError code={self.code!r} "
            f"task={self.task_id!r} attempt={self.attempt}>"
        )


@dataclass
class ExecutionResult:
    """The execution outcome for a single dispatched task.

    Produced by :meth:`TaskExecutor.execute_one` for every task in the
    :class:`DispatchSummary`.

    Attributes:
        task_id:        ID of the originating :class:`EmployeeTask`.
        dispatch_task_id: task_id echoed from the :class:`DispatchResult`.
        status:         Final execution status.
        output:         Text output produced by the employee (empty on failure).
        employee_type:  The employee type that ran the task.
        employee_id:    Instance ID of the employee that ran the task.
        task_title:     Short title (copied from DispatchResult for convenience).
        task_description: Full description / instruction.
        duration_ms:    Wall-clock execution time in milliseconds.
        retries:        Number of retries performed (0 = first attempt succeeded).
        error:          Present if ``status == FAILED``; ``None`` otherwise.
        started_at:     UTC timestamp when execution began.
        completed_at:   UTC timestamp when execution ended.
        metadata:       Forwarded metadata from the dispatch result.
    """

    task_id: str
    dispatch_task_id: str
    status: ExecutionStatus
    output: str
    employee_type: str | None
    employee_id: str | None
    task_title: str
    task_description: str
    duration_ms: float = 0.0
    retries: int = 0
    error: ExecutionError | None = None
    started_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    completed_at: datetime | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def is_successful(self) -> bool:
        """``True`` if this task completed with SUCCESS status."""
        return self.status == ExecutionStatus.SUCCESS

    @property
    def is_failed(self) -> bool:
        """``True`` if this task ended with FAILED status."""
        return self.status == ExecutionStatus.FAILED

    @property
    def is_skipped(self) -> bool:
        """``True`` if this task was skipped (dispatch was not DISPATCHED)."""
        return self.status == ExecutionStatus.SKIPPED

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "task_id": self.task_id,
            "dispatch_task_id": self.dispatch_task_id,
            "status": self.status.name,
            "output": self.output,
            "employee_type": self.employee_type,
            "employee_id": self.employee_id,
            "task_title": self.task_title,
            "task_description": self.task_description,
            "duration_ms": self.duration_ms,
            "retries": self.retries,
            "error": self.error.to_dict() if self.error else None,
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "metadata": self.metadata,
        }

    def __repr__(self) -> str:
        return (
            f"<ExecutionResult task={self.task_id!r} "
            f"status={self.status.name} "
            f"employee={self.employee_type!r} "
            f"retries={self.retries}>"
        )


@dataclass
class ExecutionSummary:
    """Aggregate execution outcome for a full :class:`DispatchSummary`.

    Each DISPATCHED task in the summary maps to exactly one
    :class:`ExecutionResult`.  FAILED/SKIPPED dispatch results also produce
    SKIPPED ExecutionResults so the plan has complete coverage.

    Attributes:
        plan_id:      ID of the originating :class:`ExecutionPlan`.
        plan_goal:    The user's original goal string.
        results:      All per-task execution results in plan order.
        started_at:   UTC timestamp when execution began.
        completed_at: UTC timestamp when all tasks finished.
    """

    plan_id: str
    plan_goal: str
    results: list[ExecutionResult] = field(default_factory=list)
    started_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    completed_at: datetime | None = None

    # ── Derived properties ────────────────────────────────────────────────────

    @property
    def total_tasks(self) -> int:
        """Total number of tasks in this execution."""
        return len(self.results)

    @property
    def successful_count(self) -> int:
        """Tasks that completed with SUCCESS."""
        return sum(1 for r in self.results if r.status == ExecutionStatus.SUCCESS)

    @property
    def failed_count(self) -> int:
        """Tasks that ended with FAILED."""
        return sum(1 for r in self.results if r.status == ExecutionStatus.FAILED)

    @property
    def skipped_count(self) -> int:
        """Tasks that were SKIPPED."""
        return sum(1 for r in self.results if r.status == ExecutionStatus.SKIPPED)

    @property
    def is_fully_successful(self) -> bool:
        """``True`` if every task succeeded (no failures or skips)."""
        return (
            self.failed_count == 0
            and self.skipped_count == 0
            and self.total_tasks > 0
        )

    @property
    def total_duration_ms(self) -> float:
        """Sum of all individual task durations in milliseconds."""
        return sum(r.duration_ms for r in self.results)

    @property
    def errors(self) -> list[ExecutionError]:
        """All errors from failed tasks, in result order."""
        return [r.error for r in self.results if r.error is not None]

    def get_result(self, task_id: str) -> ExecutionResult | None:
        """Return the ExecutionResult for a specific task ID, or ``None``."""
        for r in self.results:
            if r.task_id == task_id or r.dispatch_task_id == task_id:
                return r
        return None

    def successful_results(self) -> list[ExecutionResult]:
        """Return only successfully completed results."""
        return [r for r in self.results if r.status == ExecutionStatus.SUCCESS]

    def failed_results(self) -> list[ExecutionResult]:
        """Return only failed results."""
        return [r for r in self.results if r.status == ExecutionStatus.FAILED]

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "plan_id": self.plan_id,
            "plan_goal": self.plan_goal,
            "total_tasks": self.total_tasks,
            "successful_count": self.successful_count,
            "failed_count": self.failed_count,
            "skipped_count": self.skipped_count,
            "is_fully_successful": self.is_fully_successful,
            "total_duration_ms": self.total_duration_ms,
            "errors": [e.to_dict() for e in self.errors],
            "results": [r.to_dict() for r in self.results],
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }

    def __repr__(self) -> str:
        return (
            f"<ExecutionSummary plan={self.plan_id!r} "
            f"total={self.total_tasks} "
            f"success={self.successful_count} "
            f"failed={self.failed_count}>"
        )


# ── Error codes ───────────────────────────────────────────────────────────────

_ERR_SPAWN_FAILED = "EMPLOYEE_SPAWN_FAILED"
_ERR_EXECUTION_FAILED = "TASK_EXECUTION_FAILED"
_ERR_MAX_RETRIES = "MAX_RETRIES_EXCEEDED"
_ERR_NOT_DISPATCHED = "TASK_NOT_DISPATCHED"
_ERR_NO_MANAGER = "EMPLOYEE_MANAGER_NOT_AVAILABLE"


# ── TaskExecutor ──────────────────────────────────────────────────────────────


class TaskExecutor:
    """Executes dispatched tasks by running them through assigned employees.

    The executor iterates the DISPATCHED results in a :class:`DispatchSummary`,
    spawns a temporary employee instance for each task via the
    :class:`EmployeeManager`, calls ``employee.run(instruction)``, and
    captures the result.

    Non-DISPATCHED results (FAILED or SKIPPED from the dispatcher) become
    SKIPPED :class:`ExecutionResult` entries so the summary has full coverage.

    Retry policy
    ------------
    On a transient runtime failure (any exception raised from ``employee.run()``
    except those indicating the employee itself is misconfigured), the executor
    waits ``retry_delay * 2^attempt`` seconds and tries again.  After
    ``max_retries`` exhausted attempts the task is marked FAILED.

    Args:
        employee_manager: :class:`EmployeeManager` used to spawn employees.
                          May be ``None`` before kernel initialization.
        max_retries:      Maximum retry attempts per task (0 = no retries).
        retry_delay:      Base delay in seconds between retries (doubled each time).
    """

    def __init__(
        self,
        employee_manager: "EmployeeManager | None" = None,
        max_retries: int = _DEFAULT_MAX_RETRIES,
        retry_delay: float = _DEFAULT_RETRY_DELAY,
    ) -> None:
        self._manager = employee_manager
        self._max_retries = max_retries
        self._retry_delay = retry_delay

        # Cumulative counters for health reporting
        self._executed_tasks: int = 0
        self._successful_tasks: int = 0
        self._failed_tasks: int = 0
        self._running_tasks: int = 0
        self._total_duration_ms: float = 0.0

    # ── Dependency injection ──────────────────────────────────────────────────

    def set_employee_manager(self, manager: "EmployeeManager") -> None:
        """Inject or replace the EmployeeManager.

        Args:
            manager: A fully initialised :class:`EmployeeManager`.
        """
        self._manager = manager
        logger.debug("task executor employee manager updated")

    # ── Public API ────────────────────────────────────────────────────────────

    async def execute(self, summary: DispatchSummary) -> ExecutionSummary:
        """Execute all DISPATCHED tasks in a DispatchSummary.

        Tasks with satisfied dependencies execute in parallel (gathered);
        tasks whose dependencies have not yet completed wait for the next
        wave.  Non-DISPATCHED results are converted to SKIPPED immediately
        and their IDs are treated as "completed" so dependent tasks are not
        permanently blocked.

        Plan-level caller context (``session_id``, ``tools_allowed``,
        ``metadata``) is read from ``summary.run_context`` and forwarded
        to every :meth:`execute_one` call so employees receive the full
        context that was present at instruction submission time.

        Args:
            summary: The :class:`DispatchSummary` to execute.

        Returns:
            An :class:`ExecutionSummary` with one :class:`ExecutionResult`
            per task in the dispatch summary, in dependency-resolved order.
        """
        exec_summary = ExecutionSummary(
            plan_id=summary.plan_id,
            plan_goal=summary.plan_goal,
        )

        # Extract plan-level caller context injected by the Orchestrator.
        run_context = summary.run_context
        session_id: str | None = run_context.get("session_id")
        tools_allowed: list[str] = run_context.get("tools_allowed") or []
        caller_metadata: dict[str, Any] = run_context.get("metadata") or {}

        logger.info(
            "execution started",
            plan_id=summary.plan_id,
            goal=summary.plan_goal[:80],
            total=summary.total_tasks,
            dispatched=summary.dispatched_count,
            session_id=session_id,
            tools_count=len(tools_allowed),
        )

        # Build an index for fast dependency lookup.
        # Maps dispatch_task_id → DispatchResult for all results.
        result_index: dict[str, DispatchResult] = {
            dr.task_id: dr for dr in summary.results
        }

        # Track which task IDs are done (succeeded, failed, or skipped)
        # so dependency gates can be evaluated.
        completed_ids: set[str] = set()

        # Preserve original plan order in the final results list.
        # We accumulate results into a dict keyed by task_id, then
        # re-order at the end.
        ordered_results: dict[str, ExecutionResult] = {}

        # Work through tasks in waves until every task is handled.
        remaining: list[DispatchResult] = list(summary.results)

        while remaining:
            # Identify tasks that are ready to run this wave:
            # all their dependencies are in completed_ids.
            ready_this_wave: list[DispatchResult] = []
            still_waiting: list[DispatchResult] = []

            for dr in remaining:
                deps_satisfied = all(
                    dep_id in completed_ids
                    for dep_id in dr.dependencies
                    # Ignore dependency IDs that aren't in this plan
                    # (they were completed before this dispatch batch).
                    if dep_id in result_index
                )
                if deps_satisfied:
                    ready_this_wave.append(dr)
                else:
                    still_waiting.append(dr)

            if not ready_this_wave:
                # Dependency cycle or external dependency — advance by
                # releasing remaining tasks as SKIPPED to avoid deadlock.
                logger.warning(
                    "execution deadlock detected — releasing remaining tasks as skipped",
                    plan_id=summary.plan_id,
                    stuck_tasks=[dr.task_id for dr in still_waiting],
                )
                for dr in still_waiting:
                    er = self._make_skipped(dr)
                    ordered_results[dr.task_id] = er
                    completed_ids.add(dr.task_id)
                break

            # Separate into DISPATCHED (run in parallel) vs others (skip immediately).
            to_run = [dr for dr in ready_this_wave if dr.status == DispatchStatus.DISPATCHED]
            to_skip = [dr for dr in ready_this_wave if dr.status != DispatchStatus.DISPATCHED]

            # Skip non-dispatched tasks first.
            for dr in to_skip:
                er = self._make_skipped(dr)
                ordered_results[dr.task_id] = er
                completed_ids.add(dr.task_id)

            # Run dispatched tasks in parallel.
            if to_run:
                wave_num = len(summary.results) - len(remaining) + 1
                logger.debug(
                    "executing wave",
                    plan_id=summary.plan_id,
                    wave=wave_num,
                    tasks=len(to_run),
                    parallel=len(to_run) > 1,
                )
                wave_results: list[ExecutionResult] = list(
                    await asyncio.gather(
                        *[
                            self.execute_one(
                                dr,
                                session_id=session_id,
                                tools_allowed=tools_allowed,
                                caller_metadata=caller_metadata,
                            )
                            for dr in to_run
                        ]
                    )
                )

                for er in wave_results:
                    ordered_results[er.dispatch_task_id] = er
                    completed_ids.add(er.dispatch_task_id)

                    # Update cumulative counters.
                    self._executed_tasks += 1
                    if er.is_successful:
                        self._successful_tasks += 1
                    else:
                        self._failed_tasks += 1
                    self._total_duration_ms += er.duration_ms

            remaining = still_waiting

        # Re-order results to match original plan order.
        exec_summary.results = [
            ordered_results[dr.task_id]
            for dr in summary.results
            if dr.task_id in ordered_results
        ]
        exec_summary.completed_at = datetime.now(timezone.utc)

        logger.info(
            "execution completed",
            plan_id=summary.plan_id,
            total=exec_summary.total_tasks,
            success=exec_summary.successful_count,
            failed=exec_summary.failed_count,
            skipped=exec_summary.skipped_count,
            duration_ms=round(exec_summary.total_duration_ms, 1),
        )
        return exec_summary

    async def execute_one(
        self,
        dispatch_result: DispatchResult,
        session_id: str | None = None,
        tools_allowed: list[str] | None = None,
        caller_metadata: dict[str, Any] | None = None,
    ) -> ExecutionResult:
        """Execute a single DISPATCHED task.

        Spawns a temporary employee instance, calls ``employee.run()``,
        retries on transient failures, then tears the instance down.

        If the dispatch result is not DISPATCHED, returns a SKIPPED result
        immediately.

        Args:
            dispatch_result:  A :class:`DispatchResult` from the dispatcher.
            session_id:       Session identifier for memory continuity,
                              forwarded from the originating Instruction.
                              When ``None`` a fresh UUID is generated so
                              each task attempt is independently addressable.
            tools_allowed:    Names of tools the employee may use.
                              Forwarded from the ToolManager via
                              :class:`DispatchSummary.run_context`.
                              Defaults to an empty list when not supplied.
            caller_metadata:  Arbitrary kwargs from ``Instruction.metadata``
                              forwarded as keyword arguments to
                              ``employee.run()``.  Defaults to empty dict.

        Returns:
            An :class:`ExecutionResult` describing the outcome.
        """
        if dispatch_result.status != DispatchStatus.DISPATCHED:
            return self._make_skipped(dispatch_result)

        if self._manager is None:
            return self._make_failed(
                dispatch_result=dispatch_result,
                code=_ERR_NO_MANAGER,
                message=(
                    "TaskExecutor has no EmployeeManager. "
                    "Ensure the executor has been initialized."
                ),
                attempt=1,
            )

        employee_type = dispatch_result.employee_type
        instruction = dispatch_result.task_description
        task_id = dispatch_result.task_id

        started_at = datetime.now(timezone.utc)
        t0 = time.monotonic()
        self._running_tasks += 1

        employee_instance = None
        last_error: Exception | None = None
        retries = 0

        try:
            # Spawn a fresh employee instance for this task
            try:
                employee_instance = await self._manager.start_employee(
                    type_name=employee_type,
                    name=f"{employee_type.capitalize()} (task {task_id[:8]})",
                )
            except Exception as exc:
                duration_ms = (time.monotonic() - t0) * 1000
                self._running_tasks -= 1
                logger.error(
                    "failed to spawn employee for task",
                    task_id=task_id,
                    employee_type=employee_type,
                    error=str(exc),
                )
                return self._make_failed(
                    dispatch_result=dispatch_result,
                    code=_ERR_SPAWN_FAILED,
                    message=f"Could not spawn employee {employee_type!r}: {exc}",
                    attempt=1,
                    duration_ms=duration_ms,
                    started_at=started_at,
                )

            employee_id = employee_instance.config.id

            # Retry loop
            for attempt in range(self._max_retries + 1):
                try:
                    task_result = await employee_instance.run(
                        instruction,
                        session_id=session_id or str(uuid.uuid4()),
                        task_id=task_id,
                        tools_allowed=tools_allowed or [],
                        **(caller_metadata or {}),
                    )
                    retries = attempt  # record how many attempts were needed
                    break  # Success — exit retry loop
                except Exception as exc:
                    last_error = exc
                    retries = attempt
                    if attempt < self._max_retries:
                        delay = self._retry_delay * (2 ** attempt)
                        logger.warning(
                            "task execution failed, retrying",
                            task_id=task_id,
                            employee_type=employee_type,
                            attempt=attempt + 1,
                            delay=delay,
                            error=str(exc),
                        )
                        # Restart the employee before retrying
                        try:
                            await employee_instance.start()
                        except Exception:
                            pass  # best-effort recovery
                        await asyncio.sleep(delay)
                    else:
                        # All retries exhausted
                        duration_ms = (time.monotonic() - t0) * 1000
                        self._running_tasks -= 1
                        logger.error(
                            "task failed after all retries",
                            task_id=task_id,
                            employee_type=employee_type,
                            retries=retries,
                            error=str(last_error),
                        )
                        return self._make_failed(
                            dispatch_result=dispatch_result,
                            code=_ERR_MAX_RETRIES,
                            message=(
                                f"Task {task_id!r} failed after "
                                f"{self._max_retries + 1} attempt(s): {last_error}"
                            ),
                            attempt=attempt + 1,
                            retries=retries,
                            duration_ms=duration_ms,
                            started_at=started_at,
                        )

            # task_result is bound here — run() succeeded
            duration_ms = (time.monotonic() - t0) * 1000
            self._running_tasks -= 1
            completed_at = datetime.now(timezone.utc)

            if task_result.success:
                status = ExecutionStatus.SUCCESS
                error = None
            else:
                # Employee ran but reported failure (e.g. no runtime)
                status = ExecutionStatus.FAILED
                error = ExecutionError(
                    code=_ERR_EXECUTION_FAILED,
                    message=task_result.error or "Employee reported failure.",
                    task_id=task_id,
                    attempt=retries + 1,
                )

            logger.info(
                "task execution result",
                task_id=task_id,
                employee_type=employee_type,
                status=status.name,
                duration_ms=round(duration_ms, 1),
                retries=retries,
            )

            return ExecutionResult(
                task_id=str(uuid.uuid4()),
                dispatch_task_id=task_id,
                status=status,
                output=task_result.output,
                employee_type=employee_type,
                employee_id=employee_id,
                task_title=dispatch_result.task_title,
                task_description=instruction,
                duration_ms=duration_ms,
                retries=retries,
                error=error,
                started_at=started_at,
                completed_at=completed_at,
                metadata={
                    "model_used": task_result.model_used,
                    "tokens_used": task_result.tokens_used,
                    **dispatch_result.metadata,
                },
            )

        finally:
            # Always clean up the temporary employee instance
            if employee_instance is not None:
                try:
                    await self._manager.stop_employee(employee_instance.config.id)
                except Exception:
                    pass  # best-effort cleanup

    # ── Health ────────────────────────────────────────────────────────────────

    async def health(self) -> dict[str, Any]:
        """Return a health summary for the executor.

        Returns:
            Dict compatible with the Kernel health report format.
        """
        avg_ms = (
            self._total_duration_ms / self._executed_tasks
            if self._executed_tasks > 0
            else 0.0
        )
        return {
            "status": "healthy",
            "executed_tasks": self._executed_tasks,
            "successful_tasks": self._successful_tasks,
            "failed_tasks": self._failed_tasks,
            "running_tasks": self._running_tasks,
            "average_execution_time_ms": round(avg_ms, 2),
        }

    # ── Private helpers ───────────────────────────────────────────────────────

    @staticmethod
    def _make_skipped(dispatch_result: DispatchResult) -> ExecutionResult:
        """Build a SKIPPED ExecutionResult for a non-dispatched task."""
        now = datetime.now(timezone.utc)
        reason = (
            dispatch_result.error.message
            if dispatch_result.error
            else f"Task was {dispatch_result.status.name} at dispatch time."
        )
        return ExecutionResult(
            task_id=str(uuid.uuid4()),
            dispatch_task_id=dispatch_result.task_id,
            status=ExecutionStatus.SKIPPED,
            output="",
            employee_type=dispatch_result.employee_type,
            employee_id=None,
            task_title=dispatch_result.task_title,
            task_description=dispatch_result.task_description,
            duration_ms=0.0,
            retries=0,
            error=ExecutionError(
                code=_ERR_NOT_DISPATCHED,
                message=reason,
                task_id=dispatch_result.task_id,
            ),
            started_at=now,
            completed_at=now,
            metadata=dict(dispatch_result.metadata),
        )

    @staticmethod
    def _make_failed(
        dispatch_result: DispatchResult,
        code: str,
        message: str,
        attempt: int = 1,
        retries: int = 0,
        duration_ms: float = 0.0,
        started_at: datetime | None = None,
    ) -> ExecutionResult:
        """Build a FAILED ExecutionResult."""
        now = datetime.now(timezone.utc)
        error = ExecutionError(
            code=code,
            message=message,
            task_id=dispatch_result.task_id,
            attempt=attempt,
        )
        logger.warning(
            "task execution failed",
            task_id=dispatch_result.task_id,
            code=code,
            message=message,
        )
        return ExecutionResult(
            task_id=str(uuid.uuid4()),
            dispatch_task_id=dispatch_result.task_id,
            status=ExecutionStatus.FAILED,
            output="",
            employee_type=dispatch_result.employee_type,
            employee_id=None,
            task_title=dispatch_result.task_title,
            task_description=dispatch_result.task_description,
            duration_ms=duration_ms,
            retries=retries,
            error=error,
            started_at=started_at or now,
            completed_at=now,
            metadata=dict(dispatch_result.metadata),
        )

    def __repr__(self) -> str:
        return (
            f"<TaskExecutor "
            f"executed={self._executed_tasks} "
            f"success={self._successful_tasks} "
            f"failed={self._failed_tasks} "
            f"running={self._running_tasks}>"
        )
