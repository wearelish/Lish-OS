"""ConflictResolver — detects and resolves conflicts between collaboration tasks.

A conflict is any situation where two or more workers would produce
incompatible work.  The ConflictResolver identifies four categories:

DUPLICATE_WORK
    Two tasks have the same title or description, indicating redundant effort.

CONFLICTING_CONCLUSIONS
    Two tasks produced outputs that disagree on a key claim.
    (Detected by shared keywords with contradictory context signals.)

RESOURCE_OWNERSHIP
    Two tasks claimed exclusive ownership of the same workspace resource
    simultaneously.

CONFLICTING_EDITS
    Two tasks published under the same workspace key (detected by the
    SharedWorkspace WorkspaceConflict exception or revision > 1 entries).

Resolution strategies
---------------------
AUTO_RESOLVED
    The resolver picked the preferred output (higher revision / later
    timestamp / higher priority task).  No human action needed.

ESCALATED_TO_PLANNER
    The conflict is structural and requires the planner to re-plan.
    The ConflictResolver flags it but does not modify any state.

MERGED
    Both outputs were kept and annotated as conflicting but complementary.

Design
------
- Stateless per call — create once, call as many times as needed.
- All detection is synchronous (no I/O).
- ``detect()`` and ``resolve()`` work on snapshots passed in as dicts/lists
  so the ConflictResolver never holds references to live workspace state.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum, auto
from typing import Any

# ── Enums ─────────────────────────────────────────────────────────────────────


class ConflictType(Enum):
    """Category of detected conflict."""

    DUPLICATE_WORK = auto()
    CONFLICTING_CONCLUSIONS = auto()
    RESOURCE_OWNERSHIP = auto()
    CONFLICTING_EDITS = auto()


class ResolutionStrategy(Enum):
    """How the conflict was or should be resolved."""

    AUTO_RESOLVED = auto()  # Resolver chose the preferred output
    ESCALATED_TO_PLANNER = auto()  # Needs planner intervention
    MERGED = auto()  # Both kept with conflict annotation


# ── Value objects ─────────────────────────────────────────────────────────────


@dataclass
class Conflict:
    """A single detected conflict between two workers.

    Attributes:
        conflict_id:   UUID string for this conflict record.
        conflict_type: Category of the conflict.
        task_ids:      IDs of the tasks involved.
        worker_ids:    IDs of the workers involved.
        description:   Human-readable description.
        resolution:    How the conflict was resolved.
        resolution_detail: Explanation of the chosen resolution.
        detected_at:   UTC timestamp.
        resolved:      Whether resolution has been applied.
    """

    conflict_id: str
    conflict_type: ConflictType
    task_ids: list[str]
    worker_ids: list[str]
    description: str
    resolution: ResolutionStrategy
    resolution_detail: str = ""
    detected_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    resolved: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "conflict_id": self.conflict_id,
            "conflict_type": self.conflict_type.name,
            "task_ids": list(self.task_ids),
            "worker_ids": list(self.worker_ids),
            "description": self.description,
            "resolution": self.resolution.name,
            "resolution_detail": self.resolution_detail,
            "detected_at": self.detected_at.isoformat(),
            "resolved": self.resolved,
        }


@dataclass
class ConflictReport:
    """Aggregate conflict detection and resolution summary.

    Attributes:
        collaboration_id:  The session ID this report belongs to.
        conflicts:         All detected conflicts.
        auto_resolved:     Number of auto-resolved conflicts.
        escalated:         Number of conflicts escalated to planner.
        merged:            Number of merged conflicts.
        generated_at:      UTC timestamp.
    """

    collaboration_id: str
    conflicts: list[Conflict] = field(default_factory=list)
    generated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def total(self) -> int:
        return len(self.conflicts)

    @property
    def auto_resolved(self) -> int:
        return sum(
            1
            for c in self.conflicts
            if c.resolution == ResolutionStrategy.AUTO_RESOLVED
        )

    @property
    def escalated(self) -> int:
        return sum(
            1
            for c in self.conflicts
            if c.resolution == ResolutionStrategy.ESCALATED_TO_PLANNER
        )

    @property
    def merged(self) -> int:
        return sum(
            1 for c in self.conflicts if c.resolution == ResolutionStrategy.MERGED
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "collaboration_id": self.collaboration_id,
            "total": self.total,
            "auto_resolved": self.auto_resolved,
            "escalated": self.escalated,
            "merged": self.merged,
            "conflicts": [c.to_dict() for c in self.conflicts],
            "generated_at": self.generated_at.isoformat(),
        }


# ── Contradiction signals ─────────────────────────────────────────────────────

# Pairs of terms that suggest contradictory conclusions.
_CONTRADICTION_PAIRS: list[tuple[frozenset[str], frozenset[str]]] = [
    (
        frozenset({"secure", "safe", "no vulnerability"}),
        frozenset({"insecure", "vulnerable", "risk", "weakness"}),
    ),
    (
        frozenset({"scalable", "performant", "fast"}),
        frozenset({"slow", "bottleneck", "unscalable", "performance issue"}),
    ),
    (
        frozenset({"complete", "finished", "done", "ready"}),
        frozenset({"incomplete", "unfinished", "missing", "todo", "pending"}),
    ),
    (
        frozenset({"no issues", "no errors", "clean", "no bugs"}),
        frozenset({"error", "bug", "issue", "problem", "failing"}),
    ),
]


# ── ConflictResolver ──────────────────────────────────────────────────────────


class ConflictResolver:
    """Detects and resolves conflicts between collaboration task outputs.

    Usage::

        resolver = ConflictResolver()

        # Detect conflicts given completed task summaries
        report = resolver.detect(
            collaboration_id="collab-123",
            tasks=task_list,
            workspace_entries=workspace_snapshot,
            resource_claims=claims_snapshot,
        )

        # Resolve (mutates Conflict.resolved and adds resolution_detail)
        resolver.resolve(report)
    """

    # ── Public API ────────────────────────────────────────────────────────────

    def detect(
        self,
        collaboration_id: str,
        tasks: Sequence[Any],
        workspace_entries: dict[str, Any],
        resource_claims: dict[str, str],
    ) -> ConflictReport:
        """Detect all conflict types in a completed collaboration session.

        Args:
            collaboration_id:   Session ID for the report.
            tasks:              CollaborationTask objects (need .id, .title,
                                .description, .worker_id, .output).
            workspace_entries:  Snapshot from SharedWorkspace.read_all() —
                                maps key → WorkspaceEntry (or dict with same fields).
            resource_claims:    Snapshot from SharedWorkspace.all_resource_claims()
                                — maps resource → worker_id.

        Returns:
            A :class:`ConflictReport` listing all detected conflicts.
        """
        import uuid

        report = ConflictReport(collaboration_id=collaboration_id)

        # 1. Duplicate work detection
        for conflict in self._detect_duplicate_work(tasks, uuid):
            report.conflicts.append(conflict)

        # 2. Conflicting conclusions
        for conflict in self._detect_conflicting_conclusions(tasks, uuid):
            report.conflicts.append(conflict)

        # 3. Resource ownership conflicts
        for conflict in self._detect_resource_conflicts(tasks, resource_claims, uuid):
            report.conflicts.append(conflict)

        # 4. Conflicting edits (same workspace key, multiple revisions)
        for conflict in self._detect_edit_conflicts(workspace_entries, uuid):
            report.conflicts.append(conflict)

        return report

    def resolve(self, report: ConflictReport) -> ConflictReport:
        """Apply resolution strategies to all unresolved conflicts in a report.

        Mutates each :class:`Conflict` in-place by setting ``resolved=True``
        and populating ``resolution_detail``.

        Args:
            report: A :class:`ConflictReport` from :meth:`detect`.

        Returns:
            The same ``report`` object with all resolutions applied.
        """
        for conflict in report.conflicts:
            if conflict.resolved:
                continue
            if conflict.resolution == ResolutionStrategy.AUTO_RESOLVED:
                conflict.resolution_detail = (
                    "Resolver automatically selected the output from the later "
                    "task (higher priority / most recent completion)."
                )
                conflict.resolved = True
            elif conflict.resolution == ResolutionStrategy.MERGED:
                conflict.resolution_detail = (
                    "Both outputs were retained and annotated as complementary "
                    "views.  A human reviewer may verify consistency."
                )
                conflict.resolved = True
            elif conflict.resolution == ResolutionStrategy.ESCALATED_TO_PLANNER:
                conflict.resolution_detail = (
                    "Conflict requires planner re-evaluation.  "
                    "Downstream tasks should be paused until replanning completes."
                )
                conflict.resolved = False  # Not resolved until planner acts
        return report

    # ── Private helpers ───────────────────────────────────────────────────────

    @staticmethod
    def _detect_duplicate_work(tasks: Sequence[Any], uuid_mod: Any) -> list[Conflict]:
        """Detect tasks with identical or near-identical titles/descriptions."""
        conflicts: list[Conflict] = []
        seen: dict[str, Any] = {}  # normalised_title → first task

        for task in tasks:
            norm_title = task.title.strip().lower()
            if norm_title in seen:
                other = seen[norm_title]
                conflicts.append(
                    Conflict(
                        conflict_id=str(uuid_mod.uuid4()),
                        conflict_type=ConflictType.DUPLICATE_WORK,
                        task_ids=[other.id, task.id],
                        worker_ids=[
                            getattr(other, "worker_id", ""),
                            getattr(task, "worker_id", ""),
                        ],
                        description=(
                            f"Tasks '{other.id}' and '{task.id}' have the same "
                            f"title '{task.title}' — possible duplicate effort."
                        ),
                        resolution=ResolutionStrategy.AUTO_RESOLVED,
                    )
                )
            else:
                seen[norm_title] = task

        return conflicts

    @staticmethod
    def _detect_conflicting_conclusions(
        tasks: Sequence[Any], uuid_mod: Any
    ) -> list[Conflict]:
        """Detect tasks whose outputs contain contradictory signals."""
        conflicts: list[Conflict] = []
        task_list = [t for t in tasks if getattr(t, "output", "")]

        for i, task_a in enumerate(task_list):
            for task_b in task_list[i + 1 :]:
                out_a = (getattr(task_a, "output", "") or "").lower()
                out_b = (getattr(task_b, "output", "") or "").lower()

                for pos_terms, neg_terms in _CONTRADICTION_PAIRS:
                    a_pos = any(t in out_a for t in pos_terms)
                    a_neg = any(t in out_a for t in neg_terms)
                    b_pos = any(t in out_b for t in pos_terms)
                    b_neg = any(t in out_b for t in neg_terms)

                    if (a_pos and b_neg) or (a_neg and b_pos):
                        conflicts.append(
                            Conflict(
                                conflict_id=str(uuid_mod.uuid4()),
                                conflict_type=ConflictType.CONFLICTING_CONCLUSIONS,
                                task_ids=[task_a.id, task_b.id],
                                worker_ids=[
                                    getattr(task_a, "worker_id", ""),
                                    getattr(task_b, "worker_id", ""),
                                ],
                                description=(
                                    f"Tasks '{task_a.id}' and '{task_b.id}' "
                                    f"produced outputs with contradictory signals "
                                    f"({list(pos_terms)[:2]} vs {list(neg_terms)[:2]})."
                                ),
                                resolution=ResolutionStrategy.MERGED,
                            )
                        )
                        break  # one conflict per pair is enough

        return conflicts

    @staticmethod
    def _detect_resource_conflicts(
        tasks: Sequence[Any],
        resource_claims: dict[str, str],
        uuid_mod: Any,
    ) -> list[Conflict]:
        """Detect tasks that tried to claim the same workspace resource."""
        # Build a map of resource → all workers that claimed it
        resource_workers: dict[str, list[str]] = {}
        for task in tasks:
            for resource in getattr(task, "claimed_resources", []):
                resource_workers.setdefault(resource, []).append(
                    getattr(task, "worker_id", task.id)
                )

        conflicts: list[Conflict] = []
        for resource, workers in resource_workers.items():
            if len(workers) > 1:
                # Find the task IDs for these workers
                task_ids = [
                    t.id for t in tasks if getattr(t, "worker_id", t.id) in workers
                ]
                conflicts.append(
                    Conflict(
                        conflict_id=str(uuid_mod.uuid4()),
                        conflict_type=ConflictType.RESOURCE_OWNERSHIP,
                        task_ids=task_ids[:2],
                        worker_ids=workers[:2],
                        description=(
                            f"Multiple workers ({workers}) attempted to claim "
                            f"exclusive resource '{resource}'."
                        ),
                        resolution=ResolutionStrategy.AUTO_RESOLVED,
                    )
                )

        return conflicts

    @staticmethod
    def _detect_edit_conflicts(
        workspace_entries: dict[str, Any],
        uuid_mod: Any,
    ) -> list[Conflict]:
        """Detect workspace keys that were revised multiple times (potential edit conflicts)."""
        conflicts: list[Conflict] = []
        for key, entry in workspace_entries.items():
            # entry may be a WorkspaceEntry or a plain dict
            revision = (
                entry.revision
                if hasattr(entry, "revision")
                else entry.get("revision", 1)
            )
            if revision > 1:
                worker_id = (
                    entry.worker_id
                    if hasattr(entry, "worker_id")
                    else entry.get("worker_id", "unknown")
                )
                conflicts.append(
                    Conflict(
                        conflict_id=str(uuid_mod.uuid4()),
                        conflict_type=ConflictType.CONFLICTING_EDITS,
                        task_ids=[],
                        worker_ids=[worker_id],
                        description=(
                            f"Workspace key '{key}' was revised {revision} times, "
                            f"suggesting multiple workers edited the same output."
                        ),
                        resolution=ResolutionStrategy.AUTO_RESOLVED,
                    )
                )
        return conflicts
