"""BaseEmployee — production-quality abstract AI employee interface.

Supersedes the Sprint 2 stub (``app/employees/base.py``) with:

- Full lifecycle (IDLE → WORKING → IDLE / ERROR).
- Dependency injection for runtime, memory, tools, and prompts.
- Structured :class:`TaskContext` and :class:`TaskResult`.
- Pre/post-execution hooks for subclass customisation.

Sprint 3: interface and data models only.
Sprint 4: concrete employee types wire runtime calls to ``_execute()``.

Usage::

    class ResearcherEmployee(BaseEmployee):
        employee_type = "researcher"
        default_model  = "llama3:8b"

        async def _execute(self, ctx: TaskContext) -> TaskResult:
            # Build prompt, call runtime, return result
            ...

    employee = ResearcherEmployee(
        config=EmployeeConfig(id="e-1", name="Alice", role="researcher"),
        runtime=kernel.runtime_manager,
        memory=kernel.memory_manager,
        tools=kernel.tool_manager,
        prompts=kernel.prompt_manager,   # future
    )
    result = await employee.run("Summarise the latest AI papers.")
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
    from app.tools.tool_manager import ToolManager

logger = get_logger(__name__)


# ── Value objects ─────────────────────────────────────────────────────────────


class EmployeeState(Enum):
    """Lifecycle state of an employee instance."""

    IDLE = auto()
    WORKING = auto()
    ERROR = auto()
    SHUTDOWN = auto()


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


# ── Abstract base ─────────────────────────────────────────────────────────────


class BaseEmployee(ABC):
    """Abstract base class for all AI digital employees.

    Each concrete employee type implements ``_execute()`` which receives
    a fully resolved :class:`TaskContext` and returns a :class:`TaskResult`.

    All other concerns (lifecycle, logging, error handling, dependency
    injection) are handled by the base class.

    Class attributes
    ----------------
    employee_type:  Unique type identifier for registry lookup.
    default_model:  Default Ollama model tag for this employee type.
    description:    Human-readable description of this employee's role.
    """

    employee_type: str = ""
    default_model: str = "llama3:8b"
    description: str = ""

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
        self._state = EmployeeState.IDLE
        self._logger = get_logger(
            f"{self.__class__.__module__}.{self.__class__.__name__}"
        )

    # ── Public API ────────────────────────────────────────────────────────────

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

        Args:
            instruction:   Natural language task description.
            session_id:    Optional session ID for memory continuity.
            tools_allowed: Names of tools available for this task.
            history:       Prior conversation turns.
            **metadata:    Caller-supplied metadata.

        Returns:
            A :class:`TaskResult`.
        """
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

        self._state = EmployeeState.WORKING
        try:
            await self._before_execute(ctx)
            result = await self._execute(ctx)
            await self._after_execute(ctx, result)
            self._state = EmployeeState.IDLE
        except Exception as exc:
            self._state = EmployeeState.ERROR
            self._logger.error(
                "employee task failed",
                employee=self.config.name,
                task_id=ctx.task_id,
                error=str(exc),
                exc_info=True,
            )
            result = TaskResult.failure(task_id=ctx.task_id, error=str(exc))

        self._logger.info(
            "employee task completed",
            employee=self.config.name,
            task_id=ctx.task_id,
            success=result.success,
            duration_ms=round(result.duration_ms, 1),
        )
        return result

    async def shutdown(self) -> None:
        """Gracefully shut down the employee.

        Override to add cleanup (flush pending tasks, close connections).
        """
        self._state = EmployeeState.SHUTDOWN
        self._logger.info("employee shut down", employee=self.config.name)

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

    def to_dict(self) -> dict[str, Any]:
        """Return a serialisable summary of this employee."""
        return {
            "id": self.config.id,
            "name": self.config.name,
            "role": self.config.role,
            "type": self.employee_type,
            "model": self.config.model,
            "state": self._state.name,
        }

    def __repr__(self) -> str:
        return (
            f"<{self.__class__.__name__} "
            f"type={self.employee_type!r} "
            f"id={self.config.id!r} "
            f"state={self._state.name}>"
        )
