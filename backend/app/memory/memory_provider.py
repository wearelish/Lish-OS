"""BaseMemoryProvider — abstract interface for all memory backends.

Memory providers give AI employees access to persistent storage.
Different backends serve different needs:

- **InProcess**  — dict-backed, dev/testing only, lost on restart.
- **Redis**      — short-term session memory, fast TTL-based expiry.
- **PostgreSQL** — long-term structured memory, query-able.
- **pgvector**   — long-term semantic memory, similarity search.

All backends implement this interface so the MemoryManager and
employees are completely storage-agnostic.

Usage::

    class RedisMemoryProvider(BaseMemoryProvider):
        provider_name = "redis"

        async def set(self, key, content, **metadata): ...
        async def get(self, key): ...
        async def search(self, query, limit=10): ...
        # ... etc.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


# ── Value objects ─────────────────────────────────────────────────────────────


@dataclass
class MemoryEntry:
    """A single stored memory record.

    Attributes:
        key:       Unique identifier within this provider's namespace.
        content:   Text content of the memory.
        namespace: Logical grouping (e.g. employee id, session id).
        metadata:  Arbitrary key-value tags for filtering and retrieval.
        score:     Relevance score, populated during similarity search.
    """

    key: str
    content: str
    namespace: str = "default"
    metadata: dict[str, Any] = field(default_factory=dict)
    score: float | None = None


@dataclass
class MemorySearchResult:
    """Results from a semantic or keyword search.

    Attributes:
        entries: Ordered list of matching entries (most relevant first).
        total:   Total number of matching entries in the store.
        query:   The original search query string.
    """

    entries: list[MemoryEntry]
    total: int
    query: str


# ── Abstract base ─────────────────────────────────────────────────────────────


class BaseMemoryProvider(ABC):
    """Abstract base class for all memory storage backends.

    Class attributes:
        provider_name:    Unique human-readable name (e.g. ``"redis"``).
        supports_search:  ``True`` if this provider supports semantic/keyword search.
        supports_ttl:     ``True`` if entries can have time-to-live expiry.
    """

    provider_name: str = ""
    supports_search: bool = False
    supports_ttl: bool = False

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    @abstractmethod
    async def initialize(self) -> None:
        """Establish connections and verify the backend is reachable.

        Called once by MemoryManager during Kernel startup.
        """
        ...

    @abstractmethod
    async def shutdown(self) -> None:
        """Release all resources held by this provider.

        Called once by MemoryManager during Kernel shutdown.
        """
        ...

    # ── CRUD ─────────────────────────────────────────────────────────────────

    @abstractmethod
    async def set(
        self,
        key: str,
        content: str,
        *,
        namespace: str = "default",
        ttl_seconds: int | None = None,
        **metadata: Any,
    ) -> None:
        """Store or overwrite a memory entry.

        Args:
            key:         Unique key within the namespace.
            content:     Text content to store.
            namespace:   Logical namespace (e.g. employee id).
            ttl_seconds: Optional expiry in seconds (provider must support TTL).
            **metadata:  Arbitrary metadata attached to the entry.
        """
        ...

    @abstractmethod
    async def get(self, key: str, *, namespace: str = "default") -> MemoryEntry | None:
        """Retrieve a memory entry by exact key.

        Args:
            key:       The entry's unique key.
            namespace: The namespace to look in.

        Returns:
            A :class:`MemoryEntry`, or ``None`` if not found.
        """
        ...

    @abstractmethod
    async def delete(self, key: str, *, namespace: str = "default") -> None:
        """Remove a memory entry.

        Args:
            key:       The entry's unique key.
            namespace: The namespace to delete from.
        """
        ...

    @abstractmethod
    async def list_keys(
        self,
        *,
        namespace: str = "default",
        limit: int = 100,
        offset: int = 0,
    ) -> list[str]:
        """List keys in a namespace.

        Args:
            namespace: The namespace to list.
            limit:     Maximum number of keys to return.
            offset:    Number of keys to skip.

        Returns:
            List of key strings.
        """
        ...

    @abstractmethod
    async def clear(self, *, namespace: str = "default") -> None:
        """Remove all entries in a namespace.

        Args:
            namespace: The namespace to clear.
        """
        ...

    # ── Search (optional) ─────────────────────────────────────────────────────

    async def search(
        self,
        query: str,
        *,
        namespace: str = "default",
        limit: int = 10,
    ) -> MemorySearchResult:
        """Search for entries relevant to ``query``.

        Default implementation raises ``NotImplementedError``.
        Providers that set ``supports_search = True`` must override this.

        Args:
            query:     Natural language or keyword query.
            namespace: The namespace to search.
            limit:     Maximum number of results to return.

        Returns:
            A :class:`MemorySearchResult`.
        """
        raise NotImplementedError(
            f"Provider '{self.provider_name}' does not support search. "
            "Use a provider with supports_search=True."
        )

    # ── Health ────────────────────────────────────────────────────────────────

    @abstractmethod
    async def health(self) -> dict[str, Any]:
        """Return a health status dict for this provider.

        Must include at minimum:
            ``{"status": "healthy"|"unhealthy", "provider": self.provider_name}``

        Returns:
            Health status dictionary.
        """
        ...

    def __repr__(self) -> str:
        return (
            f"<{self.__class__.__name__} "
            f"name={self.provider_name!r} "
            f"search={self.supports_search}>"
        )
