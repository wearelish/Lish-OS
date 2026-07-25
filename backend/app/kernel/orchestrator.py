"""Kernel orchestrator — task routing and execution planning.

The Orchestrator is the brain of the Kernel.  When an instruction
arrives it decides:

1. Which employee (or employees) should handle it.
2. Which runtime to use for inference.
3. Which tools are available for that task.
4. Which memory context to attach.
5. How results are assembled and returned.

Sprint 3 defines the interface and the data models only.
Actual routing logic is implemented in future sprints when concrete
employee types exist.

Architecture
------------
Instruction
    ↓
Orchestrator.submit()
    ↓ selects employee type from EmployeeRegistry
    ↓ resolves runtime from RuntimeManager
    ↓ attaches memory context from MemoryManager
    ↓ resolves available tools from ToolManager
    ↓ builds ExecutionPlan
    ↓ executes plan (future)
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
    result = await orchestrator.submit(
        Instruction(employee_type="researcher", content="Summarise X.")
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
    """Routes instructions to the appropriate employee and manages execution.

    The Orchestrator depends on four subsystems injected at construction
    time.  All subsystems are optional at construction; missing subsystems
    cause ``NotReadyError`` when ``submit()`` is called before the Kernel
    has fully initialised.

    Args:
        employee_registry: Registry of available employee types.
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
        self._task_planner = None
        self._task_dispatcher = None
        self._task_executor = None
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

    # ── Public API ────────────────────────────────────────────────────────────

    async def submit(self, instruction: Instruction) -> ExecutionResult:
        """Submit an instruction for execution.

        Routing strategy:
        1. Resolve employee type (from instruction or registry default).
        2. Look for an idle existing instance of that type.
        3. If none exists, spawn a temporary instance.
        4. Execute the task and return the result.

        Args:
            instruction: The task to execute.

        Returns:
            An :class:`ExecutionResult` describing the outcome.
        """
        self._require_ready()

        logger.info(
            "instruction submitted",
            instruction_id=instruction.id,
            employee_type=instruction.employee_type,
            session_id=instruction.session_id,
            priority=instruction.priority,
        )

        self._active_tasks[instruction.id] = TaskStatus.PENDING

        # ── Resolve employee type ─────────────────────────────────────────────
        assert self._employee_registry is not None
        assert self._employee_manager is not None

        employee_type = instruction.employee_type
        if employee_type is None:
            available = self._employee_registry.list_types()
            if not available:
                result = ExecutionResult(
                    instruction_id=instruction.id,
                    status=TaskStatus.FAILED,
                    error="No employee types are registered.",
                )
                self._active_tasks[instruction.id] = result.status
                return result
            employee_type = available[0]

        if not self._employee_registry.is_registered(employee_type):
            result = ExecutionResult(
                instruction_id=instruction.id,
                status=TaskStatus.FAILED,
                error=(
                    f"Employee type '{employee_type}' is not registered. "
                    f"Available: {self._employee_registry.list_types()}"
                ),
            )
            self._active_tasks[instruction.id] = result.status
            return result

        self._active_tasks[instruction.id] = TaskStatus.PLANNING

        # ── Resolve tools ─────────────────────────────────────────────────────
        assert self._tool_manager is not None
        tool_names = self._tool_manager.list_tools()

        # ── Find or spawn an employee instance ────────────────────────────────
        # Look for an idle instance of the requested type
        employee = None
        for instance in self._employee_registry.list_instances():
            if instance.employee_type == employee_type and instance.is_idle:
                employee = instance
                break

        spawned_temporary = False
        if employee is None:
            # Spawn a temporary instance for this task
            try:
                employee = await self._employee_manager.start_employee(
                    type_name=employee_type,
                )
                spawned_temporary = True
            except Exception as exc:
                result = ExecutionResult(
                    instruction_id=instruction.id,
                    status=TaskStatus.FAILED,
                    error=f"Failed to spawn employee of type '{employee_type}': {exc}",
                )
                self._active_tasks[instruction.id] = result.status
                return result

        # ── Execute ───────────────────────────────────────────────────────────
        self._active_tasks[instruction.id] = TaskStatus.EXECUTING
        import time
        start_ns = time.monotonic_ns()
        try:
            task_result = await employee.run(
                instruction.content,
                session_id=instruction.session_id,
                tools_allowed=tool_names,
                **instruction.metadata,
            )
            elapsed_ms = (time.monotonic_ns() - start_ns) / 1_000_000
            status = TaskStatus.COMPLETED if task_result.success else TaskStatus.FAILED
            result = ExecutionResult(
                instruction_id=instruction.id,
                status=status,
                output=task_result.output,
                error=task_result.error,
                duration_ms=elapsed_ms,
                metadata={
                    "task_id": task_result.task_id,
                    "model_used": task_result.model_used,
                    "tokens_used": task_result.tokens_used,
                    "employee_id": employee.config.id,
                    "employee_type": employee_type,
                },
            )
        except Exception as exc:
            elapsed_ms = (time.monotonic_ns() - start_ns) / 1_000_000
            logger.error(
                "orchestrator execution error",
                instruction_id=instruction.id,
                employee_type=employee_type,
                error=str(exc),
                exc_info=True,
            )
            result = ExecutionResult(
                instruction_id=instruction.id,
                status=TaskStatus.FAILED,
                error=str(exc),
                duration_ms=elapsed_ms,
            )
        finally:
            # Clean up temporary instances
            if spawned_temporary:
                try:
                    await self._employee_manager.stop_employee(employee.config.id)
                except Exception:
                    pass  # best-effort cleanup

        self._active_tasks[instruction.id] = result.status
        logger.info(
            "instruction result",
            instruction_id=instruction.id,
            status=result.status.name,
            duration_ms=round(result.duration_ms, 1),
        )
        return result

    async def plan(self, instruction: Instruction) -> ExecutionPlan:
        """Resolve a plan for an instruction without executing it.

        Useful for dry-run previews, testing, and logging.

        Args:
            instruction: The instruction to plan.

        Returns:
            An :class:`ExecutionPlan` showing what would be executed.
        """
        self._require_ready()

        assert self._employee_registry is not None
        assert self._runtime_manager is not None
        assert self._tool_manager is not None

        # Resolve employee type
        employee_type = instruction.employee_type
        if employee_type is None:
            available = self._employee_registry.list_types()
            employee_type = available[0] if available else "unknown"

        # Resolve default runtime
        default_runtime = self._runtime_manager.default_runtime_name or "unknown"

        # Resolve available tools
        tool_names = self._tool_manager.list_tools()

        plan = ExecutionPlan(
            instruction_id=instruction.id,
            employee_type=employee_type,
            runtime_name=default_runtime,
            tool_names=tool_names,
        )
        logger.debug(
            "execution plan resolved",
            instruction_id=instruction.id,
            employee_type=plan.employee_type,
            runtime=plan.runtime_name,
            tools=plan.tool_names,
        )
        return plan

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

    def _require_ready(self) -> None:
        """Raise if any required subsystem is missing."""
        missing = [
            name
            for name, dep in [
                ("employee_registry", self._employee_registry),
                ("employee_manager", self._employee_manager),
                ("runtime_manager", self._runtime_manager),
                ("memory_manager", self._memory_manager),
                ("tool_manager", self._tool_manager),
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
