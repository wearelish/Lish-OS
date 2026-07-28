"""The Lish OS Kernel — central AI operating system.

The Kernel is the single top-level object that owns and coordinates
every AI subsystem: runtimes, memory, tools, and employee registry.
It is constructed once at application startup, held as a process-wide
singleton, and torn down cleanly on shutdown.

Responsibilities
----------------
- Initialise and shut down all subsystems in the correct order.
- Expose a unified registration API for runtimes, tools, memory
  providers, and employee types.
- Own the Orchestrator and thread it through all subsystems.
- Report aggregate health across all managed components.

Public API
----------
    kernel.initialize()                   # start all subsystems
    kernel.shutdown()                     # stop all subsystems
    kernel.register_runtime(name, rt)     # add an inference runtime
    kernel.register_tool(tool)            # add a callable tool
    kernel.register_memory_provider(n, p) # add a memory backend
    kernel.register_employee(name, cls)   # add an employee type
    kernel.health()                       # aggregate health report

Usage::

    from app.kernel.kernel import Kernel

    kernel = Kernel()
    await kernel.initialize()
    # ... application runs ...
    await kernel.shutdown()

The process-wide singleton is created in ``app/kernel/__init__.py``
and wired into the FastAPI lifespan.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.core.config import get_settings
from app.core.logging import get_logger
from app.kernel.lifecycle import ComponentState, LifecycleManager
from app.kernel.orchestrator import Orchestrator
from app.kernel.registry import ComponentRegistry

if TYPE_CHECKING:
    from app.collaboration.collaboration_manager import CollaborationManager
    from app.conversation.service import ConversationService
    from app.employees.base_employee import BaseEmployee
    from app.employees.dispatcher import TaskDispatcher
    from app.employees.employee_manager import EmployeeManager
    from app.employees.employee_registry import EmployeeRegistry
    from app.employees.executor import TaskExecutor
    from app.employees.planner import TaskPlanner
    from app.engineering.engineering_manager import EngineeringManager
    from app.git_engine.git_manager import GitManager
    from app.github_engine.github_manager import GitHubManager
    from app.memory.memory_manager import MemoryManager
    from app.memory.memory_provider import BaseMemoryProvider
    from app.runtime.runtime import BaseRuntime
    from app.runtime.runtime_manager import RuntimeManager
    from app.tools.base_tool import BaseTool
    from app.tools.tool_manager import ToolManager

logger = get_logger(__name__)


class Kernel:
    """The Lish OS AI operating system kernel."""

    def __init__(self) -> None:
        self._settings = get_settings()
        self._lifecycle = LifecycleManager()
        self._initialized = False

        # Subsystem placeholders — populated by initialize()
        self._runtime_manager: RuntimeManager | None = None
        self._memory_manager: MemoryManager | None = None
        self._tool_manager: ToolManager | None = None
        self._employee_registry: EmployeeRegistry | None = None
        self._employee_manager: EmployeeManager | None = None
        self._orchestrator: Orchestrator | None = None
        self._conversation_service: ConversationService | None = None
        self._task_planner: TaskPlanner | None = None
        self._task_dispatcher: TaskDispatcher | None = None
        self._task_executor: TaskExecutor | None = None
        self._result_aggregator: Any | None = None
        self._collaboration_manager: CollaborationManager | None = None
        self._engineering_manager: "EngineeringManager | None" = None
        self._git_manager: "GitManager | None" = None
        self._github_manager: "GitHubManager | None" = None
        self._review_manager: Any | None = None

        # Component registries (populated before subsystems are started)
        self._pending_runtimes: ComponentRegistry[Any] = ComponentRegistry("runtime")
        self._pending_tools: list[Any] = []
        self._pending_memory_providers: list[tuple[str, Any]] = []
        self._pending_employee_types: list[tuple[str, type]] = []

        logger.debug("kernel constructed")

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def initialize(self) -> None:
        """Initialise all kernel subsystems in dependency order.

        Initialization order:
            1.  RuntimeManager    — no dependencies
            2.  MemoryManager     — no dependencies
            3.  ToolManager       — no dependencies
            4.  EmployeeRegistry  — no dependencies
            5.  EmployeeManager   — wraps registry; runs type discovery
            6.  Orchestrator      — wired with all subsystems above
            7.  Register pending components queued before initialize()
            8.  Default Ollama runtime
            9.  ConversationService — wraps runtime + memory + prompts
            10. TaskPlanner       — rule-based goal decomposition

        Raises:
            RuntimeError: If called more than once without a shutdown.
        """
        if self._initialized:
            raise RuntimeError("Kernel.initialize() called more than once.")

        logger.info(
            "kernel initializing",
            version=self._settings.app_version,
            environment=self._settings.app_env,
        )

        # Late imports avoid circular dependencies at module load time
        from app.employees.employee_manager import EmployeeManager
        from app.employees.employee_registry import EmployeeRegistry
        from app.memory.memory_manager import MemoryManager
        from app.runtime.ollama_runtime import OllamaRuntime
        from app.runtime.runtime_manager import RuntimeManager
        from app.tools.tool_manager import ToolManager

        # 1. Runtime manager
        self._runtime_manager = RuntimeManager()
        self._lifecycle.register("runtime_manager")
        await self._lifecycle.transition("runtime_manager", ComponentState.INITIALIZING)
        await self._runtime_manager.initialize()
        await self._lifecycle.transition("runtime_manager", ComponentState.RUNNING)

        # 2. Memory manager
        self._memory_manager = MemoryManager()
        self._lifecycle.register("memory_manager")
        await self._lifecycle.transition("memory_manager", ComponentState.INITIALIZING)
        await self._memory_manager.initialize()
        await self._lifecycle.transition("memory_manager", ComponentState.RUNNING)

        # 3. Tool manager
        self._tool_manager = ToolManager()
        self._lifecycle.register("tool_manager")
        await self._lifecycle.transition("tool_manager", ComponentState.INITIALIZING)
        await self._tool_manager.initialize()
        await self._lifecycle.transition("tool_manager", ComponentState.RUNNING)

        # 4. Employee registry
        self._employee_registry = EmployeeRegistry()
        self._lifecycle.register("employee_registry")
        await self._lifecycle.transition("employee_registry", ComponentState.INITIALIZING)
        await self._lifecycle.transition("employee_registry", ComponentState.RUNNING)

        # 5. Employee manager — import specialized types first so their
        #    @employee_type decorators populate _EMPLOYEE_REGISTRY_DISCOVERY
        #    before EmployeeManager.initialize() calls registry.discover().
        import app.employees.types  # noqa: F401 — side-effect import

        self._employee_manager = EmployeeManager(
            registry=self._employee_registry,
            runtime=self._runtime_manager,
            memory=self._memory_manager,
            tools=self._tool_manager,
        )
        self._lifecycle.register("employee_manager")
        await self._lifecycle.transition("employee_manager", ComponentState.INITIALIZING)
        await self._employee_manager.initialize()
        await self._lifecycle.transition("employee_manager", ComponentState.RUNNING)

        # 6. Orchestrator
        self._orchestrator = Orchestrator(
            employee_registry=self._employee_registry,
            employee_manager=self._employee_manager,
            runtime_manager=self._runtime_manager,
            memory_manager=self._memory_manager,
            tool_manager=self._tool_manager,
        )
        self._lifecycle.register("orchestrator")
        await self._lifecycle.transition("orchestrator", ComponentState.INITIALIZING)
        await self._lifecycle.transition("orchestrator", ComponentState.RUNNING)

        # 7. Register pending components queued before initialize()
        for name, rt in self._pending_runtimes.all().items():
            await self._runtime_manager.register_runtime(name, rt)

        for tool in self._pending_tools:
            await self._tool_manager.register(tool)

        for name, provider in self._pending_memory_providers:
            await self._memory_manager.register_provider(name, provider)

        for name, employee_cls in self._pending_employee_types:
            self._employee_registry.register(name, employee_cls)

        # 8. Register and start the default Ollama runtime
        ollama_rt = OllamaRuntime(base_url=self._settings.ollama_base_url)
        await self._runtime_manager.register_runtime("ollama", ollama_rt)
        await self._runtime_manager.set_default("ollama")

        # 9. ConversationService — wraps runtime + memory + prompt rendering
        from app.conversation.service import ConversationService
        from app.prompts.renderer import PromptRenderer

        self._conversation_service = ConversationService(
            runtime_manager=self._runtime_manager,
            memory_manager=self._memory_manager,
            prompt_renderer=PromptRenderer(),
        )
        self._lifecycle.register("conversation_service")
        await self._lifecycle.transition(
            "conversation_service", ComponentState.INITIALIZING
        )
        await self._lifecycle.transition(
            "conversation_service", ComponentState.RUNNING
        )

        # 10. TaskPlanner — rule-based goal decomposition
        from app.employees.planner import TaskPlanner

        self._task_planner = TaskPlanner(
            registered_types=set(self._employee_registry.list_types())
        )
        self._lifecycle.register("task_planner")
        await self._lifecycle.transition("task_planner", ComponentState.INITIALIZING)
        await self._lifecycle.transition("task_planner", ComponentState.RUNNING)
        self._orchestrator.set_task_planner(self._task_planner)

        # 11. TaskDispatcher — assigns plan tasks to registered employee types
        from app.employees.dispatcher import TaskDispatcher

        self._task_dispatcher = TaskDispatcher(registry=self._employee_registry)
        self._lifecycle.register("task_dispatcher")
        await self._lifecycle.transition("task_dispatcher", ComponentState.INITIALIZING)
        await self._lifecycle.transition("task_dispatcher", ComponentState.RUNNING)
        self._orchestrator.set_task_dispatcher(self._task_dispatcher)

        # 12. TaskExecutor — runs dispatched tasks via the EmployeeManager
        from app.employees.executor import TaskExecutor

        self._task_executor = TaskExecutor(employee_manager=self._employee_manager)
        self._lifecycle.register("task_executor")
        await self._lifecycle.transition("task_executor", ComponentState.INITIALIZING)
        await self._lifecycle.transition("task_executor", ComponentState.RUNNING)
        self._orchestrator.set_task_executor(self._task_executor)

        # 13. ResultAggregator — structures ExecutionSummary into a narrative response
        from app.employees.aggregator import ResultAggregator

        self._result_aggregator = ResultAggregator()
        self._lifecycle.register("result_aggregator")
        await self._lifecycle.transition("result_aggregator", ComponentState.INITIALIZING)
        await self._lifecycle.transition("result_aggregator", ComponentState.RUNNING)
        self._orchestrator.set_result_aggregator(self._result_aggregator)

        # 14. CollaborationManager — multi-agent collaboration engine
        from app.collaboration.collaboration_manager import CollaborationManager

        self._collaboration_manager = CollaborationManager(
            employee_manager=self._employee_manager,
            task_planner=self._task_planner,
            memory_manager=self._memory_manager,
        )
        self._lifecycle.register("collaboration_manager")
        await self._lifecycle.transition("collaboration_manager", ComponentState.INITIALIZING)
        await self._lifecycle.transition("collaboration_manager", ComponentState.RUNNING)

        # 15. GitManager — Git & Pull Request Engine (Sprint 18)
        from app.git_engine.git_manager import GitManager

        self._git_manager = GitManager(
            project_root=self._settings.project_root
            if hasattr(self._settings, "project_root")
            else None,
        )
        self._lifecycle.register("git_manager")
        await self._lifecycle.transition("git_manager", ComponentState.INITIALIZING)
        await self._lifecycle.transition("git_manager", ComponentState.RUNNING)

        # 16. EngineeringManager — autonomous software engineering engine
        self._engineering_manager = EngineeringManager(
            task_planner=self._task_planner,
            collaboration_manager=self._collaboration_manager,
            memory_manager=self._memory_manager,
            git_manager=self._git_manager,
        )
        self._lifecycle.register("engineering_manager")
        await self._lifecycle.transition("engineering_manager", ComponentState.INITIALIZING)
        await self._lifecycle.transition("engineering_manager", ComponentState.RUNNING)

        # 17. GitHubManager — GitHub Pull Request Engine (Sprint 19)
        from app.github_engine.github_manager import GitHubManager

        def _github_token_provider() -> str:
            """Read the GitHub token from settings at call time."""
            settings = self._settings
            token: str = getattr(settings, "github_token", "") or ""
            return token

        self._github_manager = GitHubManager(
            token_provider=_github_token_provider,
        )
        self._lifecycle.register("github_manager")
        await self._lifecycle.transition("github_manager", ComponentState.INITIALIZING)
        await self._lifecycle.transition("github_manager", ComponentState.RUNNING)

        # Wire the GitHub manager into the Engineering manager so it can
        # execute the full push → PR workflow.
        self._engineering_manager.set_github_manager(self._github_manager)

        # 18. ReviewEngineManager — Autonomous Review Engine (Sprint 20)
        from app.review_engine.review_manager import ReviewEngineManager

        self._review_manager = ReviewEngineManager(
            github_client=self._github_manager._client,
        )
        self._lifecycle.register("review_manager")
        await self._lifecycle.transition("review_manager", ComponentState.INITIALIZING)
        await self._lifecycle.transition("review_manager", ComponentState.RUNNING)

        self._initialized = True
        logger.info("kernel initialized — all subsystems running")

    async def shutdown(self) -> None:
        """Shut down all kernel subsystems in reverse initialisation order.

        Safe to call even if ``initialize()`` was never called.
        """
        if not self._initialized:
            logger.debug("kernel shutdown called but was not initialized — no-op")
            return

        logger.info("kernel shutting down")

        if self._review_manager is not None:
            await self._lifecycle.transition("review_manager", ComponentState.STOPPING)
            await self._lifecycle.transition("review_manager", ComponentState.STOPPED)
            self._review_manager = None

        if self._engineering_manager is not None:
            await self._lifecycle.transition("engineering_manager", ComponentState.STOPPING)
            await self._lifecycle.transition("engineering_manager", ComponentState.STOPPED)
            self._engineering_manager = None

        if self._github_manager is not None:
            await self._lifecycle.transition("github_manager", ComponentState.STOPPING)
            await self._lifecycle.transition("github_manager", ComponentState.STOPPED)
            self._github_manager = None

        if self._git_manager is not None:
            await self._lifecycle.transition("git_manager", ComponentState.STOPPING)
            await self._lifecycle.transition("git_manager", ComponentState.STOPPED)
            self._git_manager = None

        if self._collaboration_manager is not None:
            await self._lifecycle.transition("collaboration_manager", ComponentState.STOPPING)
            await self._lifecycle.transition("collaboration_manager", ComponentState.STOPPED)
            self._collaboration_manager = None

        if self._task_executor is not None:
            await self._lifecycle.transition("task_executor", ComponentState.STOPPING)
            await self._lifecycle.transition("task_executor", ComponentState.STOPPED)
            self._task_executor = None

        if self._result_aggregator is not None:
            await self._lifecycle.transition("result_aggregator", ComponentState.STOPPING)
            await self._lifecycle.transition("result_aggregator", ComponentState.STOPPED)
            self._result_aggregator = None

        if self._task_dispatcher is not None:
            await self._lifecycle.transition("task_dispatcher", ComponentState.STOPPING)
            await self._lifecycle.transition("task_dispatcher", ComponentState.STOPPED)
            self._task_dispatcher = None

        if self._task_planner is not None:
            await self._lifecycle.transition("task_planner", ComponentState.STOPPING)
            await self._lifecycle.transition("task_planner", ComponentState.STOPPED)
            self._task_planner = None

        if self._orchestrator is not None:
            await self._lifecycle.transition("orchestrator", ComponentState.STOPPING)
            await self._lifecycle.transition("orchestrator", ComponentState.STOPPED)

        if self._conversation_service is not None:
            await self._lifecycle.transition(
                "conversation_service", ComponentState.STOPPING
            )
            await self._lifecycle.transition(
                "conversation_service", ComponentState.STOPPED
            )
            self._conversation_service = None

        if self._employee_manager is not None:
            await self._lifecycle.transition("employee_manager", ComponentState.STOPPING)
            await self._employee_manager.shutdown()
            await self._lifecycle.transition("employee_manager", ComponentState.STOPPED)

        if self._employee_registry is not None:
            await self._lifecycle.transition("employee_registry", ComponentState.STOPPING)
            await self._lifecycle.transition("employee_registry", ComponentState.STOPPED)

        if self._tool_manager is not None:
            await self._lifecycle.transition("tool_manager", ComponentState.STOPPING)
            await self._tool_manager.shutdown()
            await self._lifecycle.transition("tool_manager", ComponentState.STOPPED)

        if self._memory_manager is not None:
            await self._lifecycle.transition("memory_manager", ComponentState.STOPPING)
            await self._memory_manager.shutdown()
            await self._lifecycle.transition("memory_manager", ComponentState.STOPPED)

        if self._runtime_manager is not None:
            await self._lifecycle.transition("runtime_manager", ComponentState.STOPPING)
            await self._runtime_manager.shutdown()
            await self._lifecycle.transition("runtime_manager", ComponentState.STOPPED)

        self._initialized = False
        logger.info("kernel shutdown complete")

    # ── Registration API ──────────────────────────────────────────────────────

    async def register_runtime(self, name: str, runtime: "BaseRuntime") -> None:
        """Register an inference runtime with the Kernel."""
        if self._runtime_manager is not None:
            await self._runtime_manager.register_runtime(name, runtime)
        else:
            self._pending_runtimes.register(name, runtime)
            logger.debug("runtime queued for registration", name=name)

    async def register_tool(self, tool: "BaseTool") -> None:
        """Register a tool with the Kernel."""
        if self._tool_manager is not None:
            await self._tool_manager.register(tool)
        else:
            self._pending_tools.append(tool)
            logger.debug("tool queued for registration", name=tool.name)

    async def register_memory_provider(
        self, name: str, provider: "BaseMemoryProvider"
    ) -> None:
        """Register a memory provider with the Kernel."""
        if self._memory_manager is not None:
            await self._memory_manager.register_provider(name, provider)
        else:
            self._pending_memory_providers.append((name, provider))
            logger.debug("memory provider queued for registration", name=name)

    def register_employee(self, name: str, employee_cls: type) -> None:
        """Register an employee type with the Kernel."""
        if self._employee_registry is not None:
            self._employee_registry.register(name, employee_cls)
        else:
            self._pending_employee_types.append((name, employee_cls))
            logger.debug("employee type queued for registration", name=name)

    # ── Health ────────────────────────────────────────────────────────────────

    async def health(self) -> dict[str, Any]:
        """Return a structured health report for all kernel subsystems."""
        if not self._initialized:
            return {
                "status": "offline",
                "initialized": False,
                "components": {},
            }

        component_states = self._lifecycle.snapshot()
        all_running = self._lifecycle.all_running()

        runtime_health = (
            await self._runtime_manager.health()
            if self._runtime_manager else {}
        )
        tool_names = (
            self._tool_manager.list_tools()
            if self._tool_manager else []
        )
        memory_provider_names = (
            self._memory_manager.list_providers()
            if self._memory_manager else []
        )
        employee_type_names = (
            self._employee_registry.list_types()
            if self._employee_registry else []
        )
        employee_health = (
            await self._employee_manager.health()
            if self._employee_manager else {}
        )
        conversation_health = (
            await self._conversation_service.health()
            if self._conversation_service else {}
        )
        planner_health = (
            await self._task_planner.health()
            if self._task_planner else {}
        )

        dispatcher_health = (
            await self._task_dispatcher.health()
            if self._task_dispatcher else {}
        )

        executor_health = (
            await self._task_executor.health()
            if self._task_executor else {}
        )

        collaboration_health = (
            await self._collaboration_manager.health()
            if self._collaboration_manager else {}
        )

        engineering_health = (
            await self._engineering_manager.health()
            if self._engineering_manager else {}
        )

        git_health = (
            await self._git_manager.health()
            if self._git_manager else {}
        )

        github_health = (
            await self._github_manager.health()
            if self._github_manager else {}
        )

        review_health = (
            await self._review_manager.health()
            if self._review_manager else {}
        )

        return {
            "status": "healthy" if all_running else "degraded",
            "initialized": self._initialized,
            "components": component_states,
            "runtimes": runtime_health,
            "tools": tool_names,
            "memory_providers": memory_provider_names,
            "employee_types": employee_type_names,
            "employees": employee_health,
            "conversation": conversation_health,
            "planner": planner_health,
            "dispatcher": dispatcher_health,
            "executor": executor_health,
            "collaboration": collaboration_health,
            "engineering": engineering_health,
            "git": git_health,
            "github": github_health,
            "review": review_health,
        }

    # ── Accessors ─────────────────────────────────────────────────────────────

    @property
    def orchestrator(self) -> Orchestrator | None:
        """The Orchestrator instance, or ``None`` if not yet initialized."""
        return self._orchestrator

    @property
    def runtime_manager(self) -> "RuntimeManager | None":
        """The RuntimeManager, or ``None`` if not yet initialized."""
        return self._runtime_manager

    @property
    def memory_manager(self) -> "MemoryManager | None":
        """The MemoryManager, or ``None`` if not yet initialized."""
        return self._memory_manager

    @property
    def tool_manager(self) -> "ToolManager | None":
        """The ToolManager, or ``None`` if not yet initialized."""
        return self._tool_manager

    @property
    def employee_registry(self) -> "EmployeeRegistry | None":
        """The EmployeeRegistry, or ``None`` if not yet initialized."""
        return self._employee_registry

    @property
    def employee_manager(self) -> "EmployeeManager | None":
        """The EmployeeManager, or ``None`` if not yet initialized."""
        return self._employee_manager

    @property
    def conversation_service(self) -> "ConversationService | None":
        """The ConversationService, or ``None`` if not yet initialized."""
        return self._conversation_service

    @property
    def task_planner(self) -> "TaskPlanner | None":
        """The TaskPlanner, or ``None`` if not yet initialized."""
        return self._task_planner

    @property
    def task_dispatcher(self) -> "TaskDispatcher | None":
        """The TaskDispatcher, or ``None`` if not yet initialized."""
        return self._task_dispatcher

    @property
    def task_executor(self) -> "TaskExecutor | None":
        """The TaskExecutor, or ``None`` if not yet initialized."""
        return self._task_executor

    @property
    def result_aggregator(self) -> Any:
        """The ResultAggregator, or ``None`` if not yet initialized."""
        return self._result_aggregator

    @property
    def collaboration_manager(self) -> "CollaborationManager | None":
        """The CollaborationManager, or ``None`` if not yet initialized."""
        return self._collaboration_manager

    @property
    def engineering_manager(self) -> "EngineeringManager | None":
        """The EngineeringManager, or ``None`` if not yet initialized."""
        return self._engineering_manager

    @property
    def git_manager(self) -> "GitManager | None":
        """The GitManager, or ``None`` if not yet initialized."""
        return self._git_manager

    @property
    def github_manager(self) -> "GitHubManager | None":
        """The GitHubManager, or ``None`` if not yet initialized."""
        return self._github_manager

    @property
    def review_manager(self) -> Any:
        """The ReviewEngineManager, or ``None`` if not yet initialized."""
        return self._review_manager

    @property
    def is_initialized(self) -> bool:
        """``True`` if the Kernel has been successfully initialized."""
        return self._initialized

    def __repr__(self) -> str:
        return (
            f"<Kernel initialized={self._initialized} "
            f"env={self._settings.app_env!r}>"
        )
