"""Memory store interface (stub).

AI employees need persistent memory across sessions.  This module defines
the contract for a memory store and provides a simple in-process
implementation backed by a plain dict.

Future implementations will persist to PostgreSQL (long-term, vector
search via pgvector) and Redis (short-term, conversation window).

Vocabulary
----------
- **Short-term memory**: The current conversation window — recent messages
  and intermediate results for a running task.
- **Long-term memory**: Persisted facts, skills, and episodic memories
  retrieved via semantic search.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class MemoryEntry:
    """A single memory record.

    Attributes:
        key:       Unique identifier for this memory entry.
        content:   The text or data stored.
        metadata:  Optional metadata tags (source, timestamp, etc.).
    """

    key: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)


class BaseMemoryStore(ABC):
    """Abstract interface for an employee memory store.

    Both short-term (session) and long-term (persistent) stores
    implement this interface so consumers are storage-agnostic.
    """

    @abstractmethod
    async def set(self, key: str, content: str, **metadata: Any) -> None:
        """Store or overwrite a memory entry.

        Args:
            key:       Unique key for this entry.
            content:   Text content to store.
            **metadata: Arbitrary metadata attached to the entry.
        """
        ...

    @abstractmethod
    async def get(self, key: str) -> MemoryEntry | None:
        """Retrieve a memory entry by key.

        Args:
            key: The entry's unique key.

        Returns:
            A :class:`MemoryEntry`, or ``None`` if not found.
        """
        ...

    @abstractmethod
    async def delete(self, key: str) -> None:
        """Remove a memory entry.

        Args:
            key: The entry's unique key.
        """
        ...

    @abstractmethod
    async def clear(self) -> None:
        """Remove all entries from this store."""
        ...


class InProcessMemoryStore(BaseMemoryStore):
    """Simple in-process memory store backed by a plain dict.

    Suitable for development and testing only — data is lost on restart.
    Replace with a Redis or PostgreSQL implementation for production.
    """

    def __init__(self) -> None:
        self._store: dict[str, MemoryEntry] = {}

    async def set(self, key: str, content: str, **metadata: Any) -> None:
        self._store[key] = MemoryEntry(key=key, content=content, metadata=metadata)

    async def get(self, key: str) -> MemoryEntry | None:
        return self._store.get(key)

    async def delete(self, key: str) -> None:
        self._store.pop(key, None)

    async def clear(self) -> None:
        self._store.clear()

    def __len__(self) -> int:
        return len(self._store)
