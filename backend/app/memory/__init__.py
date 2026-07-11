"""Memory package — multi-provider memory management.

Sub-modules
-----------
memory_provider.py  BaseMemoryProvider ABC + MemoryEntry / MemorySearchResult.
memory_manager.py   MemoryManager — routes operations across providers.
context_manager.py  ContextManager — per-session sliding context window.
store.py            Sprint 2 InProcessMemoryStore stub (preserved for compat).

Public API::

    from app.memory import (
        BaseMemoryProvider, MemoryEntry, MemorySearchResult,
        MemoryManager, ContextManager,
    )
"""

from app.memory.context_manager import ContextManager
from app.memory.memory_manager import MemoryManager
from app.memory.memory_provider import (
    BaseMemoryProvider,
    MemoryEntry,
    MemorySearchResult,
)

# Sprint 2 backward-compat re-exports
from app.memory.store import BaseMemoryStore, InProcessMemoryStore

__all__ = [
    # Sprint 3
    "BaseMemoryProvider",
    "MemoryEntry",
    "MemorySearchResult",
    "MemoryManager",
    "ContextManager",
    # Sprint 2 compat
    "BaseMemoryStore",
    "InProcessMemoryStore",
]
