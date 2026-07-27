"""MemoryIndexer — TF-IDF keyword index over stored memories.

Builds an in-memory TF-IDF index from MemoryRecord title+summary+content.
Used by MemoryRetriever for semantic-similarity scoring without any
external ML dependencies.

Design
------
- Pure Python stdlib only (math, re, collections).
- Index is rebuilt lazily (on first search after a save) or explicitly
  via ``rebuild()``.
- ``cosine_similarity(query, memory_id)`` returns 0.0–1.0.
- Stop words are filtered for better signal-to-noise ratio.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from typing import TYPE_CHECKING

from app.core.logging import get_logger

if TYPE_CHECKING:
    from app.knowledge.store import MemoryRecord, MemoryStore

logger = get_logger(__name__)

# ── Stop words ────────────────────────────────────────────────────────────────

_STOP_WORDS = frozenset(
    "a an the and or but in on at to for of with by from is are was were be "
    "been being have has had do does did will would could should may might "
    "shall can this that these those it its i we you he she they them their "
    "our your my his her who what which when where how all any some no not "
    "as if then than so just also only even very quite already often because "
    "about after before between during into through under over above below "
    "the to a of".split()
)


# ── Tokeniser ─────────────────────────────────────────────────────────────────

def _tokenise(text: str) -> list[str]:
    """Lowercase, strip punctuation, remove stop words, return token list."""
    tokens = re.findall(r"[a-z0-9_]+", text.lower())
    return [t for t in tokens if t not in _STOP_WORDS and len(t) > 1]


# ── MemoryIndexer ─────────────────────────────────────────────────────────────

class MemoryIndexer:
    """Builds and queries a TF-IDF index over MemoryRecord text fields.

    Args:
        store: The MemoryStore to index (used for full rebuilds).
    """

    def __init__(self) -> None:
        # memory_id → Counter of term frequencies (normalised)
        self._tf:  dict[str, dict[str, float]] = {}
        # term → set of memory_ids containing that term
        self._idf: dict[str, float] = {}
        # all memory ids in index
        self._doc_ids: set[str] = set()
        self._dirty = True

    # ── Public ────────────────────────────────────────────────────────────────

    def index_record(self, record: "MemoryRecord") -> None:
        """Add or update a single record in the index."""
        text = f"{record.title} {record.summary} {record.content} {' '.join(record.tags)}"
        tokens = _tokenise(text)
        if not tokens:
            return
        tf_raw = Counter(tokens)
        total = len(tokens)
        # Normalise TF
        self._tf[record.memory_id] = {
            term: count / total for term, count in tf_raw.items()
        }
        self._doc_ids.add(record.memory_id)
        self._dirty = True

    def remove_record(self, memory_id: str) -> None:
        """Remove a record from the index."""
        self._tf.pop(memory_id, None)
        self._doc_ids.discard(memory_id)
        self._dirty = True

    def rebuild(self, records: "list[MemoryRecord]") -> None:
        """Rebuild the full index from a list of records."""
        self._tf.clear()
        self._doc_ids.clear()
        for record in records:
            self.index_record(record)
        self._compute_idf()
        self._dirty = False
        logger.debug("memory index rebuilt", docs=len(self._doc_ids))

    def search(self, query: str, *, top_k: int = 20) -> list[tuple[str, float]]:
        """Return top-k (memory_id, cosine_score) pairs for a query.

        Args:
            query: Natural-language or keyword query string.
            top_k: Maximum results to return.

        Returns:
            List of (memory_id, score) sorted by score descending.
        """
        if self._dirty:
            self._compute_idf()
            self._dirty = False

        q_tokens = _tokenise(query)
        if not q_tokens:
            return []

        q_count = Counter(q_tokens)
        total_q = len(q_tokens)
        q_tf = {t: c / total_q for t, c in q_count.items()}

        # Build query TF-IDF vector
        q_vec: dict[str, float] = {}
        for term, tf in q_tf.items():
            idf = self._idf.get(term, 0.0)
            q_vec[term] = tf * idf

        if not q_vec:
            return []

        scores: list[tuple[str, float]] = []
        for mid, doc_tf in self._tf.items():
            score = self._cosine(q_vec, doc_tf)
            if score > 0:
                scores.append((mid, score))

        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:top_k]

    def query_vector(self, query: str) -> dict[str, float]:
        """Return the TF-IDF vector for a query string (for ranking)."""
        if self._dirty:
            self._compute_idf()
            self._dirty = False
        q_tokens = _tokenise(query)
        if not q_tokens:
            return {}
        q_count = Counter(q_tokens)
        total_q = len(q_tokens)
        return {
            t: (c / total_q) * self._idf.get(t, 0.0)
            for t, c in q_count.items()
        }

    # ── Private ───────────────────────────────────────────────────────────────

    def _compute_idf(self) -> None:
        """Recompute IDF for all terms in the index."""
        n = len(self._doc_ids)
        if n == 0:
            self._idf = {}
            return
        df: dict[str, int] = defaultdict(int)
        for doc_tf in self._tf.values():
            for term in doc_tf:
                df[term] += 1
        self._idf = {
            term: math.log((n + 1) / (count + 1)) + 1.0
            for term, count in df.items()
        }

    @staticmethod
    def _cosine(vec_a: dict[str, float], vec_b: dict[str, float]) -> float:
        """Cosine similarity between two sparse TF-IDF vectors."""
        common = set(vec_a) & set(vec_b)
        if not common:
            return 0.0
        dot   = sum(vec_a[t] * vec_b.get(t, 0.0) for t in common)
        mag_a = math.sqrt(sum(v * v for v in vec_a.values()))
        mag_b = math.sqrt(sum(v * v for v in vec_b.values()))
        if mag_a == 0 or mag_b == 0:
            return 0.0
        return dot / (mag_a * mag_b)
