"""Memory package — employee memory management (future).

Sprint 2 provides the interface and an in-process stub implementation.
Production memory backends (Redis short-term, PostgreSQL + pgvector
long-term) will be introduced in future sprints.

Public API::

    from app.memory import BaseMemoryStore, InProcessMemoryStore, MemoryEntry

    store = InProcessMemoryStore()
    await store.set("fact:1", "The capital of France is Paris.")
    entry = await store.get("fact:1")
"""

from app.memory.store import BaseMemoryStore, InProcessMemoryStore, MemoryEntry

__all__ = ["BaseMemoryStore", "InProcessMemoryStore", "MemoryEntry"]
