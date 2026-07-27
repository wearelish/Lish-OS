"""ToolSelector — decides which tools should be used for a given task.

The ToolSelector is the intelligence layer that sits between the task
description and tool execution.  It DOES NOT execute tools — it only
recommends which tools are appropriate and ranks them by suitability.

Pipeline:

    task description + available capabilities + permissions
        ↓
    ToolSelector.select()
        ↓  1. Permission filter — remove denied tools
        ↓  2. ToolRanking — score remaining candidates
        ↓  3. Optional minimum-score threshold
        ↓  4. Optional top-k limit
        ↓
    list[RankedCandidate]   (highest score first)

The :class:`ToolSelector` is stateless per call.  All state lives in the
:class:`ToolRegistry` and the injected :class:`ToolPermission` map.

Usage::

    selector = ToolSelector()

    candidates = selector.select(
        task="run a shell command to list directory contents",
        capabilities=[shell_cap, python_cap, file_cap],
        permissions={"shell": perm_shell},
        employee_type="developer",
    )
    for c in candidates:
        print(c.tool_name, c.score, c.reason)
"""

from __future__ import annotations

import time
from typing import Any

from app.core.logging import get_logger
from app.tools.tool_capability import ToolCapability
from app.tools.tool_ranking import RankedCandidate, ToolRanking

logger = get_logger(__name__)


class ToolSelector:
    """Selects and ranks tools for a given task description.

    Delegates scoring to :class:`ToolRanking`.  Applies permission filtering
    before scoring so denied tools never appear in the output.

    Args:
        ranking:   A :class:`ToolRanking` instance.  Defaults to a fresh
                   instance when not provided.
        min_score: Global minimum score threshold.  Candidates below this
                   value are excluded regardless of ``top_k``.
    """

    def __init__(
        self,
        ranking: ToolRanking | None = None,
        min_score: float = 0.0,
    ) -> None:
        self._ranking = ranking or ToolRanking()
        self._min_score = min_score

    # ── Public API ────────────────────────────────────────────────────────────

    def select(
        self,
        task: str,
        capabilities: list[ToolCapability],
        *,
        permissions: dict[str, Any] | None = None,
        employee_type: str | None = None,
        hint_capabilities: list[str] | None = None,
        top_k: int | None = None,
        min_score: float | None = None,
    ) -> list[RankedCandidate]:
        """Select and rank tools for *task*.

        Steps:
        1. Filter out tools denied for ``employee_type``.
        2. Score remaining tools with :class:`ToolRanking`.
        3. Apply ``min_score`` threshold.
        4. Apply ``top_k`` limit.
        5. Log and return results.

        Args:
            task:              Natural-language task description.
            capabilities:      All available :class:`ToolCapability` objects.
            permissions:       Mapping of ``tool_name → ToolPermission``.
                               Tools absent from this dict are unrestricted.
            employee_type:     Employee type requesting tools.  When supplied,
                               permission rules are enforced.
            hint_capabilities: Extra capability tags injected by the caller
                               (e.g. derived from task category).
            top_k:             Maximum number of results to return.
            min_score:         Per-call override for the minimum score.

        Returns:
            Sorted list of :class:`RankedCandidate` (best first).
        """
        effective_min = min_score if min_score is not None else self._min_score
        t0 = time.monotonic()

        logger.debug(
            "tool_selector: selection started",
            task=task[:80],
            candidate_count=len(capabilities),
            employee_type=employee_type,
        )

        # ── Step 1: Permission filter ─────────────────────────────────────────
        permitted = self._filter_by_permission(
            capabilities, permissions or {}, employee_type
        )

        if not permitted:
            logger.info(
                "tool_selector: no permitted tools",
                task=task[:80],
                employee_type=employee_type,
                filtered_out=len(capabilities) - len(permitted),
            )
            return []

        # ── Step 2: Score and rank ────────────────────────────────────────────
        ranked = self._ranking.rank(
            task,
            permitted,
            hint_capabilities=hint_capabilities,
            top_k=top_k,
            min_score=effective_min,
        )

        elapsed_ms = (time.monotonic() - t0) * 1000
        logger.info(
            "tool_selector: selection complete",
            task=task[:80],
            employee_type=employee_type,
            candidates_before_filter=len(capabilities),
            candidates_after_filter=len(permitted),
            selected=len(ranked),
            top_tool=ranked[0].tool_name if ranked else None,
            top_score=round(ranked[0].score, 3) if ranked else None,
            duration_ms=round(elapsed_ms, 1),
        )
        return ranked

    def select_best(
        self,
        task: str,
        capabilities: list[ToolCapability],
        *,
        permissions: dict[str, Any] | None = None,
        employee_type: str | None = None,
        hint_capabilities: list[str] | None = None,
        min_score: float | None = None,
    ) -> RankedCandidate | None:
        """Return the single best tool candidate, or ``None``.

        Convenience wrapper around :meth:`select` with ``top_k=1``.

        Args:
            task:              Task description.
            capabilities:      Available capabilities.
            permissions:       Permission map.
            employee_type:     Requesting employee type.
            hint_capabilities: Extra capability hints.
            min_score:         Minimum score threshold.

        Returns:
            The top :class:`RankedCandidate`, or ``None`` if no tool qualifies.
        """
        results = self.select(
            task,
            capabilities,
            permissions=permissions,
            employee_type=employee_type,
            hint_capabilities=hint_capabilities,
            top_k=1,
            min_score=min_score,
        )
        return results[0] if results else None

    # ── Private helpers ───────────────────────────────────────────────────────

    @staticmethod
    def _filter_by_permission(
        capabilities: list[ToolCapability],
        permissions: dict[str, Any],
        employee_type: str | None,
    ) -> list[ToolCapability]:
        """Remove capabilities whose tool is denied for ``employee_type``.

        If ``employee_type`` is ``None`` or a tool has no permission rule,
        the tool is included.

        Args:
            capabilities:  All candidate capabilities.
            permissions:   ``{tool_name: ToolPermission}`` mapping.
            employee_type: The requesting employee type.

        Returns:
            Filtered list of capabilities.
        """
        if employee_type is None:
            return list(capabilities)

        permitted: list[ToolCapability] = []
        for cap in capabilities:
            perm = permissions.get(cap.name)
            if perm is None:
                # No rule = unrestricted
                permitted.append(cap)
            elif perm.is_allowed(employee_type):
                permitted.append(cap)
            else:
                logger.debug(
                    "tool_selector: tool filtered by permission",
                    tool=cap.name,
                    employee_type=employee_type,
                )
        return permitted

    def __repr__(self) -> str:
        return (
            f"<ToolSelector min_score={self._min_score} "
            f"ranking={self._ranking!r}>"
        )
