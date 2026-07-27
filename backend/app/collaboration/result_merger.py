"""ResultMerger — merges multiple CollaborationTask outputs into a unified result.

The ResultMerger sits at the end of the collaboration pipeline, after the
TaskCoordinator has executed all tasks.  Its job is to:

- Combine all employee outputs into a single structured narrative.
- Deduplicate overlapping content (same sentence / paragraph appearing
  in multiple outputs).
- Preserve full provenance (which employee produced which section).
- Maintain execution order (wave order → task order within each wave).
- Surface errors and skipped tasks clearly.

Design
------
- Stateless per call.
- Deduplication uses normalised sentence-level hashing.
- ``merge()`` is the single public entry point.
- ``MergedResult`` is the output dataclass.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Sequence

from app.collaboration.task_coordinator import CollaborationTask, CollaborationTaskStatus


# ── Value objects ─────────────────────────────────────────────────────────────


@dataclass
class ContributionSection:
    """One employee's attributed contribution in the merged result.

    Attributes:
        task_id:       Task that produced this section.
        task_title:    Short title for display.
        employee_type: Who produced this.
        content:       Deduplicated content (may differ from raw output).
        raw_content:   The original unmodified output.
        status:        SUCCESS | FAILED | SKIPPED.
        duration_ms:   Execution time for this task.
    """

    task_id: str
    task_title: str
    employee_type: str
    content: str
    raw_content: str
    status: str
    duration_ms: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "task_title": self.task_title,
            "employee_type": self.employee_type,
            "content": self.content,
            "raw_content": self.raw_content,
            "status": self.status,
            "duration_ms": self.duration_ms,
        }


@dataclass
class MergedResult:
    """The final unified output of a multi-agent collaboration session.

    Attributes:
        collaboration_id:  Session ID.
        goal:              The original user goal.
        narrative:         Combined narrative with all employee contributions.
        sections:          Per-employee attributed sections in execution order.
        is_successful:     True when all tasks succeeded.
        total_tasks:       Total tasks executed.
        successful_count:  Tasks that completed with SUCCESS.
        failed_count:      Tasks that ended with FAILED.
        skipped_count:     Tasks that were SKIPPED.
        duplicates_removed: Number of duplicate sentences removed.
        total_duration_ms: Sum of individual task durations.
        wall_duration_ms:  Real wall-clock (parallel savings visible here).
        error_summary:     Human-readable failure summary, or None.
        merged_at:         UTC timestamp of merge.
        metadata:          Arbitrary extra metadata.
    """

    collaboration_id: str
    goal: str
    narrative: str
    sections: list[ContributionSection]
    is_successful: bool
    total_tasks: int
    successful_count: int
    failed_count: int
    skipped_count: int
    duplicates_removed: int
    total_duration_ms: float
    wall_duration_ms: float
    error_summary: str | None
    merged_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "collaboration_id": self.collaboration_id,
            "goal": self.goal,
            "narrative": self.narrative,
            "sections": [s.to_dict() for s in self.sections],
            "is_successful": self.is_successful,
            "total_tasks": self.total_tasks,
            "successful_count": self.successful_count,
            "failed_count": self.failed_count,
            "skipped_count": self.skipped_count,
            "duplicates_removed": self.duplicates_removed,
            "total_duration_ms": self.total_duration_ms,
            "wall_duration_ms": self.wall_duration_ms,
            "error_summary": self.error_summary,
            "merged_at": self.merged_at.isoformat(),
            "metadata": self.metadata,
        }

    def __repr__(self) -> str:
        return (
            f"<MergedResult goal={self.goal[:40]!r} "
            f"tasks={self.total_tasks} "
            f"success={self.successful_count} "
            f"failed={self.failed_count} "
            f"dupes_removed={self.duplicates_removed}>"
        )


# ── ResultMerger ──────────────────────────────────────────────────────────────


class ResultMerger:
    """Merges CollaborationTask outputs into a unified, deduplicated narrative.

    Usage::

        merger = ResultMerger()
        merged = merger.merge(
            collaboration_id="collab-123",
            goal="Analyse repository and generate documentation.",
            tasks=completed_tasks,
            wall_duration_ms=3500.0,
        )
        print(merged.narrative)
    """

    def merge(
        self,
        collaboration_id: str,
        goal: str,
        tasks: Sequence[CollaborationTask],
        wall_duration_ms: float = 0.0,
        metadata: dict[str, Any] | None = None,
    ) -> MergedResult:
        """Merge all task outputs into a unified result.

        Args:
            collaboration_id:  Session ID.
            goal:              The original user goal.
            tasks:             All CollaborationTask objects (any status).
            wall_duration_ms:  Real wall-clock time for the full session.
            metadata:          Optional extra metadata to embed.

        Returns:
            A :class:`MergedResult` with the combined narrative.
        """
        successful = [t for t in tasks if t.status == CollaborationTaskStatus.SUCCESS]
        failed = [t for t in tasks if t.status == CollaborationTaskStatus.FAILED]
        skipped = [t for t in tasks if t.status == CollaborationTaskStatus.SKIPPED]

        # Build contribution sections with deduplication
        seen_hashes: set[str] = set()
        duplicates_removed = 0
        sections: list[ContributionSection] = []

        for task in tasks:
            raw_content = task.output or ""
            if task.status == CollaborationTaskStatus.SUCCESS:
                deduped_content, removed = self._deduplicate(raw_content, seen_hashes)
                duplicates_removed += removed
            else:
                deduped_content = raw_content

            sections.append(
                ContributionSection(
                    task_id=task.id,
                    task_title=task.title,
                    employee_type=task.employee_type,
                    content=deduped_content,
                    raw_content=raw_content,
                    status=task.status.name,
                    duration_ms=task.duration_ms,
                )
            )

        narrative = self._build_narrative(goal, sections, successful, failed, skipped)
        error_summary = self._build_error_summary(failed)
        total_duration_ms = sum(t.duration_ms for t in tasks)

        return MergedResult(
            collaboration_id=collaboration_id,
            goal=goal,
            narrative=narrative,
            sections=sections,
            is_successful=len(failed) == 0 and len(skipped) == 0 and len(successful) > 0,
            total_tasks=len(tasks),
            successful_count=len(successful),
            failed_count=len(failed),
            skipped_count=len(skipped),
            duplicates_removed=duplicates_removed,
            total_duration_ms=total_duration_ms,
            wall_duration_ms=wall_duration_ms,
            error_summary=error_summary,
            metadata=metadata or {},
        )

    # ── Private helpers ───────────────────────────────────────────────────────

    @staticmethod
    def _split_sentences(text: str) -> list[str]:
        """Split text into sentences for deduplication."""
        sentences = re.split(r'(?<=[.!?])\s+', text.strip())
        return [s.strip() for s in sentences if s.strip()]

    @staticmethod
    def _sentence_hash(sentence: str) -> str:
        """Produce a normalised hash for a sentence."""
        normalised = re.sub(r'\s+', ' ', sentence.lower().strip())
        return hashlib.md5(normalised.encode()).hexdigest()

    def _deduplicate(
        self, text: str, seen_hashes: set[str]
    ) -> tuple[str, int]:
        """Remove sentences already seen in prior sections.

        Args:
            text:         The raw text from one task's output.
            seen_hashes:  Running set of sentence hashes (mutated in place).

        Returns:
            (deduped_text, count_removed) tuple.
        """
        sentences = self._split_sentences(text)
        kept: list[str] = []
        removed = 0
        for sentence in sentences:
            h = self._sentence_hash(sentence)
            if h in seen_hashes:
                removed += 1
            else:
                seen_hashes.add(h)
                kept.append(sentence)

        deduped = " ".join(kept) if kept else ""
        return deduped, removed

    @staticmethod
    def _build_narrative(
        goal: str,
        sections: list[ContributionSection],
        successful: list[CollaborationTask],
        failed: list[CollaborationTask],
        skipped: list[CollaborationTask],
    ) -> str:
        """Build the combined human-readable narrative."""
        parts: list[str] = []

        if goal:
            parts.append(f"# {goal}")

        # Successful contributions in task order
        success_sections = [
            s for s in sections
            if s.status == "SUCCESS" and s.content.strip()
        ]
        for section in success_sections:
            header = f"## {section.task_title} · {section.employee_type.capitalize()}"
            parts.append(f"{header}\n{section.content.strip()}")

        # Failed task notices
        if failed:
            failure_lines = ["\n## Failures"]
            for task in failed:
                msg = task.error or "Unknown error."
                failure_lines.append(
                    f"- **{task.title}** ({task.employee_type}): {msg}"
                )
            parts.append("\n".join(failure_lines))

        # Skipped task notice
        if skipped and not successful:
            parts.append(
                "No tasks were executed. "
                "All tasks were skipped due to unmet dependencies or dispatch failures."
            )

        if not parts or (len(parts) == 1 and goal):
            parts.append(
                "No output was produced. "
                "All tasks were either skipped or produced no content."
            )

        return "\n\n".join(parts)

    @staticmethod
    def _build_error_summary(failed: list[CollaborationTask]) -> str | None:
        """Build a concise error summary, or None if no failures."""
        if not failed:
            return None
        parts = [
            f"[{t.title}] {t.error or 'Unknown error.'}"
            for t in failed
        ]
        return "; ".join(parts)
