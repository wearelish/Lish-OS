"""KnowledgeMemoryManager — orchestration layer.

Owns the MemoryStore, MemoryIndexer, MemoryRetriever, and MemoryRanker.
Provides the high-level operations used by KnowledgeEngine and the API:
  - store()        — save a memory and update the index
  - search()       — dispatch to MemoryRetriever
  - get()          — single-record fetch
  - delete()       — remove record and de-index
  - consolidate()  — merge duplicates, purge obsoletes
  - index_all()    — rebuild the TF-IDF index from the full store

All public methods are synchronous (called inside asyncio.to_thread by
KnowledgeEngine for async callers).
"""

from __future__ import annotations

from typing import Any

from app.core.logging import get_logger
from app.knowledge.indexer import MemoryIndexer
from app.knowledge.ranker import MemoryRanker
from app.knowledge.retriever import MemoryRetriever
from app.knowledge.store import MemoryRecord, MemoryStore, MemoryType

logger = get_logger(__name__)

# Importance thresholds for automatic deduplication
_DEDUP_IMPORTANCE_KEEP = 1.0   # always keep critical memories


class KnowledgeMemoryManager:
    """Orchestrates store, indexer, retriever, and ranker.

    Args:
        store:   A MemoryStore instance (default: in-memory SQLite).
        indexer: A MemoryIndexer instance (default: new empty indexer).
    """

    def __init__(
        self,
        store: MemoryStore | None = None,
        indexer: MemoryIndexer | None = None,
    ) -> None:
        self._store   = store   or MemoryStore()      # :memory: default
        self._indexer = indexer or MemoryIndexer()
        self._ranker  = MemoryRanker()
        self._retriever = MemoryRetriever(
            store=self._store,
            indexer=self._indexer,
            ranker=self._ranker,
        )

    # ── Core operations ───────────────────────────────────────────────────────

    def store(self, record: MemoryRecord) -> MemoryRecord:
        """Persist a memory record and update the TF-IDF index.

        Args:
            record: The MemoryRecord to save.

        Returns:
            The saved record (with updated_at set).
        """
        saved = self._store.save(record)
        self._indexer.index_record(saved)
        logger.debug("memory stored", memory_id=saved.memory_id, type=saved.type)
        return saved

    def get(self, memory_id: str) -> MemoryRecord | None:
        """Fetch a record by ID."""
        return self._store.get(memory_id)

    def delete(self, memory_id: str) -> bool:
        """Delete a record and remove it from the index."""
        deleted = self._store.delete(memory_id)
        if deleted:
            self._indexer.remove_record(memory_id)
        return deleted

    def search(
        self,
        query: str,
        *,
        repository_id: str | None = None,
        limit: int = 10,
        min_score: float = 0.0,
        memory_type: str | None = None,
    ) -> list[tuple[MemoryRecord, float]]:
        """Search memories. Returns (record, score) pairs ranked best-first."""
        return self._retriever.search(
            query,
            repository_id=repository_id,
            limit=limit,
            min_score=min_score,
            memory_type=memory_type,
        )

    def repository_memories(
        self,
        repository_id: str,
        *,
        limit: int = 50,
    ) -> list[MemoryRecord]:
        """Return all memories for a specific repository."""
        return self._retriever.repository_search(repository_id, limit=limit)

    def recent(self, *, limit: int = 20) -> list[MemoryRecord]:
        """Return most recently created memories."""
        return self._retriever.recent(limit=limit)

    def list_all(
        self,
        *,
        memory_type: MemoryType | str | None = None,
        repository_id: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[MemoryRecord]:
        """List memories with optional filters."""
        return self._store.list_all(
            memory_type=memory_type,
            repository_id=repository_id,
            limit=limit,
            offset=offset,
        )

    def count(self, *, memory_type: MemoryType | str | None = None) -> int:
        return self._store.count(memory_type=memory_type)

    # ── Consolidation ─────────────────────────────────────────────────────────

    def consolidate(
        self,
        *,
        max_age_days: int = 90,
        min_importance: float = 0.3,
    ) -> dict[str, int]:
        """Merge duplicates and purge obsolete memories.

        Returns:
            Dict with keys ``merged``, ``deleted``.
        """
        merged  = self._merge_duplicates()
        deleted = self._store.delete_obsolete(
            max_age_days=max_age_days,
            min_importance=min_importance,
        )
        # Rebuild index after consolidation
        self.index_all()
        logger.info(
            "memory consolidation complete",
            merged=merged,
            deleted=deleted,
        )
        return {"merged": merged, "deleted": deleted}

    def index_all(self) -> int:
        """Rebuild the full TF-IDF index. Returns record count."""
        records = self._store.list_all(limit=10_000)
        self._indexer.rebuild(records)
        return len(records)

    # ── Private helpers ───────────────────────────────────────────────────────

    def _merge_duplicates(self) -> int:
        """Merge duplicate memories (same title+type). Returns merge count."""
        all_records = self._store.list_all(limit=10_000)
        # Group by (title_lower, type)
        groups: dict[tuple[str, str], list[MemoryRecord]] = {}
        for rec in all_records:
            type_v = rec.type.value if hasattr(rec.type, "value") else rec.type
            key = (rec.title.lower().strip(), type_v)
            groups.setdefault(key, []).append(rec)

        merged = 0
        for (title, _), group in groups.items():
            if len(group) < 2:
                continue
            # Sort: keep highest importance, or most recent
            group.sort(key=lambda r: (r.importance_score, r.updated_at), reverse=True)
            keep = group[0]
            for dup in group[1:]:
                # Merge tags into the kept record
                combined_tags = list(set(keep.tags + dup.tags))
                keep.tags = combined_tags
                # Merge content if different and kept is not critical
                if keep.importance_score < _DEDUP_IMPORTANCE_KEEP:
                    if len(dup.content) > len(keep.content):
                        keep.content = dup.content
                self._store.delete(dup.memory_id)
                self._indexer.remove_record(dup.memory_id)
                merged += 1
            if merged:
                self._store.save(keep)
                self._indexer.index_record(keep)

        return merged
