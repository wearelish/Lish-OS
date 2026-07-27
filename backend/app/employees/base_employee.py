"""BaseEmployee — production-quality abstract AI employee interface.

Supersedes the Sprint 2 stub (``app/employees/base.py``) with:

- Full lifecycle: UNINITIALIZED → IDLE → WORKING → IDLE / ERROR / SHUTDOWN.
- Lifecycle methods: initialize(), start(), stop(), execute() / run().
- Dependency injection for runtime, memory, tools, and prompts.
- Structured :class:`EmployeeMetadata`, :class:`EmployeeCapability`.
- Structured :class:`TaskContext` and :class:`TaskResult`.
- Pre/post-execution hooks for subclass customisation.
- Auto-registration decorator :func:`employee_type`.

Usage::

    @employee_type("researcher")
    class ResearcherEmployee(BaseEmployee):
        description  = "Researches topics using available tools."
        default_model = "llama3:8b"
        capabilities  = [
            EmployeeCapability(name="web_search", description="Search the web"),
        ]

        async def initialize(self) -> None:
            await super().initialize()
            # custom init work

        async def _execute(self, ctx: TaskContext) -> TaskResult:
            # Build prompt, call runtime, return result
            ...
"""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum, auto
from typing import TYPE_CHECKING, Any

from app.core.logging import get_logger

if TYPE_CHECKING:
    from app.memory.memory_manager import MemoryManager
    from app.prompts.prompt_manager import PromptManager
    from app.runtime.runtime_manager import RuntimeManager
    from app.tools.base_tool import ToolExecutionResult
    from app.tools.tool_manager import ToolManager

logger = get_logger(__name__)


# ── Value objects ─────────────────────────────────────────────────────────────


class EmployeeState(Enum):
    """Full lifecycle state of an employee instance.

    Transitions:
        UNINITIALIZED → IDLE        (via initialize() + start())
        IDLE          → WORKING     (via run())
        WORKING       → IDLE        (task completed)
        WORKING       → ERROR       (task raised unhandled exception)
        ERROR         → IDLE        (via start() to recover)
        IDLE | ERROR  → SHUTDOWN    (via stop())
        SHUTDOWN      → IDLE        (via start() to restart)
    """

    UNINITIALIZED = auto()   # Constructed but initialize() not yet called
    IDLE = auto()            # Ready to accept tasks
    WORKING = auto()         # Currently executing a task
    ERROR = auto()           # Last task failed; recovery possible
    SHUTDOWN = auto()        # stop() has been called


@dataclass
class EmployeeCapability:
    """Describes a single capability exposed by an employee.

    Attributes:
        name:        Machine-readable capability identifier.
        description: Human-readable description.
        tool_names:  Optional list of tool names this capability requires.
        metadata:    Arbitrary extra metadata.
    """

    name: str
    description: str = ""
    tool_names: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "tool_names": self.tool_names,
            "metadata": self.metadata,
        }


@dataclass
class EmployeeMetadata:
    """Runtime metadata snapshot for an employee instance.

    Attributes:
        employee_id:   Instance UUID.
        employee_type: Type identifier (e.g. ``"researcher"``).
        name:          Display name.
        role:          Role description.
        model:         Ollama model tag.
        state:         Current lifecycle state.
        description:   Employee type description.
        capabilities:  Declared capabilities.
        tasks_run:     Total tasks executed since initialize().
        tasks_failed:  Total failed tasks since initialize().
        created_at:    When this instance was constructed.
        started_at:    When start() was last called (None if never started).
    """

    employee_id: str
    employee_type: str
    name: str
    role: str
    model: str
    state: str
    description: str
    capabilities: list[dict[str, Any]]
    tasks_run: int
    tasks_failed: int
    created_at: datetime
    started_at: datetime | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "employee_id": self.employee_id,
            "employee_type": self.employee_type,
            "name": self.name,
            "role": self.role,
            "model": self.model,
            "state": self.state,
            "description": self.description,
            "capabilities": self.capabilities,
            "tasks_run": self.tasks_run,
            "tasks_failed": self.tasks_failed,
            "created_at": self.created_at.isoformat(),
            "started_at": self.started_at.isoformat() if self.started_at else None,
        }


@dataclass
class EmployeeConfig:
    """Configuration snapshot for an AI employee instance.

    Attributes:
        id:            Unique identifier (UUID string).
        name:          Human-readable display name.
        role:          Job title / role description.
        model:         Ollama model tag (e.g. ``"llama3:8b"``).
        temperature:   Inference temperature (0.0–1.0).
        system_prompt: Optional base system prompt for this employee.
        max_tokens:    Maximum tokens for responses.
        metadata:      Arbitrary extra configuration.
    """

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = "Unnamed Employee"
    role: str = "AI Assistant"
    model: str = "llama3:8b"
    temperature: float = 0.7
    system_prompt: str = ""
    max_tokens: int = 2048
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class TaskContext:
    """All context needed to execute a task.

    Attributes:
        instruction:   Natural language task description.
        session_id:    Session identifier for memory continuity.
        task_id:       Auto-generated task UUID for tracing.
        tools_allowed: Names of tools the employee may use.
        history:       Prior conversation turns.
        metadata:      Caller-supplied context.
        created_at:    UTC creation timestamp.
    """

    instruction: str
    session_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    task_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    tools_allowed: list[str] = field(default_factory=list)
    history: list[dict[str, str]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


@dataclass
class TaskResult:
    """The outcome of an employee task execution.

    Attributes:
        task_id:      Back-reference to the :class:`TaskContext`.
        output:       Text output produced by the employee.
        success:      Whether the task completed without error.
        error:        Error message if ``success`` is ``False``.
        model_used:   The model tag used for inference.
        tokens_used:  Total tokens consumed (prompt + response).
        duration_ms:  Wall-clock execution time in milliseconds.
        metadata:     Additional result metadata.
    """

    task_id: str
    output: str = ""
    success: bool = True
    error: str | None = None
    model_used: str = ""
    tokens_used: int = 0
    duration_ms: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def failure(
        cls, task_id: str, error: str, **metadata: Any
    ) -> "TaskResult":
        """Create a failed TaskResult."""
        return cls(task_id=task_id, success=False, error=error, metadata=metadata)


# ── Auto-registration decorator ───────────────────────────────────────────────


def employee_type(type_name: str) -> Any:
    """Class decorator that marks a BaseEmployee subclass for auto-registration.

    Sets ``cls.employee_type = type_name`` and adds the class to the
    global discovery set so :meth:`EmployeeRegistry.discover` can find it
    without manual ``register()`` calls.

    Usage::

        @employee_type("researcher")
        class ResearcherEmployee(BaseEmployee):
            ...

    Args:
        type_name: Unique type identifier (e.g. ``"researcher"``).

    Returns:
        A class decorator.
    """
    def decorator(cls: type) -> type:
        cls.employee_type = type_name
        # Register in the global discovery set
        _EMPLOYEE_REGISTRY_DISCOVERY.add(cls)
        logger.debug(
            "employee type marked for auto-registration",
            type=type_name,
            cls=cls.__name__,
        )
        return cls
    return decorator


# Global set populated by @employee_type decorator — used by EmployeeRegistry.discover()
_EMPLOYEE_REGISTRY_DISCOVERY: set[type] = set()


# ── Abstract base ─────────────────────────────────────────────────────────────


class BaseEmployee(ABC):
    """Abstract base class for all AI digital employees.

    Lifecycle
    ---------
    1. Construction  — ``__init__()`` sets config and injects deps.
                       State: UNINITIALIZED.
    2. ``initialize()`` — one-time setup (load prompts, warm up connections).
                       State: IDLE after.
    3. ``start()``   — mark the employee as active and ready.
                       State: IDLE (re-confirms readiness; recovers from ERROR).
    4. ``run()``     — execute a task (calls ``_execute()`` internally).
                       State: WORKING during, IDLE/ERROR after.
    5. ``stop()``    — graceful shutdown.
                       State: SHUTDOWN after.

    Class attributes
    ----------------
    employee_type:  Unique type identifier for registry lookup.
    default_model:  Default Ollama model tag for this employee type.
    description:    Human-readable description of this employee's role.
    capabilities:   List of :class:`EmployeeCapability` this employee exposes.
    """

    employee_type: str = ""
    default_model: str = "llama3:8b"
    description: str = ""
    capabilities: list[EmployeeCapability] = []

    def __init__(
        self,
        config: EmployeeConfig,
        *,
        runtime: "RuntimeManager | None" = None,
        memory: "MemoryManager | None" = None,
        tools: "ToolManager | None" = None,
        prompts: "PromptManager | None" = None,
    ) -> None:
        self.config = config
        self._runtime = runtime
        self._memory = memory
        self._tools = tools
        self._prompts = prompts
        self._state = EmployeeState.UNINITIALIZED
        self._tasks_run: int = 0
        self._tasks_failed: int = 0
        self._created_at: datetime = datetime.now(timezone.utc)
        self._started_at: datetime | None = None
        self._tool_executions: list[dict[str, Any]] = []  # accumulated per task
        self._logger = get_logger(
            f"{self.__class__.__module__}.{self.__class__.__name__}"
        )

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def initialize(self) -> None:
        """One-time initialisation for this employee instance.

        Performs any setup that requires async I/O (e.g. loading prompts,
        verifying tool availability).  Transitions state to IDLE on success.

        Override this method to add employee-specific initialisation.
        Always call ``await super().initialize()`` at the start.

        Raises:
            RuntimeError: If called when state is not UNINITIALIZED.
        """
        if self._state not in (EmployeeState.UNINITIALIZED, EmployeeState.SHUTDOWN):
            raise RuntimeError(
                f"initialize() called on employee in state {self._state.name}. "
                "Only UNINITIALIZED or SHUTDOWN employees can be initialized."
            )
        self._logger.info(
            "employee initializing",
            employee=self.config.name,
            type=self.employee_type,
            id=self.config.id,
        )
        self._state = EmployeeState.IDLE
        self._logger.info(
            "employee initialized",
            employee=self.config.name,
            type=self.employee_type,
        )

    async def start(self) -> None:
        """Start (or restart) the employee, making it ready to accept tasks.

        Can recover an employee from ERROR state back to IDLE.
        Transitions state to IDLE.

        Override to add employee-specific startup logic.
        Always call ``await super().start()`` at the start.

        Raises:
            RuntimeError: If initialize() has not been called first.
        """
        if self._state == EmployeeState.UNINITIALIZED:
            raise RuntimeError(
                "start() called before initialize(). "
                "Call initialize() first."
            )
        if self._state == EmployeeState.WORKING:
            raise RuntimeError(
                "start() called while employee is WORKING. "
                "Wait for the current task to complete."
            )
        self._logger.info(
            "employee starting",
            employee=self.config.name,
            type=self.employee_type,
            from_state=self._state.name,
        )
        self._state = EmployeeState.IDLE
        self._started_at = datetime.now(timezone.utc)
        self._logger.info(
            "employee started",
            employee=self.config.name,
            type=self.employee_type,
        )

    async def stop(self) -> None:
        """Gracefully shut down the employee.

        Transitions state to SHUTDOWN.  A stopped employee can be
        restarted by calling ``initialize()`` followed by ``start()``.

        Override to add employee-specific cleanup (flush buffers, close
        connections).  Always call ``await super().stop()`` at the end.
        """
        self._logger.info(
            "employee stopping",
            employee=self.config.name,
            type=self.employee_type,
            state=self._state.name,
        )
        self._state = EmployeeState.SHUTDOWN
        self._logger.info(
            "employee stopped",
            employee=self.config.name,
            type=self.employee_type,
        )

    # ── Public execution API ──────────────────────────────────────────────────

    async def execute(
        self,
        instruction: str,
        *,
        session_id: str | None = None,
        tools_allowed: list[str] | None = None,
        history: list[dict[str, str]] | None = None,
        **metadata: Any,
    ) -> TaskResult:
        """Execute a task — primary public API.

        Alias for :meth:`run` with identical semantics.  Provided so
        callers can choose the name that reads most naturally.

        Args:
            instruction:   Natural language task description.
            session_id:    Optional session ID for memory continuity.
            tools_allowed: Names of tools available for this task.
            history:       Prior conversation turns.
            **metadata:    Caller-supplied metadata.

        Returns:
            A :class:`TaskResult`.
        """
        return await self.run(
            instruction,
            session_id=session_id,
            tools_allowed=tools_allowed,
            history=history,
            **metadata,
        )

    async def run(
        self,
        instruction: str,
        *,
        session_id: str | None = None,
        tools_allowed: list[str] | None = None,
        history: list[dict[str, str]] | None = None,
        **metadata: Any,
    ) -> TaskResult:
        """Execute a task.

        Manages lifecycle state, calls pre/post hooks, delegates to
        ``_execute()``, and handles any unhandled exceptions.

        The employee must be in IDLE state before calling run().
        If UNINITIALIZED, initialize() + start() are called automatically.

        Args:
            instruction:   Natural language task description.
            session_id:    Optional session ID for memory continuity.
            tools_allowed: Names of tools available for this task.
            history:       Prior conversation turns.
            **metadata:    Caller-supplied metadata.

        Returns:
            A :class:`TaskResult`.
        """
        # Auto-initialize if needed
        if self._state == EmployeeState.UNINITIALIZED:
            await self.initialize()
            await self.start()
        elif self._state == EmployeeState.SHUTDOWN:
            raise RuntimeError(
                f"Cannot run task on a SHUTDOWN employee '{self.config.name}'. "
                "Call start() to restart."
            )
        elif self._state == EmployeeState.WORKING:
            raise RuntimeError(
                f"Employee '{self.config.name}' is already WORKING on another task."
            )

        ctx = TaskContext(
            instruction=instruction,
            session_id=session_id or str(uuid.uuid4()),
            tools_allowed=tools_allowed or [],
            history=history or [],
            metadata=metadata,
        )

        self._logger.info(
            "employee task started",
            employee=self.config.name,
            type=self.employee_type,
            task_id=ctx.task_id,
            session_id=ctx.session_id,
        )

        import time
        start_ns = time.monotonic_ns()
        self._state = EmployeeState.WORKING
        self._tool_executions = []  # reset per-task execution log
        try:
            await self._before_execute(ctx)
            result = await self._execute(ctx)
            elapsed_ms = (time.monotonic_ns() - start_ns) / 1_000_000
            result.duration_ms = elapsed_ms
            # Attach tool execution log to task result metadata
            if self._tool_executions:
                result.metadata["tool_executions"] = list(self._tool_executions)
            await self._after_execute(ctx, result)
            self._state = EmployeeState.IDLE
            self._tasks_run += 1
        except Exception as exc:
            elapsed_ms = (time.monotonic_ns() - start_ns) / 1_000_000
            self._state = EmployeeState.ERROR
            self._tasks_run += 1
            self._tasks_failed += 1
            self._logger.error(
                "employee task failed",
                employee=self.config.name,
                task_id=ctx.task_id,
                error=str(exc),
                exc_info=True,
            )
            result = TaskResult.failure(
                task_id=ctx.task_id, error=str(exc), duration_ms=elapsed_ms
            )
            if self._tool_executions:
                result.metadata["tool_executions"] = list(self._tool_executions)

        self._logger.info(
            "employee task completed",
            employee=self.config.name,
            task_id=ctx.task_id,
            success=result.success,
            duration_ms=round(result.duration_ms, 1),
        )
        return result

    # ── Tool execution API ────────────────────────────────────────────────────

    async def execute_tool(
        self,
        tool_name: str,
        params: dict[str, Any] | None = None,
        *,
        ctx: "TaskContext | None" = None,
        metadata: dict[str, Any] | None = None,
    ) -> "ToolExecutionResult":
        """Execute a registered tool through the injected ToolManager.

        This is the **only** way employees should invoke tools.  Direct
        tool instantiation and execution are not permitted.

        Execution flow:
            1. Validate that ``tool_name`` is in ``ctx.tools_allowed``
               (if a context is supplied and the allow-list is non-empty).
            2. Delegate to :meth:`ToolManager.execute_tool` which performs
               permission validation, timing, and structured error handling.
            3. Record the execution summary in ``self._tool_executions`` so
               it is attached to the :class:`TaskResult` when the task ends.
            4. Log the outcome.

        Always returns a :class:`ToolExecutionResult` — never raises.
        Callers should inspect ``result.success`` and ``result.error``.

        Args:
            tool_name: Unique name of the tool to invoke.
            params:    Raw input parameters for the tool.
            ctx:       The current :class:`TaskContext`.  When supplied and
                       its ``tools_allowed`` list is non-empty, ``tool_name``
                       must be in that list or a denied result is returned
                       immediately (before ToolManager permission checks).
            metadata:  Optional caller metadata forwarded to the tool.

        Returns:
            :class:`~app.tools.base_tool.ToolExecutionResult` describing the
            full outcome including timing, output, and any errors.
        """
        from app.tools.base_tool import ToolExecutionResult

        # Guard: ToolManager must be injected
        if self._tools is None:
            self._logger.warning(
                "execute_tool: no ToolManager injected",
                employee=self.config.name,
                tool=tool_name,
            )
            result = ToolExecutionResult(
                tool_name=tool_name,
                employee_type=self.employee_type,
                success=False,
                output="",
                error="ToolManager is not available — tool execution is disabled.",
                execution_time_ms=0.0,
                permission_denied=False,
            )
            self._tool_executions.append(result.to_dict())
            return result

        # Guard: tool must be in the task's allow-list (if non-empty)
        if ctx is not None and ctx.tools_allowed and tool_name not in ctx.tools_allowed:
            self._logger.warning(
                "execute_tool: tool not in task allow-list",
                employee=self.config.name,
                tool=tool_name,
                allowed=ctx.tools_allowed,
            )
            result = ToolExecutionResult(
                tool_name=tool_name,
                employee_type=self.employee_type,
                success=False,
                output="",
                error=(
                    f"Tool '{tool_name}' is not in the task allow-list. "
                    f"Allowed: {ctx.tools_allowed}"
                ),
                execution_time_ms=0.0,
                permission_denied=True,
            )
            self._tool_executions.append(result.to_dict())
            return result

        # Delegate to ToolManager — handles permission, timing, and errors
        result = await self._tools.execute_tool(
            tool_name,
            params,
            employee_type=self.employee_type,
            metadata=metadata,
        )

        # Record for task result metadata
        self._tool_executions.append(result.to_dict())

        self._logger.info(
            "employee tool execution",
            employee=self.config.name,
            employee_type=self.employee_type,
            tool=tool_name,
            success=result.success,
            execution_time_ms=round(result.execution_time_ms, 1),
            permission_denied=result.permission_denied,
        )
        return result

    # ── Abstract core ─────────────────────────────────────────────────────────

    @abstractmethod
    async def _execute(self, ctx: TaskContext) -> TaskResult:
        """Core task execution logic — implemented by each employee type.

        Args:
            ctx: Fully resolved task context.

        Returns:
            :class:`TaskResult` with the employee's output.
        """
        ...

    # ── Optional hooks ────────────────────────────────────────────────────────

    async def _before_execute(self, ctx: TaskContext) -> None:
        """Hook called immediately before ``_execute()``.

        Override to load memory context, validate preconditions, etc.
        Default implementation is a no-op.
        """

    async def _after_execute(self, ctx: TaskContext, result: TaskResult) -> None:
        """Hook called immediately after a successful ``_execute()``.

        Override to persist results to memory, emit events, etc.
        Default implementation is a no-op.
        """

    # ── Introspection ─────────────────────────────────────────────────────────

    @property
    def state(self) -> EmployeeState:
        """Current lifecycle state of this employee instance."""
        return self._state

    @property
    def is_idle(self) -> bool:
        """``True`` if the employee is ready to accept a new task."""
        return self._state == EmployeeState.IDLE

    @property
    def is_working(self) -> bool:
        """``True`` if the employee is currently executing a task."""
        return self._state == EmployeeState.WORKING

    @property
    def tasks_run(self) -> int:
        """Total number of tasks executed (success + failure) since initialize()."""
        return self._tasks_run

    @property
    def tasks_failed(self) -> int:
        """Total number of failed tasks since initialize()."""
        return self._tasks_failed

    def get_metadata(self) -> EmployeeMetadata:
        """Return a full metadata snapshot for this employee instance."""
        return EmployeeMetadata(
            employee_id=self.config.id,
            employee_type=self.employee_type,
            name=self.config.name,
            role=self.config.role,
            model=self.config.model,
            state=self._state.name,
            description=self.description,
            capabilities=[c.to_dict() for c in self.capabilities],
            tasks_run=self._tasks_run,
            tasks_failed=self._tasks_failed,
            created_at=self._created_at,
            started_at=self._started_at,
        )

    def to_dict(self) -> dict[str, Any]:
        """Return a serialisable summary of this employee."""
        return {
            "id": self.config.id,
            "name": self.config.name,
            "role": self.config.role,
            "type": self.employee_type,
            "model": self.config.model,
            "state": self._state.name,
            "description": self.description,
            "capabilities": [c.to_dict() for c in self.capabilities],
            "tasks_run": self._tasks_run,
            "tasks_failed": self._tasks_failed,
            "created_at": self._created_at.isoformat(),
            "started_at": self._started_at.isoformat() if self._started_at else None,
        }

    def __repr__(self) -> str:
        return (
            f"<{self.__class__.__name__} "
            f"type={self.employee_type!r} "
            f"id={self.config.id!r} "
            f"state={self._state.name}>"
        )
