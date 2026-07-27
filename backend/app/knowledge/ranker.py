"""MemoryRanker — importance × recency × relevance scoring.

Produces a final ranked score for each candidate memory given a query.

Score formula
-------------
    final = relevance * importance_weight * recency_weight

    relevance       = normalised cosine / FTS score (0.0 – 1.0)
    importance_weight = 0.5 + 0.5 * importance_score   (0.5 – 1.0)
    recency_weight  = exp(-λ * age_days)                (0.0 – 1.0)
        where λ = ln(2) / half_life_days (default 30d half-life)

Critical memories (importance_score == 1.0) receive a floor of 0.8
regardless of age, so they always surface.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.knowledge.store import MemoryRecord


# ── Constants ─────────────────────────────────────────────────────────────────

_HALF_LIFE_DAYS  = 30.0          # recency half-life
_LAMBDA          = math.log(2) / _HALF_LIFE_DAYS
_CRITICAL_FLOOR  = 0.8           # minimum score for importance == 1.0
_IMPORTANCE_MIN  = 0.5           # weight floor when importance == 0.0


class MemoryRanker:
    """Rank candidate memories by relevance, importance, and recency.

    Args:
        half_life_days: Age at which recency weight reaches 0.5.
                        Default 30 days.
    """

    def __init__(self, half_life_days: float = _HALF_LIFE_DAYS) -> None:
        self._lambda = math.log(2) / max(half_life_days, 1.0)

    # ── Public ────────────────────────────────────────────────────────────────

    def rank(
        self,
        candidates: list[tuple["MemoryRecord", float]],
        *,
        now: datetime | None = None,
    ) -> list[tuple["MemoryRecord", float]]:
        """Rank a list of (record, raw_relevance) pairs.

        Args:
            candidates: List of (MemoryRecord, raw_relevance_score) where
                        raw_relevance is already normalised 0.0 – 1.0.
            now:        Reference time for recency calculation.
                        Defaults to UTC now.

        Returns:
            Sorted list of (MemoryRecord, final_score) descending.
        """
        if not candidates:
            return []

        now = now or datetime.now(timezone.utc)

        scored: list[tuple["MemoryRecord", float]] = []
        for record, relevance in candidates:
            final = self._score(record, relevance, now)
            scored.append((record, final))

        scored.sort(key=lambda x: x[1], reverse=True)
        return scored

    def score_single(
        self,
        record: "MemoryRecord",
        relevance: float,
        *,
        now: datetime | None = None,
    ) -> float:
        """Score a single record."""
        return self._score(record, relevance, now or datetime.now(timezone.utc))

    # ── Private ───────────────────────────────────────────────────────────────

    def _score(
        self,
        record: "MemoryRecord",
        relevance: float,
        now: datetime,
    ) -> float:
        importance = max(0.0, min(1.0, record.importance_score))
        recency    = self._recency_weight(record.created_at, now)
        importance_w = _IMPORTANCE_MIN + (1.0 - _IMPORTANCE_MIN) * importance
        final = relevance * importance_w * recency

        # Critical floor: never let importance=1.0 memories sink below 0.8
        if importance >= 1.0:
            final = max(final, _CRITICAL_FLOOR * relevance if relevance > 0 else 0.0)

        return round(final, 6)

    def _recency_weight(self, created_at_iso: str, now: datetime) -> float:
        """Compute exponential recency decay from a creation timestamp."""
        try:
            created = datetime.fromisoformat(created_at_iso)
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            age_days = (now - created).total_seconds() / 86400.0
            return math.exp(-self._lambda * max(age_days, 0.0))
        except (ValueError, TypeError):
            return 1.0   # if timestamp is unparseable, treat as brand new
