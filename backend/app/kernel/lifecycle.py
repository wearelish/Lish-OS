"""Kernel component lifecycle management.

Every managed component (runtime, memory provider, etc.) progresses
through a well-defined set of states.  The lifecycle manager tracks
those states and enforces valid transitions.

States
------
UNREGISTERED  Initial state — component not yet known to the Kernel.
REGISTERED    Component is registered but not yet initialised.
INITIALIZING  ``initialize()`` is in progress.
RUNNING       Component is fully operational.
STOPPING      ``shutdown()`` is in progress.
STOPPED       Component has shut down cleanly.
ERROR         An unrecoverable error occurred.

Valid transitions
-----------------
UNREGISTERED → REGISTERED
REGISTERED   → INITIALIZING → RUNNING
RUNNING      → STOPPING     → STOPPED
Any          → ERROR

Usage::

    from app.kernel.lifecycle import LifecycleManager, ComponentState

    lm = LifecycleManager()
    lm.register("ollama")
    await lm.transition("ollama", ComponentState.INITIALIZING)
    await lm.transition("ollama", ComponentState.RUNNING)
    print(lm.state("ollama"))   # ComponentState.RUNNING
"""

import asyncio
from enum import Enum, auto
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)


class ComponentState(Enum):
    """Enumeration of valid component lifecycle states."""

    UNREGISTERED = auto()
    REGISTERED = auto()
    INITIALIZING = auto()
    RUNNING = auto()
    STOPPING = auto()
    STOPPED = auto()
    ERROR = auto()


# Allowed transitions: source → set of valid destination states
_VALID_TRANSITIONS: dict[ComponentState, set[ComponentState]] = {
    ComponentState.UNREGISTERED: {ComponentState.REGISTERED},
    ComponentState.REGISTERED:   {ComponentState.INITIALIZING, ComponentState.ERROR},
    ComponentState.INITIALIZING: {ComponentState.RUNNING, ComponentState.ERROR},
    ComponentState.RUNNING:      {ComponentState.STOPPING, ComponentState.ERROR},
    ComponentState.STOPPING:     {ComponentState.STOPPED, ComponentState.ERROR},
    ComponentState.STOPPED:      {ComponentState.REGISTERED},   # allow re-init
    ComponentState.ERROR:        {ComponentState.REGISTERED},   # allow recovery
}


class LifecycleError(Exception):
    """Raised when an invalid lifecycle transition is attempted."""


class LifecycleManager:
    """Tracks and enforces lifecycle states for named kernel components.

    Thread-safe: state mutations are protected by per-component asyncio locks.
    """

    def __init__(self) -> None:
        self._states: dict[str, ComponentState] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._metadata: dict[str, dict[str, Any]] = {}

    # ── Registration ──────────────────────────────────────────────────────────

    def register(self, name: str) -> None:
        """Register a component at the initial REGISTERED state.

        Args:
            name: Unique component identifier.

        Raises:
            ValueError: If the name is already registered.
        """
        if name in self._states:
            raise ValueError(f"Component '{name}' is already registered in the lifecycle manager.")
        self._states[name] = ComponentState.REGISTERED
        self._locks[name] = asyncio.Lock()
        self._metadata[name] = {}
        logger.debug("component lifecycle registered", component=name)

    def unregister(self, name: str) -> None:
        """Remove a component from the lifecycle manager.

        Args:
            name: Component to remove.

        Raises:
            KeyError: If ``name`` is not registered.
        """
        if name not in self._states:
            raise KeyError(f"Component '{name}' is not registered.")
        del self._states[name]
        del self._locks[name]
        del self._metadata[name]
        logger.debug("component lifecycle unregistered", component=name)

    # ── State management ──────────────────────────────────────────────────────

    async def transition(
        self,
        name: str,
        new_state: ComponentState,
        **metadata: Any,
    ) -> None:
        """Transition a component to a new lifecycle state.

        Args:
            name:      Component identifier.
            new_state: Target state.
            **metadata: Optional metadata to record alongside the transition.

        Raises:
            KeyError:       If ``name`` is not registered.
            LifecycleError: If the transition is invalid.
        """
        if name not in self._states:
            raise KeyError(f"Component '{name}' is not registered in the lifecycle manager.")

        async with self._locks[name]:
            current = self._states[name]
            allowed = _VALID_TRANSITIONS.get(current, set())

            if new_state not in allowed:
                raise LifecycleError(
                    f"Invalid lifecycle transition for '{name}': "
                    f"{current.name} → {new_state.name}. "
                    f"Allowed: {[s.name for s in allowed]}"
                )

            self._states[name] = new_state
            if metadata:
                self._metadata[name].update(metadata)

            logger.info(
                "component lifecycle transition",
                component=name,
                from_state=current.name,
                to_state=new_state.name,
            )

    def state(self, name: str) -> ComponentState:
        """Return the current state of a component.

        Args:
            name: Component identifier.

        Returns:
            Current :class:`ComponentState`.

        Raises:
            KeyError: If ``name`` is not registered.
        """
        if name not in self._states:
            raise KeyError(f"Component '{name}' is not registered.")
        return self._states[name]

    def is_running(self, name: str) -> bool:
        """Return ``True`` if the component is in the RUNNING state."""
        return self._states.get(name) == ComponentState.RUNNING

    def metadata(self, name: str) -> dict[str, Any]:
        """Return metadata recorded for a component."""
        return dict(self._metadata.get(name, {}))

    # ── Introspection ─────────────────────────────────────────────────────────

    def snapshot(self) -> dict[str, str]:
        """Return a dict of ``{name: state_name}`` for all registered components.

        Returns:
            Mapping of component names to their current state string.
        """
        return {name: state.name for name, state in self._states.items()}

    def all_running(self) -> bool:
        """Return ``True`` if every registered component is RUNNING."""
        return all(
            s == ComponentState.RUNNING for s in self._states.values()
        )

    def __repr__(self) -> str:
        summary = ", ".join(
            f"{n}={s.name}" for n, s in self._states.items()
        )
        return f"<LifecycleManager [{summary}]>"
