"""MemoryManager — multi-provider memory orchestration.

The MemoryManager owns all registered memory providers, routes
read/write/search operations to the correct backend, and provides a
unified interface that the rest of the system can use without knowing
which storage backend is active.

Design
------
- Multiple providers can be registered (e.g. ``"in_process"``, ``"redis"``).
- One provider is designated the ``default`` for all un-named operations.
- ``search()`` is routed to the first provider that supports it,
  or a specified provider by name.
- All providers are initialised and shut down in registration order.

Usage::

    mm = MemoryManager()
    await mm.initialize()
    await mm.register_provider("in_process", InProcessMemoryProvider())
    await mm.set("session_123", "The user prefers concise answers.")
    entry = await mm.get("session_123")
"""

from __future__ import annotations

from typing import Any

from app.core.logging import get_logger
from app.memory.memory_provider import (
    BaseMemoryProvider,
    MemoryEntry,
    MemorySearchResult,
)

logger = get_logger(__name__)


class MemoryManager:
    """Manages multiple memory providers and routes operations between them.

    Providers can be registered before or after ``initialize()``.
    The first registered provider automatically becomes the default.
    """

    def __init__(self) -> None:
        self._providers: dict[str, BaseMemoryProvider] = {}
        self._default: str | None = None
        self._initialized = False

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def initialize(self) -> None:
        """Mark the manager as ready. Providers are initialised on registration."""
        self._initialized = True
        logger.info("memory manager initialized")

    async def shutdown(self) -> None:
        """Shut down all providers in reverse-registration order."""
        logger.info("memory manager shutting down", count=len(self._providers))
        for name in reversed(list(self._providers)):
            try:
                await self._providers[name].shutdown()
                logger.info("memory provider shut down", name=name)
            except Exception as exc:
                logger.error(
                    "memory provider shutdown error", name=name, error=str(exc)
                )
        self._providers.clear()
        self._default = None
        self._initialized = False

    # ── Registration ──────────────────────────────────────────────────────────

    async def register_provider(
        self,
        name: str,
        provider: BaseMemoryProvider,
        *,
        overwrite: bool = False,
        make_default: bool = False,
    ) -> None:
        """Register and initialise a memory provider.

        Args:
            name:         Unique provider identifier (e.g. ``"redis"``).
            provider:     A :class:`BaseMemoryProvider` implementation.
            overwrite:    Replace an existing provider with the same name.
            make_default: Make this the default provider.

        Raises:
            ValueError: If ``name`` is taken and ``overwrite=False``.
        """
        if name in self._providers and not overwrite:
            raise ValueError(
                f"Memory provider '{name}' is already registered. "
                "Pass overwrite=True to replace it."
            )
        if name in self._providers and overwrite:
            await self._providers[name].shutdown()

        await provider.initialize()
        self._providers[name] = provider

        if self._default is None or make_default:
            self._default = name

        logger.info(
            "memory provider registered",
            name=name,
            provider=provider.provider_name,
            default=(self._default == name),
        )

    async def set_default(self, name: str) -> None:
        """Set the default memory provider.

        Args:
            name: Registered provider name.

        Raises:
            KeyError: If the provider is not registered.
        """
        if name not in self._providers:
            raise KeyError(f"Cannot set default — provider '{name}' is not registered.")
        self._default = name
        logger.info("default memory provider set", name=name)

    # ── Read / Write ──────────────────────────────────────────────────────────

    async def set(
        self,
        key: str,
        content: str,
        *,
        namespace: str = "default",
        ttl_seconds: int | None = None,
        provider_name: str | None = None,
        **metadata: Any,
    ) -> None:
        """Store a memory entry in the specified (or default) provider.

        Args:
            key:           Unique key within the namespace.
            content:       Text content to store.
            namespace:     Logical namespace for this entry.
            ttl_seconds:   Optional TTL (provider must support it).
            provider_name: Route to this provider; uses default if ``None``.
            **metadata:    Arbitrary metadata attached to the entry.
        """
        provider = self._get_provider(provider_name)
        await provider.set(
            key,
            content,
            namespace=namespace,
            ttl_seconds=ttl_seconds,
            **metadata,
        )
        logger.debug(
            "memory set",
            key=key,
            namespace=namespace,
            provider=provider.provider_name,
        )

    async def get(
        self,
        key: str,
        *,
        namespace: str = "default",
        provider_name: str | None = None,
    ) -> MemoryEntry | None:
        """Retrieve a memory entry by exact key.

        Args:
            key:           The entry's unique key.
            namespace:     The namespace to search in.
            provider_name: Route to this provider; uses default if ``None``.

        Returns:
            A :class:`MemoryEntry`, or ``None`` if not found.
        """
        provider = self._get_provider(provider_name)
        return await provider.get(key, namespace=namespace)

    async def delete(
        self,
        key: str,
        *,
        namespace: str = "default",
        provider_name: str | None = None,
    ) -> None:
        """Delete a memory entry.

        Args:
            key:           The entry's unique key.
            namespace:     The namespace to delete from.
            provider_name: Route to this provider; uses default if ``None``.
        """
        provider = self._get_provider(provider_name)
        await provider.delete(key, namespace=namespace)

    async def clear(
        self,
        *,
        namespace: str = "default",
        provider_name: str | None = None,
    ) -> None:
        """Clear all entries in a namespace.

        Args:
            namespace:     The namespace to clear.
            provider_name: Route to this provider; uses default if ``None``.
        """
        provider = self._get_provider(provider_name)
        await provider.clear(namespace=namespace)

    # ── Search ────────────────────────────────────────────────────────────────

    async def search(
        self,
        query: str,
        *,
        namespace: str = "default",
        limit: int = 10,
        provider_name: str | None = None,
    ) -> MemorySearchResult:
        """Search memory for entries relevant to ``query``.

        Routes to a named provider, or auto-selects the first registered
        provider that supports search.

        Args:
            query:         Natural language or keyword query.
            namespace:     The namespace to search.
            limit:         Maximum results to return.
            provider_name: Force this provider; auto-selects if ``None``.

        Returns:
            A :class:`MemorySearchResult`.

        Raises:
            RuntimeError: If no search-capable provider is available.
        """
        if provider_name is not None:
            provider = self._get_provider(provider_name)
        else:
            provider = self._find_search_provider()

        return await provider.search(query, namespace=namespace, limit=limit)

    def _find_search_provider(self) -> BaseMemoryProvider:
        """Return the first registered provider that supports search."""
        for provider in self._providers.values():
            if provider.supports_search:
                return provider
        raise RuntimeError(
            "No memory provider with search support is registered. "
            "Register a provider with supports_search=True."
        )

    # ── Introspection ─────────────────────────────────────────────────────────

    def list_providers(self) -> list[str]:
        """Return names of all registered providers."""
        return sorted(self._providers)

    def get_provider(self, name: str) -> BaseMemoryProvider:
        """Return a registered provider by name."""
        return self._get_provider(name)

    async def health(self) -> dict[str, Any]:
        """Aggregate health reports from all registered providers.

        Returns:
            ``{provider_name: health_dict, ...}``
        """
        result: dict[str, Any] = {}
        for name, provider in self._providers.items():
            try:
                result[name] = await provider.health()
            except Exception as exc:
                result[name] = {
                    "status": "unhealthy",
                    "provider": name,
                    "error": str(exc),
                }
        return result

    # ── Private helpers ───────────────────────────────────────────────────────

    def _get_provider(self, name: str | None = None) -> BaseMemoryProvider:
        """Resolve a provider by name or return the default."""
        if not self._providers:
            raise RuntimeError("No memory providers are registered.")
        if name is None:
            if self._default is None:
                raise RuntimeError("No default memory provider is set.")
            return self._providers[self._default]
        if name not in self._providers:
            raise KeyError(
                f"Memory provider '{name}' not found. "
                f"Available: {list(self._providers)}"
            )
        return self._providers[name]

    def __repr__(self) -> str:
        return (
            f"<MemoryManager providers={list(self._providers)} "
            f"default={self._default!r}>"
        )
