"""MemoryRetriever — unified keyword + semantic search dispatcher.

Combines three search strategies:
1. FTS5 full-text search (fast, lexical, handles typos poorly)
2. TF-IDF cosine similarity via MemoryIndexer (semantic relevance)
3. Tag-based exact filter (fast lookup by tag)

Results from each strategy are merged, deduplicated, and passed to
MemoryRanker for final scoring.

Supports:
- keyword_search(query)          — FTS5 + TF-IDF merged
- semantic_search(query)         — TF-IDF cosine only
- repository_search(repo_id)     — all memories for a repository
- global_search(query)           — no repo scope filter
- tagged_search(tags)            — exact tag match
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.core.logging import get_logger
from app.knowledge.ranker import MemoryRanker

if TYPE_CHECKING:
    from app.knowledge.indexer import MemoryIndexer
    from app.knowledge.store import MemoryRecord, MemoryStore

logger = get_logger(__name__)


class MemoryRetriever:
    """Dispatch search queries across FTS and TF-IDF backends.

    Args:
        store:   The MemoryStore to search.
        indexer: The MemoryIndexer for TF-IDF cosine search.
        ranker:  The MemoryRanker for final score ordering.
    """

    def __init__(
        self,
        store: "MemoryStore",
        indexer: "MemoryIndexer",
        ranker: MemoryRanker | None = None,
    ) -> None:
        self._store   = store
        self._indexer = indexer
        self._ranker  = ranker or MemoryRanker()

    # ── Public ────────────────────────────────────────────────────────────────

    def search(
        self,
        query: str,
        *,
        repository_id: str | None = None,
        limit: int = 10,
        min_score: float = 0.0,
        memory_type: str | None = None,
    ) -> list[tuple["MemoryRecord", float]]:
        """Unified search: FTS + TF-IDF merged and ranked.

        Args:
            query:         Natural language or keyword query.
            repository_id: Restrict to a specific repository (None = global).
            limit:         Maximum results after ranking.
            min_score:     Minimum final score threshold.
            memory_type:   Filter by memory type string.

        Returns:
            Ranked list of (MemoryRecord, final_score).
        """
        if not query.strip():
            return []

        # 1. FTS search
        fts_results = self._store.fts_search(query, limit=limit * 3)
        fts_by_id: dict[str, tuple["MemoryRecord", float]] = {
            r.memory_id: (r, s) for r, s in fts_results
        }

        # 2. TF-IDF cosine search
        tfidf_hits = self._indexer.search(query, top_k=limit * 3)
        tfidf_by_id: dict[str, float] = {mid: s for mid, s in tfidf_hits}

        # 3. Merge: union of both result sets
        all_ids = set(fts_by_id) | set(tfidf_by_id)
        merged: dict[str, tuple["MemoryRecord", float]] = {}

        for mid in all_ids:
            if mid in fts_by_id:
                rec, fts_s = fts_by_id[mid]
            else:
                rec = self._store.get(mid)
                if rec is None:
                    continue
                fts_s = 0.0
            tfidf_s = tfidf_by_id.get(mid, 0.0)
            # Normalise FTS score (bm25 is already ~0-1 from our store)
            combined = max(fts_s, tfidf_s)
            merged[mid] = (rec, combined)

        candidates = list(merged.values())

        # 4. Apply filters
        if repository_id is not None:
            candidates = [
                (r, s) for r, s in candidates
                if r.repository_id == repository_id
            ]
        if memory_type is not None:
            type_val = memory_type.lower()
            candidates = [
                (r, s) for r, s in candidates
                if (r.type.value if hasattr(r.type, "value") else r.type) == type_val
            ]

        # 5. Rank
        ranked = self._ranker.rank(candidates)

        # 6. Filter by min_score and truncate
        result = [(r, s) for r, s in ranked if s >= min_score]
        return result[:limit]

    def semantic_search(
        self,
        query: str,
        *,
        repository_id: str | None = None,
        limit: int = 10,
    ) -> list[tuple["MemoryRecord", float]]:
        """TF-IDF cosine search only (no FTS)."""
        hits = self._indexer.search(query, top_k=limit * 2)
        candidates: list[tuple["MemoryRecord", float]] = []
        for mid, score in hits:
            rec = self._store.get(mid)
            if rec is None:
                continue
            if repository_id is not None and rec.repository_id != repository_id:
                continue
            candidates.append((rec, score))
        return self._ranker.rank(candidates)[:limit]

    def repository_search(
        self,
        repository_id: str,
        *,
        limit: int = 50,
        order_by: str = "importance_score DESC",
    ) -> list["MemoryRecord"]:
        """Return all memories scoped to a repository, ordered by importance."""
        return self._store.list_all(
            repository_id=repository_id,
            limit=limit,
            order_by=order_by,
        )

    def tag_search(
        self,
        tags: list[str],
        *,
        limit: int = 20,
    ) -> list["MemoryRecord"]:
        """Return memories that have ALL of the specified tags."""
        return self._store.list_all(tags=tags, limit=limit)

    def recent(self, *, limit: int = 20) -> list["MemoryRecord"]:
        """Return most recently created memories."""
        return self._store.list_all(limit=limit, order_by="created_at DESC")

    def important(self, *, limit: int = 20, min_importance: float = 0.7) -> list["MemoryRecord"]:
        """Return high-importance memories."""
        all_recs = self._store.list_all(
            limit=limit * 2, order_by="importance_score DESC"
        )
        return [r for r in all_recs if r.importance_score >= min_importance][:limit]
