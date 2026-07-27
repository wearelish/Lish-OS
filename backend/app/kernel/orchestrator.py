"""Kernel orchestrator — task routing and execution planning.

The Orchestrator is the brain of the Kernel.  When an instruction
arrives it routes it through the workforce pipeline:

1. TaskPlanner   — decomposes the instruction into an ExecutionPlan.
2. TaskDispatcher — validates each task and prepares a DispatchSummary.
3. TaskExecutor  — runs each dispatched task via the EmployeeManager.
4. Adapter       — converts ExecutionSummary → ExecutionResult.

Architecture
------------
Instruction
    ↓
Orchestrator.submit()
    ↓ TaskPlanner.plan(instruction.content)
    ↓ TaskDispatcher.dispatch(plan)
    ↓ TaskExecutor.execute(dispatch_summary)
    ↓ _adapt_summary()
    ↓
ExecutionResult

Usage::

    from app.kernel.orchestrator import Orchestrator, Instruction

    orchestrator = Orchestrator(
        employee_registry=...,
        runtime_manager=...,
        memory_manager=...,
        tool_manager=...,
    )
    # Pipeline components must be injected before submit() is called:
    orchestrator.set_task_planner(planner)
    orchestrator.set_task_dispatcher(dispatcher)
    orchestrator.set_task_executor(executor)

    result = await orchestrator.submit(
        Instruction(content="Build a competitor analysis report.")
    )
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum, auto
from typing import TYPE_CHECKING, Any

from app.core.logging import get_logger

if TYPE_CHECKING:
    from app.employees.aggregator import AggregatedResult, ResultAggregator
    from app.employees.dispatcher import TaskDispatcher
    from app.employees.employee_manager import EmployeeManager
    from app.employees.employee_registry import EmployeeRegistry
    from app.employees.executor import TaskExecutor
    from app.employees.planner import TaskPlanner
    from app.memory.memory_manager import MemoryManager
    from app.runtime.runtime_manager import RuntimeManager
    from app.tools.tool_manager import ToolManager

logger = get_logger(__name__)


# ── Value objects ─────────────────────────────────────────────────────────────


class TaskStatus(Enum):
    """Lifecycle status of a single submitted task."""

    PENDING = auto()
    PLANNING = auto()
    EXECUTING = auto()
    COMPLETED = auto()
    FAILED = auto()
    CANCELLED = auto()


@dataclass
class Instruction:
    """An instruction submitted to the Orchestrator for execution.

    Attributes:
        content:       The natural-language task description.
        employee_type: The registered employee type to handle this task.
                       ``None`` lets the Orchestrator choose automatically.
        session_id:    Optional session identifier for memory continuity.
        priority:      Integer priority (higher = more urgent). Default 5.
        metadata:      Arbitrary caller-supplied context.
        id:            Auto-generated UUID for tracing.
        created_at:    UTC creation timestamp.
    """

    content: str
    employee_type: str | None = None
    session_id: str | None = None
    priority: int = 5
    metadata: dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    created_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


@dataclass
class ExecutionPlan:
    """The Orchestrator's resolved plan before execution begins.

    Attributes:
        instruction_id:  Back-reference to the originating Instruction.
        employee_type:   Resolved employee type name.
        runtime_name:    Resolved runtime name (e.g. ``"ollama"``).
        tool_names:      Names of tools made available for this task.
        memory_context:  Serialised memory context (recent messages, facts).
        metadata:        Extra planning metadata.
    """

    instruction_id: str
    employee_type: str
    runtime_name: str
    tool_names: list[str] = field(default_factory=list)
    memory_context: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ExecutionResult:
    """The outcome of a completed (or failed) task.

    Attributes:
        instruction_id: Back-reference to the originating Instruction.
        status:         Final task status.
        output:         Text output produced by the employee.
        error:          Error message if ``status == FAILED``.
        duration_ms:    Wall-clock execution time in milliseconds.
        metadata:       Additional result metadata.
    """

    instruction_id: str
    status: TaskStatus
    output: str = ""
    error: str | None = None
    duration_ms: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


# ── Orchestrator ──────────────────────────────────────────────────────────────


class Orchestrator:
    """Routes instructions through the workforce pipeline.

    All subsystems are optional at construction.  Any subsystem that is
    ``None`` when ``submit()`` is called causes ``NotReadyError`` to be
    raised immediately.  Kernel.initialize() injects all eight required
    dependencies before the Orchestrator is used.

    Args:
        employee_registry: Registry of available employee types.
        employee_manager:  Manages employee instance lifecycle.
        runtime_manager:   Manages inference runtimes.
        memory_manager:    Manages memory providers.
        tool_manager:      Manages available tools.
    """

    class NotReadyError(RuntimeError):
        """Raised when the Orchestrator is used before initialisation."""

    def __init__(
        self,
        employee_registry: "EmployeeRegistry | None" = None,
        employee_manager: "EmployeeManager | None" = None,
        runtime_manager: "RuntimeManager | None" = None,
        memory_manager: "MemoryManager | None" = None,
        tool_manager: "ToolManager | None" = None,
    ) -> None:
        self._employee_registry = employee_registry
        self._employee_manager = employee_manager
        self._runtime_manager = runtime_manager
        self._memory_manager = memory_manager
        self._tool_manager = tool_manager
        self._task_planner: TaskPlanner | None = None
        self._task_dispatcher: TaskDispatcher | None = None
        self._task_executor: TaskExecutor | None = None
        self._result_aggregator: ResultAggregator | None = None
        self._active_tasks: dict[str, TaskStatus] = {}

    # ── Dependency injection ──────────────────────────────────────────────────

    def set_employee_registry(self, registry: "EmployeeRegistry") -> None:
        """Inject the employee registry (called by Kernel during init)."""
        self._employee_registry = registry

    def set_employee_manager(self, manager: "EmployeeManager") -> None:
        """Inject the employee manager (called by Kernel during init)."""
        self._employee_manager = manager

    def set_runtime_manager(self, manager: "RuntimeManager") -> None:
        """Inject the runtime manager (called by Kernel during init)."""
        self._runtime_manager = manager

    def set_memory_manager(self, manager: "MemoryManager") -> None:
        """Inject the memory manager (called by Kernel during init)."""
        self._memory_manager = manager

    def set_tool_manager(self, manager: "ToolManager") -> None:
        """Inject the tool manager (called by Kernel during init)."""
        self._tool_manager = manager

    def set_task_planner(self, planner: "TaskPlanner") -> None:
        """Inject the task planner (called by Kernel during init)."""
        self._task_planner = planner

    def set_task_dispatcher(self, dispatcher: "TaskDispatcher") -> None:
        """Inject the task dispatcher (called by Kernel during init)."""
        self._task_dispatcher = dispatcher

    def set_task_executor(self, executor: "TaskExecutor") -> None:
        """Inject the task executor (called by Kernel during init)."""
        self._task_executor = executor

    def set_result_aggregator(self, aggregator: "ResultAggregator") -> None:
        """Inject the result aggregator (called by Kernel during init)."""
        self._result_aggregator = aggregator

    # ── Public API ────────────────────────────────────────────────────────────

    async def submit(self, instruction: Instruction) -> ExecutionResult:
        """Submit an instruction for execution through the workforce pipeline.

        Execution flow:
            PENDING  → TaskPlanner.plan(instruction.content)
            PLANNING → TaskDispatcher.dispatch(plan)
            PLANNING → TaskExecutor.execute(dispatch_summary)
            EXECUTING→ _adapt_summary() → ExecutionResult

        Args:
            instruction: The task to execute.

        Returns:
            An :class:`ExecutionResult` describing the outcome.

        Raises:
            NotReadyError: If any required subsystem — including
                           task_planner, task_dispatcher, task_executor —
                           has not been injected yet.
        """
        import time

        self._require_ready()

        logger.info(
            "instruction submitted",
            instruction_id=instruction.id,
            employee_type=instruction.employee_type,
            session_id=instruction.session_id,
            priority=instruction.priority,
        )

        self._active_tasks[instruction.id] = TaskStatus.PENDING
        start_ns = time.monotonic_ns()

        # ── Step 1: Plan ──────────────────────────────────────────────────────
        self._active_tasks[instruction.id] = TaskStatus.PLANNING
        try:
            workforce_plan = self._task_planner.plan(instruction.content)  # type: ignore[union-attr]
        except Exception as exc:
            elapsed_ms = (time.monotonic_ns() - start_ns) / 1_000_000
            logger.error(
                "planning failed",
                instruction_id=instruction.id,
                error=str(exc),
                exc_info=True,
            )
            result = ExecutionResult(
                instruction_id=instruction.id,
                status=TaskStatus.FAILED,
                error=f"Planning failed: {exc}",
                duration_ms=elapsed_ms,
            )
            self._active_tasks[instruction.id] = result.status
            return result

        logger.info(
            "plan created",
            instruction_id=instruction.id,
            plan_id=workforce_plan.id,
            tasks=workforce_plan.total_tasks,
            category=workforce_plan.category,
            is_valid=workforce_plan.is_valid,
        )

        # ── Step 2: Dispatch ──────────────────────────────────────────────────
        try:
            dispatch_summary = self._task_dispatcher.dispatch(  # type: ignore[union-attr]
                workforce_plan,
                run_context={
                    "session_id": instruction.session_id,
                    "tools_allowed": self._tool_manager.list_tools(),  # type: ignore[union-attr]
                    "metadata": instruction.metadata,
                },
            )
        except Exception as exc:
            elapsed_ms = (time.monotonic_ns() - start_ns) / 1_000_000
            logger.error(
                "dispatch failed",
                instruction_id=instruction.id,
                plan_id=workforce_plan.id,
                error=str(exc),
                exc_info=True,
            )
            result = ExecutionResult(
                instruction_id=instruction.id,
                status=TaskStatus.FAILED,
                error=f"Dispatch failed: {exc}",
                duration_ms=elapsed_ms,
                metadata={"plan_id": workforce_plan.id},
            )
            self._active_tasks[instruction.id] = result.status
            return result

        logger.info(
            "dispatch complete",
            instruction_id=instruction.id,
            plan_id=workforce_plan.id,
            dispatched=dispatch_summary.dispatched_count,
            failed=dispatch_summary.failed_count,
        )

        # ── Step 3: Execute ───────────────────────────────────────────────────
        self._active_tasks[instruction.id] = TaskStatus.EXECUTING
        try:
            exec_summary = await self._task_executor.execute(dispatch_summary)  # type: ignore[union-attr]
        except Exception as exc:
            elapsed_ms = (time.monotonic_ns() - start_ns) / 1_000_000
            logger.error(
                "execution failed",
                instruction_id=instruction.id,
                plan_id=workforce_plan.id,
                error=str(exc),
                exc_info=True,
            )
            result = ExecutionResult(
                instruction_id=instruction.id,
                status=TaskStatus.FAILED,
                error=f"Execution failed: {exc}",
                duration_ms=elapsed_ms,
                metadata={"plan_id": workforce_plan.id},
            )
            self._active_tasks[instruction.id] = result.status
            return result

        elapsed_ms = (time.monotonic_ns() - start_ns) / 1_000_000

        # ── Step 4: Adapt ExecutionSummary → ExecutionResult ──────────────────
        result = self._adapt_summary(
            instruction_id=instruction.id,
            workforce_plan=workforce_plan,
            exec_summary=exec_summary,
            duration_ms=elapsed_ms,
        )
        self._active_tasks[instruction.id] = result.status
        logger.info(
            "instruction result",
            instruction_id=instruction.id,
            status=result.status.name,
            duration_ms=round(result.duration_ms, 1),
        )
        return result

    async def plan(self, instruction: Instruction) -> ExecutionPlan:
        """Resolve a dry-run plan for an instruction without executing it.

        Useful for previews, testing, and logging.  Uses the Orchestrator's
        own lightweight ExecutionPlan dataclass (not the workforce
        task.ExecutionPlan), resolving employee type, runtime, and tools.

        Args:
            instruction: The instruction to plan.

        Returns:
            An :class:`ExecutionPlan` showing what would be executed.
        """
        self._require_ready()

        assert self._employee_registry is not None
        assert self._runtime_manager is not None
        assert self._tool_manager is not None

        employee_type = instruction.employee_type
        if employee_type is None:
            available = self._employee_registry.list_types()
            employee_type = available[0] if available else "unknown"

        default_runtime = self._runtime_manager.default_runtime_name or "unknown"
        tool_names = self._tool_manager.list_tools()

        orch_plan = ExecutionPlan(
            instruction_id=instruction.id,
            employee_type=employee_type,
            runtime_name=default_runtime,
            tool_names=tool_names,
        )
        logger.debug(
            "execution plan resolved",
            instruction_id=instruction.id,
            employee_type=orch_plan.employee_type,
            runtime=orch_plan.runtime_name,
            tools=orch_plan.tool_names,
        )
        return orch_plan

    def task_status(self, instruction_id: str) -> TaskStatus | None:
        """Return the current status of a submitted task, or ``None``.

        Args:
            instruction_id: The UUID string of the submitted instruction.

        Returns:
            :class:`TaskStatus` or ``None`` if the ID is unknown.
        """
        return self._active_tasks.get(instruction_id)

    def active_task_count(self) -> int:
        """Return the number of tasks currently tracked by the Orchestrator."""
        return sum(
            1 for s in self._active_tasks.values()
            if s in (TaskStatus.PENDING, TaskStatus.PLANNING, TaskStatus.EXECUTING)
        )

    # ── Private helpers ───────────────────────────────────────────────────────

    def _adapt_summary(
        self,
        instruction_id: str,
        workforce_plan: Any,
        exec_summary: Any,
        duration_ms: float,
    ) -> ExecutionResult:
        """Convert an executor ExecutionSummary into an orchestrator ExecutionResult.

        When a ResultAggregator is injected it is used to produce a rich
        structured narrative.  The aggregated output becomes the primary
        ``output`` field.  When no aggregator is available the method falls
        back to simple concatenation for backward compatibility.

        Args:
            instruction_id: The originating instruction UUID.
            workforce_plan: The task.ExecutionPlan produced by the planner.
            exec_summary:   The executor.ExecutionSummary to convert.
            duration_ms:    Total wall-clock time for the full pipeline.

        Returns:
            An :class:`ExecutionResult`.
        """
        base_metadata: dict[str, Any] = {
            "plan_id": workforce_plan.id,
            "plan_category": workforce_plan.category,
            "total_tasks": exec_summary.total_tasks,
            "successful_tasks": exec_summary.successful_count,
            "failed_tasks": exec_summary.failed_count,
            "skipped_tasks": exec_summary.skipped_count,
        }

        if self._result_aggregator is not None:
            agg = self._result_aggregator.aggregate(
                exec_summary,
                plan_goal=workforce_plan.goal,
                plan_metadata={"plan_category": workforce_plan.category},
            )
            return ExecutionResult(
                instruction_id=instruction_id,
                status=TaskStatus.COMPLETED if agg.is_successful else TaskStatus.FAILED,
                output=agg.narrative,
                error=agg.error_summary,
                duration_ms=duration_ms,
                metadata={
                    **base_metadata,
                    "aggregated": True,
                    "aggregated_at": agg.aggregated_at.isoformat(),
                    "task_outputs": [t.to_dict() for t in agg.task_outputs],
                },
            )

        # Fallback: simple concatenation (no aggregator injected)
        if exec_summary.is_fully_successful:
            status = TaskStatus.COMPLETED
            output = "\n\n".join(
                r.output for r in exec_summary.successful_results() if r.output
            )
            error = None
        else:
            status = TaskStatus.FAILED
            output = "\n\n".join(
                r.output for r in exec_summary.results if r.output
            )
            error_msgs = [
                f"[{r.task_title}] {r.error.message}"
                for r in exec_summary.failed_results()
                if r.error
            ]
            error = "; ".join(error_msgs) if error_msgs else "One or more tasks failed."

        return ExecutionResult(
            instruction_id=instruction_id,
            status=status,
            output=output,
            error=error,
            duration_ms=duration_ms,
            metadata={**base_metadata, "aggregated": False},
        )

    def _require_ready(self) -> None:
        """Raise NotReadyError if any required subsystem is missing.

        Validates all eight injected dependencies: the five infrastructure
        subsystems and the three workforce pipeline components.  Their
        absence after Kernel.initialize() is a configuration error.
        """
        missing = [
            name
            for name, dep in [
                ("employee_registry", self._employee_registry),
                ("employee_manager", self._employee_manager),
                ("runtime_manager", self._runtime_manager),
                ("memory_manager", self._memory_manager),
                ("tool_manager", self._tool_manager),
                ("task_planner", self._task_planner),
                ("task_dispatcher", self._task_dispatcher),
                ("task_executor", self._task_executor),
            ]
            if dep is None
        ]
        if missing:
            raise self.NotReadyError(
                f"Orchestrator is not ready — missing subsystems: {missing}. "
                "Ensure Kernel.initialize() has been called."
            )

    def __repr__(self) -> str:
        return (
            f"<Orchestrator "
            f"active_tasks={self.active_task_count()} "
            f"ready={self._employee_registry is not None}>"
        )
