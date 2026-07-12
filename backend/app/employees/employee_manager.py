"""EmployeeManager — application-level employee lifecycle manager.

The EmployeeManager sits between the Kernel and the EmployeeRegistry.
Its job is to:

1. Accept a fully wired EmployeeRegistry (with types registered).
2. Expose high-level operations the API and Orchestrator need:
   - List all running instances with their metadata.
   - Start a new employee instance of a given type.
   - Stop a running instance.
   - Get the status of a specific instance.
3. Inject the standard kernel dependencies (runtime, memory, tools)
   into every spawned instance automatically.

The Kernel creates one EmployeeManager during initialisation and holds
a reference to it.  The API service layer talks to the EmployeeManager.

Usage::

    manager = EmployeeManager(
        registry=employee_registry,
        runtime=runtime_manager,
        memory=memory_manager,
        tools=tool_manager,
    )
    await manager.initialize()

    employee = await manager.start_employee(
        type_name="researcher",
        name="Alice",
    )
    status = manager.get_status(employee.config.id)
    await manager.stop_employee(employee.config.id)
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.core.logging import get_logger
from app.employees.base_employee import EmployeeConfig, EmployeeState
from app.employees.employee_registry import EmployeeRegistry

if TYPE_CHECKING:
    from app.memory.memory_manager import MemoryManager
    from app.runtime.runtime_manager import RuntimeManager
    from app.tools.tool_manager import ToolManager

logger = get_logger(__name__)


class EmployeeManager:
    """Manages the lifecycle of employee instances for the application.

    Args:
        registry: The :class:`EmployeeRegistry` that holds type definitions.
        runtime:  RuntimeManager injected into every spawned employee.
        memory:   MemoryManager injected into every spawned employee.
        tools:    ToolManager injected into every spawned employee.
    """

    def __init__(
        self,
        registry: EmployeeRegistry,
        *,
        runtime: "RuntimeManager | None" = None,
        memory: "MemoryManager | None" = None,
        tools: "ToolManager | None" = None,
    ) -> None:
        self._registry = registry
        self._runtime = runtime
        self._memory = memory
        self._tools = tools
        self._initialized = False

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def initialize(self) -> None:
        """Prepare the manager.  Runs discovery to pick up decorated types."""
        discovered = self._registry.discover()
        self._initialized = True
        logger.info(
            "employee manager initialized",
            registered_types=self._registry.list_types(),
            discovered=discovered,
        )

    async def shutdown(self) -> None:
        """Stop all running instances and mark the manager as shut down."""
        logger.info(
            "employee manager shutting down",
            instance_count=self._registry.instance_count(),
        )
        await self._registry.stop_all()
        self._initialized = False
        logger.info("employee manager shutdown complete")

    # ── Employee lifecycle API ────────────────────────────────────────────────

    async def start_employee(
        self,
        type_name: str,
        *,
        name: str | None = None,
        role: str | None = None,
        model: str | None = None,
        temperature: float = 0.7,
        system_prompt: str = "",
        max_tokens: int = 2048,
        metadata: dict[str, Any] | None = None,
    ) -> "Any":  # returns BaseEmployee
        """Spawn a new employee instance of the given type.

        Creates a default :class:`EmployeeConfig`, then delegates to
        :meth:`EmployeeRegistry.spawn` which calls initialize() + start().
        The kernel's runtime/memory/tools are injected automatically.

        Args:
            type_name:     Registered employee type name.
            name:          Display name (defaults to ``<Type> Employee``).
            role:          Role description (defaults to type name).
            model:         Model override (defaults to employee's default_model).
            temperature:   Inference temperature.
            system_prompt: Base system prompt for this instance.
            max_tokens:    Max tokens per response.
            metadata:      Arbitrary extra config.

        Returns:
            The started :class:`BaseEmployee` instance.

        Raises:
            KeyError:     If the type is not registered.
            RuntimeError: If the manager has not been initialized.
        """
        self._require_initialized()

        # Resolve defaults from the class
        cls = self._registry.get_type(type_name)
        resolved_name = name or f"{type_name.capitalize()} Employee"
        resolved_role = role or type_name
        resolved_model = model or getattr(cls, "default_model", "llama3:8b")

        config = EmployeeConfig(
            name=resolved_name,
            role=resolved_role,
            model=resolved_model,
            temperature=temperature,
            system_prompt=system_prompt,
            max_tokens=max_tokens,
            metadata=metadata or {},
        )

        employee = await self._registry.spawn(
            type_name,
            config=config,
            runtime=self._runtime,
            memory=self._memory,
            tools=self._tools,
        )
        logger.info(
            "employee started via manager",
            type=type_name,
            id=employee.config.id,
            name=employee.config.name,
        )
        return employee

    async def stop_employee(self, instance_id: str) -> None:
        """Stop a running employee instance.

        Args:
            instance_id: The ``config.id`` of the instance to stop.

        Raises:
            KeyError: If the instance is not found.
        """
        self._require_initialized()
        await self._registry.stop_instance(instance_id)
        logger.info("employee stopped via manager", id=instance_id)

    async def restart_employee(self, instance_id: str) -> None:
        """Restart an employee that is in ERROR or IDLE state.

        Calls ``start()`` on the existing instance (does not recreate it).

        Args:
            instance_id: The ``config.id`` of the instance to restart.

        Raises:
            KeyError:     If the instance is not found.
            RuntimeError: If the instance is in WORKING state.
        """
        self._require_initialized()
        employee = self._registry.get_instance(instance_id)
        await employee.start()
        logger.info("employee restarted via manager", id=instance_id)

    # ── Query API ─────────────────────────────────────────────────────────────

    def list_instances(self) -> list[dict[str, Any]]:
        """Return a serialisable summary of all running instances.

        Returns:
            List of dicts from :meth:`BaseEmployee.to_dict`.
        """
        return [emp.to_dict() for emp in self._registry.list_instances()]

    def get_status(self, instance_id: str) -> dict[str, Any]:
        """Return the full metadata snapshot for a specific instance.

        Args:
            instance_id: The ``config.id`` of the target instance.

        Returns:
            Dict from :meth:`BaseEmployee.get_metadata`.to_dict().

        Raises:
            KeyError: If the instance is not found.
        """
        employee = self._registry.get_instance(instance_id)
        return employee.get_metadata().to_dict()

    def get_instance_or_none(self, instance_id: str) -> "Any":
        """Return an instance by ID, or ``None``."""
        return self._registry.get_instance_or_none(instance_id)

    def list_types(self) -> list[dict[str, Any]]:
        """Return metadata for all registered employee types."""
        return self._registry.all_type_info()

    def instance_count(self) -> int:
        """Return the number of running instances."""
        return self._registry.instance_count()

    def instances_by_state(self) -> dict[str, list[str]]:
        """Return a mapping of state name → list of instance IDs in that state.

        Useful for health reporting and dashboards.
        """
        result: dict[str, list[str]] = {s.name: [] for s in EmployeeState}
        for emp in self._registry.list_instances():
            result[emp.state.name].append(emp.config.id)
        return {k: v for k, v in result.items() if v}  # drop empty states

    async def health(self) -> dict[str, Any]:
        """Return a health summary for all employee instances.

        Returns:
            Dict with counts by state and per-instance summaries.
        """
        instances = self._registry.list_instances()
        by_state = self.instances_by_state()
        return {
            "total": len(instances),
            "by_state": by_state,
            "registered_types": self._registry.list_types(),
            "instances": [emp.to_dict() for emp in instances],
        }

    # ── Dependency updaters ───────────────────────────────────────────────────

    def set_runtime(self, runtime: "RuntimeManager") -> None:
        """Update the runtime injected into future employee spawns."""
        self._runtime = runtime

    def set_memory(self, memory: "MemoryManager") -> None:
        """Update the memory manager injected into future employee spawns."""
        self._memory = memory

    def set_tools(self, tools: "ToolManager") -> None:
        """Update the tool manager injected into future employee spawns."""
        self._tools = tools

    # ── Private helpers ───────────────────────────────────────────────────────

    def _require_initialized(self) -> None:
        if not self._initialized:
            raise RuntimeError(
                "EmployeeManager.initialize() has not been called. "
                "Ensure the Kernel has been fully initialized."
            )

    def __repr__(self) -> str:
        return (
            f"<EmployeeManager "
            f"types={self._registry.list_types()} "
            f"instances={self._registry.instance_count()}>"
        )
