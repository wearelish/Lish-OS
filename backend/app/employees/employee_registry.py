"""EmployeeRegistry — registry of AI employee types and live instances.

The EmployeeRegistry is the single source of truth for:

1. **Type registry** — maps type name strings (e.g. ``"researcher"``) to
   their :class:`BaseEmployee` subclasses.  The Kernel and Orchestrator
   consult this to instantiate the right employee for a given task.

2. **Instance registry** — manages running employee instances keyed by
   their config ID (UUID).  Supports initialize/start/stop per instance.

3. **Auto-discovery** — scans the global ``_EMPLOYEE_REGISTRY_DISCOVERY``
   set (populated by the ``@employee_type`` decorator) and registers
   every decorated subclass automatically.

Design
------
- Type registry:    keyed by ``employee_type`` string → class.
- Instance registry: keyed by ``config.id`` string → instance.
- Factory method ``create()`` instantiates with config + deps.
- ``spawn()`` creates, stores, initializes, and starts in one call.
- ``discover()`` auto-registers all ``@employee_type``-decorated classes.

Usage::

    registry = EmployeeRegistry()

    # Auto-register all @employee_type-decorated classes in loaded modules
    registry.discover()

    # Or manual registration
    registry.register_type("researcher", ResearcherEmployee)

    # Spawn a running instance (create + initialize + start)
    employee = await registry.spawn(
        "researcher",
        config=EmployeeConfig(id="e-1", name="Alice", role="researcher"),
        runtime=runtime_manager,
        memory=memory_manager,
        tools=tool_manager,
    )

    # Access by instance ID
    emp = registry.get_instance("e-1")
    await emp.stop()
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.core.logging import get_logger
from app.employees.base_employee import (
    BaseEmployee,
    EmployeeConfig,
    _EMPLOYEE_REGISTRY_DISCOVERY,
)

if TYPE_CHECKING:
    from app.memory.memory_manager import MemoryManager
    from app.prompts.prompt_manager import PromptManager
    from app.runtime.runtime_manager import RuntimeManager
    from app.tools.tool_manager import ToolManager

logger = get_logger(__name__)


class EmployeeRegistry:
    """Registry that maps type names to BaseEmployee subclasses and manages instances."""

    def __init__(self) -> None:
        # type name → class
        self._types: dict[str, type[BaseEmployee]] = {}
        # instance id → instance
        self._instances: dict[str, BaseEmployee] = {}

    # ── Type registration ─────────────────────────────────────────────────────

    def register_type(
        self,
        name: str,
        employee_cls: type[BaseEmployee],
        *,
        overwrite: bool = False,
    ) -> None:
        """Register an employee type class.

        Args:
            name:         Unique type name (e.g. ``"researcher"``).
            employee_cls: A :class:`BaseEmployee` subclass (not an instance).
            overwrite:    Replace an existing registration with the same name.

        Raises:
            TypeError:  If ``employee_cls`` is not a subclass of BaseEmployee.
            ValueError: If ``name`` is taken and ``overwrite=False``.
        """
        if not (isinstance(employee_cls, type) and issubclass(employee_cls, BaseEmployee)):
            raise TypeError(
                f"'{employee_cls}' is not a BaseEmployee subclass. "
                "Only BaseEmployee subclasses can be registered."
            )
        if name in self._types and not overwrite:
            raise ValueError(
                f"Employee type '{name}' is already registered. "
                "Pass overwrite=True to replace it."
            )
        self._types[name] = employee_cls
        logger.info(
            "employee type registered",
            name=name,
            cls=employee_cls.__name__,
        )

    # Keep backward-compatible alias used by Kernel
    def register(
        self,
        name: str,
        employee_cls: type[BaseEmployee],
        *,
        overwrite: bool = False,
    ) -> None:
        """Alias for :meth:`register_type` (backward compatibility)."""
        self.register_type(name, employee_cls, overwrite=overwrite)

    def unregister_type(self, name: str) -> None:
        """Remove an employee type registration.

        Args:
            name: The type name to remove.

        Raises:
            KeyError: If the name is not registered.
        """
        if name not in self._types:
            raise KeyError(f"Employee type '{name}' is not registered.")
        del self._types[name]
        logger.info("employee type unregistered", name=name)

    # ── Discovery ─────────────────────────────────────────────────────────────

    def discover(self) -> list[str]:
        """Auto-register all classes decorated with ``@employee_type``.

        Scans ``_EMPLOYEE_REGISTRY_DISCOVERY`` (the global set populated
        by the ``@employee_type`` decorator) and registers every class
        whose ``employee_type`` attribute is a non-empty string.

        Already-registered types are skipped (no overwrite).

        Returns:
            List of newly registered type names.
        """
        registered: list[str] = []
        for cls in _EMPLOYEE_REGISTRY_DISCOVERY:
            type_name = getattr(cls, "employee_type", "")
            if not type_name:
                logger.warning(
                    "skipping discovery: class has empty employee_type",
                    cls=cls.__name__,
                )
                continue
            if type_name in self._types:
                logger.debug(
                    "discovery: type already registered, skipping",
                    type=type_name,
                )
                continue
            try:
                self.register_type(type_name, cls)
                registered.append(type_name)
            except (TypeError, ValueError) as exc:
                logger.warning(
                    "discovery: failed to register type",
                    cls=cls.__name__,
                    error=str(exc),
                )
        if registered:
            logger.info(
                "employee discovery complete",
                discovered=registered,
                count=len(registered),
            )
        else:
            logger.debug("employee discovery: no new types found")
        return registered

    # ── Type retrieval ────────────────────────────────────────────────────────

    def get_type(self, name: str) -> type[BaseEmployee]:
        """Return the class for a registered employee type.

        Args:
            name: Registered type name.

        Raises:
            KeyError: If the name is not registered.
        """
        if name not in self._types:
            available = list(self._types)
            raise KeyError(
                f"Employee type '{name}' is not registered. "
                f"Available types: {available}"
            )
        return self._types[name]

    def is_type_registered(self, name: str) -> bool:
        """Return ``True`` if an employee type is registered."""
        return name in self._types

    # ── Instance factory ──────────────────────────────────────────────────────

    def create(
        self,
        type_name: str,
        config: EmployeeConfig | None = None,
        *,
        runtime: "RuntimeManager | None" = None,
        memory: "MemoryManager | None" = None,
        tools: "ToolManager | None" = None,
        prompts: "PromptManager | None" = None,
    ) -> BaseEmployee:
        """Instantiate an employee of the given type (does NOT initialize or start).

        Args:
            type_name: Registered employee type name.
            config:    Employee configuration.  A default config is
                       created if not supplied.
            runtime:   RuntimeManager to inject.
            memory:    MemoryManager to inject.
            tools:     ToolManager to inject.
            prompts:   PromptManager to inject.

        Returns:
            A new :class:`BaseEmployee` instance in UNINITIALIZED state.
        """
        cls = self.get_type(type_name)
        if config is None:
            config = EmployeeConfig(
                name=type_name.capitalize(),
                role=type_name,
                model=getattr(cls, "default_model", "llama3:8b"),
            )
        employee = cls(
            config=config,
            runtime=runtime,
            memory=memory,
            tools=tools,
            prompts=prompts,
        )
        logger.info(
            "employee instance created",
            type=type_name,
            id=config.id,
            name=config.name,
        )
        return employee

    async def spawn(
        self,
        type_name: str,
        config: EmployeeConfig | None = None,
        *,
        runtime: "RuntimeManager | None" = None,
        memory: "MemoryManager | None" = None,
        tools: "ToolManager | None" = None,
        prompts: "PromptManager | None" = None,
    ) -> BaseEmployee:
        """Create, initialize, start, and register an employee instance.

        This is the preferred way to bring up a live employee.
        The instance is stored in the instance registry keyed by config ID.

        Args:
            type_name: Registered employee type name.
            config:    Employee configuration.
            runtime:   RuntimeManager to inject.
            memory:    MemoryManager to inject.
            tools:     ToolManager to inject.
            prompts:   PromptManager to inject.

        Returns:
            A fully started :class:`BaseEmployee` instance in IDLE state.
        """
        employee = self.create(
            type_name,
            config=config,
            runtime=runtime,
            memory=memory,
            tools=tools,
            prompts=prompts,
        )
        await employee.initialize()
        await employee.start()
        self._instances[employee.config.id] = employee
        logger.info(
            "employee spawned and running",
            type=type_name,
            id=employee.config.id,
            name=employee.config.name,
        )
        return employee

    # ── Instance management ───────────────────────────────────────────────────

    def register_instance(self, employee: BaseEmployee) -> None:
        """Add an already-created employee instance to the instance registry.

        Args:
            employee: The :class:`BaseEmployee` instance to track.
        """
        self._instances[employee.config.id] = employee
        logger.debug(
            "employee instance registered",
            id=employee.config.id,
            type=employee.employee_type,
        )

    def get_instance(self, instance_id: str) -> BaseEmployee:
        """Return a running instance by config ID.

        Args:
            instance_id: The ``config.id`` of the desired instance.

        Raises:
            KeyError: If the ID is not tracked.
        """
        if instance_id not in self._instances:
            raise KeyError(
                f"Employee instance '{instance_id}' is not registered."
            )
        return self._instances[instance_id]

    def get_instance_or_none(self, instance_id: str) -> BaseEmployee | None:
        """Return a running instance by config ID, or ``None``."""
        return self._instances.get(instance_id)

    async def stop_instance(self, instance_id: str) -> None:
        """Stop a running instance and remove it from the registry.

        Args:
            instance_id: The ``config.id`` of the instance to stop.

        Raises:
            KeyError: If the ID is not tracked.
        """
        employee = self.get_instance(instance_id)
        await employee.stop()
        del self._instances[instance_id]
        logger.info(
            "employee instance stopped and removed",
            id=instance_id,
            type=employee.employee_type,
        )

    async def stop_all(self) -> None:
        """Stop every running instance and clear the instance registry."""
        ids = list(self._instances)
        for instance_id in ids:
            try:
                await self._instances[instance_id].stop()
            except Exception as exc:
                logger.error(
                    "error stopping employee instance",
                    id=instance_id,
                    error=str(exc),
                )
        self._instances.clear()
        logger.info("all employee instances stopped")

    def list_instances(self) -> list[BaseEmployee]:
        """Return all tracked employee instances."""
        return list(self._instances.values())

    def instance_count(self) -> int:
        """Return the number of tracked instances."""
        return len(self._instances)

    # ── Type introspection ────────────────────────────────────────────────────

    def list_types(self) -> list[str]:
        """Return sorted names of all registered employee types."""
        return sorted(self._types)

    def is_registered(self, name: str) -> bool:
        """Return ``True`` if an employee type is registered. (Alias for is_type_registered.)"""
        return name in self._types

    def type_info(self, name: str) -> dict[str, Any]:
        """Return metadata about a registered type.

        Args:
            name: Registered type name.

        Returns:
            Dict with ``name``, ``class``, ``description``, ``default_model``,
            ``capabilities``.
        """
        cls = self.get_type(name)
        raw_caps = getattr(cls, "capabilities", [])
        capabilities = [
            c.to_dict() if hasattr(c, "to_dict") else c
            for c in raw_caps
        ]
        return {
            "name": name,
            "class": cls.__name__,
            "description": getattr(cls, "description", ""),
            "default_model": getattr(cls, "default_model", ""),
            "capabilities": capabilities,
        }

    def all_type_info(self) -> list[dict[str, Any]]:
        """Return metadata for every registered employee type."""
        return [self.type_info(name) for name in self.list_types()]

    def __len__(self) -> int:
        return len(self._types)

    def __repr__(self) -> str:
        return (
            f"<EmployeeRegistry types={self.list_types()} "
            f"instances={len(self._instances)}>"
        )
