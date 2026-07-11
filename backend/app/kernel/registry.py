"""Kernel component registry.

The registry is the single source of truth for every named component
that the Kernel manages: runtimes, memory providers, tools, and
employee types.

Design
------
- All registries are typed generics so callers get IDE completion.
- Entries are stored by a string ``name`` key.
- Duplicate registration raises ``ValueError`` unless ``overwrite=True``.
- Every operation is logged for observability.

Usage::

    from app.kernel.registry import ComponentRegistry

    reg: ComponentRegistry[BaseRuntime] = ComponentRegistry("runtime")
    reg.register("ollama", OllamaRuntime())
    runtime = reg.get("ollama")          # OllamaRuntime instance
    all_runtimes = reg.list()            # ["ollama"]
"""

from typing import Generic, TypeVar

from app.core.logging import get_logger

T = TypeVar("T")

logger = get_logger(__name__)


class ComponentRegistry(Generic[T]):
    """Generic keyed registry for named kernel components.

    Args:
        component_type: Human-readable label used in log messages and errors
                        (e.g. ``"runtime"``, ``"tool"``, ``"memory_provider"``).
    """

    def __init__(self, component_type: str) -> None:
        self._component_type = component_type
        self._entries: dict[str, T] = {}

    # ── Registration ──────────────────────────────────────────────────────────

    def register(self, name: str, component: T, *, overwrite: bool = False) -> None:
        """Register a named component.

        Args:
            name:      Unique string key for this component.
            component: The component instance to register.
            overwrite: If ``True``, silently replace any existing entry.
                       If ``False`` (default) and the name is taken, raise.

        Raises:
            ValueError: If ``name`` is already registered and ``overwrite=False``.
        """
        if name in self._entries and not overwrite:
            raise ValueError(
                f"{self._component_type} '{name}' is already registered. "
                "Pass overwrite=True to replace it."
            )
        self._entries[name] = component
        action = "overwritten" if name in self._entries and overwrite else "registered"
        logger.info(
            f"{self._component_type} {action}",
            name=name,
            component_type=self._component_type,
        )

    def unregister(self, name: str) -> None:
        """Remove a component by name.

        Args:
            name: The key to remove.

        Raises:
            KeyError: If ``name`` is not registered.
        """
        if name not in self._entries:
            raise KeyError(
                f"{self._component_type} '{name}' is not registered."
            )
        del self._entries[name]
        logger.info(
            f"{self._component_type} unregistered",
            name=name,
            component_type=self._component_type,
        )

    # ── Retrieval ─────────────────────────────────────────────────────────────

    def get(self, name: str) -> T:
        """Retrieve a component by name.

        Args:
            name: The registered key.

        Returns:
            The registered component instance.

        Raises:
            KeyError: If ``name`` is not registered.
        """
        if name not in self._entries:
            available = ", ".join(self._entries) or "(none)"
            raise KeyError(
                f"{self._component_type} '{name}' is not registered. "
                f"Available: {available}"
            )
        return self._entries[name]

    def get_or_none(self, name: str) -> T | None:
        """Retrieve a component by name, returning ``None`` if absent.

        Args:
            name: The registered key.

        Returns:
            The component instance, or ``None``.
        """
        return self._entries.get(name)

    # ── Introspection ─────────────────────────────────────────────────────────

    def list(self) -> list[str]:
        """Return the names of all registered components.

        Returns:
            Sorted list of registered name strings.
        """
        return sorted(self._entries.keys())

    def all(self) -> dict[str, T]:
        """Return a shallow copy of all entries keyed by name.

        Returns:
            ``{name: component}`` dictionary.
        """
        return dict(self._entries)

    def contains(self, name: str) -> bool:
        """Check whether a name is registered.

        Args:
            name: The key to look up.

        Returns:
            ``True`` if the name is registered.
        """
        return name in self._entries

    def __len__(self) -> int:
        return len(self._entries)

    def __repr__(self) -> str:
        return (
            f"<ComponentRegistry type={self._component_type!r} "
            f"count={len(self._entries)}>"
        )
