"""ToolRanking — deterministic scoring and ranking of tool candidates.

Isolated ranking logic consumed by :class:`~app.tools.tool_selector.ToolSelector`.
Given a task description and a list of tool capabilities, it computes a
composite score for each tool and returns a stable, deterministic ordering.

Score composition (all components normalised to 0.0–1.0):

    raw_score = (
        keyword_score   * 0.40   # keyword hits relative to task terms
        + capability_score * 0.25   # declared capability matches
        + priority_score   * 0.20   # tool base priority (1–10)
        + speed_score      * 0.10   # estimated speed
        + cost_score       * 0.05   # estimated cost (inverse)
    )

    final_score = raw_score * capability.confidence_weight

Tie-breaking is by tool name (lexicographic ascending) so ordering is
always stable across Python versions and dictionary insertion orders.

Classes
-------
RankedCandidate   — a single scored tool with explanation.
ToolRanking       — stateless scoring engine.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.tools.tool_capability import ToolCapability, cost_score, speed_score

# ── RankedCandidate ───────────────────────────────────────────────────────────


@dataclass
class RankedCandidate:
    """A tool candidate with its selection score and explanation.

    Attributes:
        tool_name:         Unique name of the candidate tool.
        capability:        The :class:`ToolCapability` instance.
        score:             Composite score (0.0–1.0+; higher = better fit).
        confidence:        Normalised confidence derived from the score and
                           the capability's ``confidence_weight`` (0.0–1.0).
        matched_keywords:  Task terms that hit at least one tool keyword.
        matched_capabilities: Capability tags present in both the task
                               hints and the tool's declared capabilities.
        reason:            Human-readable explanation of why this tool was
                           selected, for display and future planner use.
        score_breakdown:   Per-component score dict for debugging.
    """

    tool_name: str
    capability: ToolCapability
    score: float
    confidence: float
    matched_keywords: list[str]
    matched_capabilities: list[str]
    reason: str
    score_breakdown: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "tool_name": self.tool_name,
            "score": round(self.score, 4),
            "confidence": round(self.confidence, 4),
            "matched_keywords": self.matched_keywords,
            "matched_capabilities": self.matched_capabilities,
            "reason": self.reason,
            "score_breakdown": {
                k: round(v, 4) for k, v in self.score_breakdown.items()
            },
            "capability": self.capability.to_dict(),
        }

    def __repr__(self) -> str:
        return (
            f"<RankedCandidate tool={self.tool_name!r} "
            f"score={self.score:.3f} "
            f"confidence={self.confidence:.3f}>"
        )


# ── ToolRanking ───────────────────────────────────────────────────────────────

# Component weights — sum to 1.0
_W_KEYWORD = 0.40
_W_CAPABILITY = 0.25
_W_PRIORITY = 0.20
_W_SPEED = 0.10
_W_COST = 0.05

_PRIORITY_MIN = 1
_PRIORITY_MAX = 10


class ToolRanking:
    """Deterministic scoring engine for tool candidates.

    Stateless — every call to :meth:`rank` is independent.  No caches,
    no mutable state.

    Usage::

        ranking = ToolRanking()
        candidates = ranking.rank(
            task="execute a shell command",
            capabilities=[shell_cap, python_cap, file_cap],
            hint_capabilities=["command_execution"],
        )
        best = candidates[0]
        print(best.tool_name, best.score, best.reason)
    """

    # ── Public API ────────────────────────────────────────────────────────────

    def rank(
        self,
        task: str,
        capabilities: list[ToolCapability],
        *,
        hint_capabilities: list[str] | None = None,
        top_k: int | None = None,
        min_score: float = 0.0,
    ) -> list[RankedCandidate]:
        """Score and rank *capabilities* against *task*.

        Args:
            task:               Natural-language task description.
            capabilities:       List of :class:`ToolCapability` to score.
            hint_capabilities:  Extra capability tags the caller wants to
                                match (e.g. inferred from task category).
            top_k:              If set, return only the top-k results.
            min_score:          Discard candidates scoring below this.

        Returns:
            Sorted list of :class:`RankedCandidate` (highest score first).
            Ties broken by ``tool_name`` ascending.
        """
        hint_capabilities = hint_capabilities or []
        task_terms = self._extract_terms(task)

        candidates: list[RankedCandidate] = []
        for cap in capabilities:
            candidate = self._score(task_terms, cap, hint_capabilities)
            if candidate.score >= min_score:
                candidates.append(candidate)

        # Primary: score descending; secondary: tool_name ascending (stable)
        candidates.sort(key=lambda c: (-c.score, c.tool_name))

        if top_k is not None:
            candidates = candidates[:top_k]
        return candidates

    def score_one(
        self,
        task: str,
        capability: ToolCapability,
        *,
        hint_capabilities: list[str] | None = None,
    ) -> RankedCandidate:
        """Score a single capability against *task*.

        Convenience wrapper around :meth:`rank` for single-tool inspection.

        Args:
            task:              Task description.
            capability:        Capability to score.
            hint_capabilities: Extra capability hint tags.

        Returns:
            A :class:`RankedCandidate` for the given capability.
        """
        return self._score(
            self._extract_terms(task),
            capability,
            hint_capabilities or [],
        )

    # ── Private helpers ───────────────────────────────────────────────────────

    @staticmethod
    def _extract_terms(text: str) -> list[str]:
        """Tokenise *text* into lowercase, alphanumeric terms.

        Strips punctuation and splits on whitespace.  Duplicate terms are
        preserved so frequency information is available.

        Args:
            text: Natural-language string.

        Returns:
            List of lowercase tokens.
        """
        return re.findall(r"[a-z0-9]+", text.lower())

    @staticmethod
    def _keyword_score(
        task_terms: list[str], cap: ToolCapability
    ) -> tuple[float, list[str]]:
        """Compute keyword overlap score.

        Returns the fraction of unique task terms that match at least one
        keyword, clamped to [0, 1].  Also returns the matched terms list.

        Args:
            task_terms: Lowercased tokens from the task description.
            cap:        Tool capability to match against.

        Returns:
            ``(score, matched_terms_list)``
        """
        if not cap.keywords or not task_terms:
            return 0.0, []
        kw_set = {k.lower() for k in cap.keywords}
        unique_terms = set(task_terms)
        matched = sorted(unique_terms & kw_set)
        score = len(matched) / max(len(unique_terms), 1)
        return min(score, 1.0), matched

    @staticmethod
    def _capability_score(
        hint_caps: list[str],
        cap: ToolCapability,
    ) -> tuple[float, list[str]]:
        """Compute capability tag overlap score.

        Returns the fraction of hint capabilities that the tool declares,
        clamped to [0, 1].  Also returns matched capability tags.

        Args:
            hint_caps: Capability tags inferred from the task.
            cap:       Tool capability to match against.

        Returns:
            ``(score, matched_capabilities_list)``
        """
        if not hint_caps or not cap.capabilities:
            return 0.0, []
        declared = {c.lower() for c in cap.capabilities}
        hints_lower = [h.lower() for h in hint_caps]
        matched = sorted(set(hints_lower) & declared)
        score = len(matched) / max(len(set(hints_lower)), 1)
        return min(score, 1.0), matched

    @staticmethod
    def _priority_score(cap: ToolCapability) -> float:
        """Normalise priority to [0, 1].

        Args:
            cap: Tool capability.

        Returns:
            Float in [0, 1] where 10 → 1.0 and 1 → ~0.0.
        """
        clamped = max(_PRIORITY_MIN, min(_PRIORITY_MAX, cap.priority))
        return (clamped - _PRIORITY_MIN) / (_PRIORITY_MAX - _PRIORITY_MIN)

    def _score(
        self,
        task_terms: list[str],
        cap: ToolCapability,
        hint_caps: list[str],
    ) -> RankedCandidate:
        """Compute the full composite score for one capability.

        Args:
            task_terms: Tokenised task terms.
            cap:        Capability to score.
            hint_caps:  Extra capability hint tags.

        Returns:
            A populated :class:`RankedCandidate`.
        """
        kw_score, matched_kw = self._keyword_score(task_terms, cap)
        cap_score, matched_caps = self._capability_score(hint_caps, cap)
        pri_score = self._priority_score(cap)
        sp_score = speed_score(cap.estimated_speed)
        co_score = cost_score(cap.estimated_cost)

        raw = (
            kw_score * _W_KEYWORD
            + cap_score * _W_CAPABILITY
            + pri_score * _W_PRIORITY
            + sp_score * _W_SPEED
            + co_score * _W_COST
        )
        final = raw * cap.confidence_weight

        # Confidence: normalise final score against theoretical maximum
        max_possible = cap.confidence_weight  # raw max is 1.0
        confidence = min(final / max_possible, 1.0) if max_possible > 0 else 0.0

        reason = self._build_reason(cap, matched_kw, matched_caps, kw_score, cap_score)

        return RankedCandidate(
            tool_name=cap.name,
            capability=cap,
            score=final,
            confidence=confidence,
            matched_keywords=matched_kw,
            matched_capabilities=matched_caps,
            reason=reason,
            score_breakdown={
                "keyword": kw_score,
                "capability": cap_score,
                "priority": pri_score,
                "speed": sp_score,
                "cost": co_score,
                "raw": raw,
                "confidence_weight": cap.confidence_weight,
            },
        )

    @staticmethod
    def _build_reason(
        cap: ToolCapability,
        matched_kw: list[str],
        matched_caps: list[str],
        kw_score: float,
        cap_score: float,
    ) -> str:
        """Produce a concise human-readable selection reason.

        Args:
            cap:         The capability being explained.
            matched_kw:  Keywords that matched.
            matched_caps: Capability tags that matched.
            kw_score:    Keyword component score.
            cap_score:   Capability component score.

        Returns:
            A one-to-two-sentence explanation string.
        """
        parts: list[str] = []
        if matched_kw:
            parts.append(f"Matched keywords: {', '.join(matched_kw)}.")
        if matched_caps:
            parts.append(f"Matched capabilities: {', '.join(matched_caps)}.")
        if not matched_kw and not matched_caps:
            parts.append(
                f"Selected based on tool priority ({cap.priority}/10) "
                f"and speed/cost profile."
            )
        return " ".join(parts)
