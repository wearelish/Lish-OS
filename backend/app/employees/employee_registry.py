"""EmployeeRegistry — registry of AI employee types.

The EmployeeRegistry maps type names (e.g. ``"researcher"``) to their
:class:`BaseEmployee` subclasses.  The Kernel and Orchestrator consult
the registry to instantiate the right employee for a given task.

It stores **types** (classes), not instances.  Employee instances are
created per-task by the Orchestrator.

Design
------
- Keyed by ``employee_type`` string.
- Validates that registered classes are proper subclasses.
- Provides factory method ``create()`` to instantiate with config + deps.

Usage::

    registry = EmployeeRegistry()
    registry.register("researcher", ResearcherEmployee)
    registry.register("writer", WriterEmployee)

    types = registry.list_types()          # ["researcher", "writer"]
    cls   = registry.get_type("researcher")
    emp   = registry.create(
        "researcher",
        config=EmployeeConfig(id="e-1", name="Alice", role="researcher"),
        runtime=runtime_manager,
        memory=memory_manager,
        tools=tool_manager,
    )
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.core.logging import get_logger
from app.employees.base_employee import BaseEmployee, EmployeeConfig

if TYPE_CHECKING:
    from app.memory.memory_manager import MemoryManager
    from app.prompts.prompt_manager import PromptManager
    from app.runtime.runtime_manager import RuntimeManager
    from app.tools.tool_manager import ToolManager

logger = get_logger(__name__)


class EmployeeRegistry:
    """Registry that maps type names to BaseEmployee subclasses."""

    def __init__(self) -> None:
        self._types: dict[str, type[BaseEmployee]] = {}

    # ── Registration ──────────────────────────────────────────────────────────

    def register(
        self,
        name: str,
        employee_cls: type[BaseEmployee],
        *,
        overwrite: bool = False,
    ) -> None:
        """Register an employee type.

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

    def unregister(self, name: str) -> None:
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

    # ── Retrieval ─────────────────────────────────────────────────────────────

    def get_type(self, name: str) -> type[BaseEmployee]:
        """Return the class for a registered employee type.

        Args:
            name: Registered type name.

        Returns:
            The :class:`BaseEmployee` subclass.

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
        """Instantiate an employee of the given type.

        Args:
            type_name: Registered employee type name.
            config:    Employee configuration.  A default config is
                       created if not supplied.
            runtime:   RuntimeManager to inject.
            memory:    MemoryManager to inject.
            tools:     ToolManager to inject.
            prompts:   PromptManager to inject.

        Returns:
            A new :class:`BaseEmployee` instance.
        """
        cls = self.get_type(type_name)
        if config is None:
            config = EmployeeConfig(role=type_name)
        employee = cls(
            config=config,
            runtime=runtime,
            memory=memory,
            tools=tools,
            prompts=prompts,
        )
        logger.info(
            "employee instantiated",
            type=type_name,
            id=config.id,
            name=config.name,
        )
        return employee

    # ── Introspection ─────────────────────────────────────────────────────────

    def list_types(self) -> list[str]:
        """Return sorted names of all registered employee types."""
        return sorted(self._types)

    def is_registered(self, name: str) -> bool:
        """Return ``True`` if an employee type is registered."""
        return name in self._types

    def type_info(self, name: str) -> dict[str, Any]:
        """Return metadata about a registered type.

        Args:
            name: Registered type name.

        Returns:
            Dict with ``name``, ``class``, ``description``, ``default_model``.
        """
        cls = self.get_type(name)
        return {
            "name": name,
            "class": cls.__name__,
            "description": getattr(cls, "description", ""),
            "default_model": getattr(cls, "default_model", ""),
        }

    def all_type_info(self) -> list[dict[str, Any]]:
        """Return metadata for every registered employee type."""
        return [self.type_info(name) for name in self.list_types()]

    def __len__(self) -> int:
        return len(self._types)

    def __repr__(self) -> str:
        return (
            f"<EmployeeRegistry types={self.list_types()}>"
        )
