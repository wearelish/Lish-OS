"""Knowledge package — persistent memory and knowledge engine for Lish OS.

This package provides long-term memory so Lish OS remembers previous work
instead of starting from scratch on every task.

Classes
-------
MemoryStore          — SQLite-backed persistent store (stdlib sqlite3 only).
MemoryIndexer        — TF-IDF keyword index over stored memories.
MemoryRetriever      — Unified keyword + semantic search dispatcher.
MemoryRanker         — Importance × recency × relevance scoring.
KnowledgeMemoryManager — Orchestration: store, search, consolidate.
KnowledgeEngine      — Top-level facade + planner/repo integration hooks.
"""

from app.knowledge.store import MemoryStore, MemoryRecord, MemoryType
from app.knowledge.indexer import MemoryIndexer
from app.knowledge.retriever import MemoryRetriever
from app.knowledge.ranker import MemoryRanker
from app.knowledge.manager import KnowledgeMemoryManager
from app.knowledge.engine import KnowledgeEngine

__all__ = [
    "MemoryStore",
    "MemoryRecord",
    "MemoryType",
    "MemoryIndexer",
    "MemoryRetriever",
    "MemoryRanker",
    "KnowledgeMemoryManager",
    "KnowledgeEngine",
]
