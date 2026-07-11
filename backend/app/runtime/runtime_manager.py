"""RuntimeManager — multi-runtime lifecycle and dispatch manager.

The RuntimeManager owns all registered inference runtimes and provides
a single entry point for routing generation/chat requests to the
correct backend.

Design
------
- Multiple runtimes can be registered simultaneously (Ollama, vLLM, …).
- One runtime is designated the ``default``.
- All runtimes are initialised and shut down in registration order.
- Health reports are aggregated across all runtimes.

Usage::

    rm = RuntimeManager()
    await rm.initialize()
    await rm.register_runtime("ollama", OllamaRuntime())
    await rm.set_default("ollama")

    response = await rm.generate(GenerateRequest(model="llama3:8b", prompt="Hello"))
    health   = await rm.health()
"""

from __future__ import annotations

from typing import Any

from app.core.logging import get_logger
from app.runtime.runtime import (
    BaseRuntime,
    ChatRequest,
    ChatResponse,
    GenerateRequest,
    GenerateResponse,
)

logger = get_logger(__name__)


class RuntimeManager:
    """Manages the lifecycle of multiple inference runtimes.

    Supports registering any number of :class:`BaseRuntime` implementations
    and routing requests to the default or a named runtime.
    """

    def __init__(self) -> None:
        self._runtimes: dict[str, BaseRuntime] = {}
        self._default: str | None = None
        self._initialized = False

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def initialize(self) -> None:
        """Prepare the manager (does not start runtimes — they start on registration)."""
        self._initialized = True
        logger.info("runtime manager initialized")

    async def shutdown(self) -> None:
        """Shut down all registered runtimes in reverse-registration order."""
        logger.info("runtime manager shutting down", count=len(self._runtimes))
        for name in reversed(list(self._runtimes)):
            try:
                await self._runtimes[name].shutdown()
                logger.info("runtime shut down", name=name)
            except Exception as exc:
                logger.error("runtime shutdown error", name=name, error=str(exc))
        self._runtimes.clear()
        self._default = None
        self._initialized = False

    # ── Registration ──────────────────────────────────────────────────────────

    async def register_runtime(
        self, name: str, runtime: BaseRuntime, *, overwrite: bool = False
    ) -> None:
        """Register and initialise a runtime.

        Args:
            name:      Unique runtime identifier.
            runtime:   A :class:`BaseRuntime` implementation.
            overwrite: Replace an existing runtime with the same name.

        Raises:
            ValueError: If ``name`` is taken and ``overwrite=False``.
        """
        if name in self._runtimes and not overwrite:
            raise ValueError(
                f"Runtime '{name}' is already registered. "
                "Pass overwrite=True to replace it."
            )
        if name in self._runtimes and overwrite:
            await self._runtimes[name].shutdown()

        await runtime.initialize()
        self._runtimes[name] = runtime

        # Auto-assign as default if it's the only runtime
        if self._default is None:
            self._default = name

        logger.info("runtime registered", name=name, runtime=runtime.runtime_name)

    async def unregister_runtime(self, name: str) -> None:
        """Shut down and remove a runtime.

        Args:
            name: The runtime to remove.

        Raises:
            KeyError: If the name is not registered.
        """
        if name not in self._runtimes:
            raise KeyError(f"Runtime '{name}' is not registered.")
        await self._runtimes[name].shutdown()
        del self._runtimes[name]
        if self._default == name:
            self._default = next(iter(self._runtimes), None)
        logger.info("runtime unregistered", name=name)

    async def set_default(self, name: str) -> None:
        """Designate a registered runtime as the default.

        Args:
            name: The runtime to use as default.

        Raises:
            KeyError: If the name is not registered.
        """
        if name not in self._runtimes:
            raise KeyError(
                f"Cannot set default — runtime '{name}' is not registered."
            )
        self._default = name
        logger.info("default runtime set", name=name)

    # ── Dispatch ──────────────────────────────────────────────────────────────

    def get_runtime(self, name: str | None = None) -> BaseRuntime:
        """Return a runtime by name, or the default if ``name`` is ``None``.

        Args:
            name: Runtime identifier, or ``None`` for the default.

        Returns:
            A :class:`BaseRuntime` instance.

        Raises:
            RuntimeError: If no runtimes are registered or default is unset.
            KeyError:     If the named runtime is not found.
        """
        if not self._runtimes:
            raise RuntimeError("No runtimes are registered.")
        if name is None:
            if self._default is None:
                raise RuntimeError("No default runtime is set.")
            return self._runtimes[self._default]
        if name not in self._runtimes:
            available = list(self._runtimes)
            raise KeyError(
                f"Runtime '{name}' not found. Available: {available}"
            )
        return self._runtimes[name]

    async def generate(
        self,
        request: GenerateRequest,
        *,
        runtime_name: str | None = None,
    ) -> GenerateResponse:
        """Route a generation request to the specified (or default) runtime.

        Args:
            request:      The :class:`GenerateRequest` to execute.
            runtime_name: Route to this runtime; uses default if ``None``.

        Returns:
            :class:`GenerateResponse` from the runtime.
        """
        runtime = self.get_runtime(runtime_name)
        logger.debug(
            "routing generate request",
            runtime=runtime.runtime_name,
            model=request.model,
        )
        return await runtime.generate(request)

    async def chat(
        self,
        request: ChatRequest,
        *,
        runtime_name: str | None = None,
    ) -> ChatResponse:
        """Route a chat request to the specified (or default) runtime.

        Args:
            request:      The :class:`ChatRequest` to execute.
            runtime_name: Route to this runtime; uses default if ``None``.

        Returns:
            :class:`ChatResponse` from the runtime.
        """
        runtime = self.get_runtime(runtime_name)
        logger.debug(
            "routing chat request",
            runtime=runtime.runtime_name,
            model=request.model,
        )
        return await runtime.chat(request)

    # ── Introspection ─────────────────────────────────────────────────────────

    def list_runtimes(self) -> list[str]:
        """Return names of all registered runtimes."""
        return sorted(self._runtimes)

    @property
    def default_runtime_name(self) -> str | None:
        """The name of the current default runtime, or ``None``."""
        return self._default

    async def health(self) -> dict[str, Any]:
        """Aggregate health across all registered runtimes.

        Returns:
            ``{runtime_name: health_dict, ...}``
        """
        result: dict[str, Any] = {}
        for name, runtime in self._runtimes.items():
            try:
                result[name] = await runtime.health()
            except Exception as exc:
                result[name] = {
                    "status": "unhealthy",
                    "runtime": name,
                    "error": str(exc),
                }
        return result

    def __repr__(self) -> str:
        return (
            f"<RuntimeManager runtimes={list(self._runtimes)} "
            f"default={self._default!r}>"
        )
