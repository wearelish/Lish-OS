"""CollaborationManager — session lifecycle orchestrator for multi-agent collaboration.

The CollaborationManager is the top-level entry point for the Collaboration
Engine.  It owns the full lifecycle of a collaboration session:

1. Receive a goal + optional task overrides.
2. Use the existing TaskPlanner to produce an ExecutionPlan.
3. Translate the ExecutionPlan into CollaborationTask objects, adding
   workspace keys, dependency annotations, and parallel groupings.
4. Create a SharedWorkspace for the session.
5. Drive execution via TaskCoordinator (parallel + dependency-aware).
6. Run ConflictResolver over the completed results.
7. Run ResultMerger to produce a unified output.
8. Optionally store collaboration history via the MemoryManager.
9. Expose the session state via read-only accessors for the API layer.

Design
------
- One CollaborationSession per ``start()`` call (no shared mutable state).
- Sessions are stored in an in-memory dict keyed by collaboration_id.
- Kernel subsystems are injected at construction; the manager is stateless
  across sessions except for the session dict.
- No architecture changes to TaskPlanner, TaskExecutor, or MemoryManager.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum, auto
from typing import TYPE_CHECKING, Any

from app.collaboration.conflict_resolver import ConflictReport, ConflictResolver
from app.collaboration.dependency_resolver import DependencyResolver
from app.collaboration.result_merger import MergedResult, ResultMerger
from app.collaboration.shared_workspace import SharedWorkspace
from app.collaboration.task_coordinator import (
    CollaborationTask,
    CoordinationResult,
    TaskCoordinator,
)
from app.core.logging import get_logger

if TYPE_CHECKING:
    from app.employees.employee_manager import EmployeeManager
    from app.employees.planner import TaskPlanner
    from app.memory.memory_manager import MemoryManager

logger = get_logger(__name__)


# ── Enums ─────────────────────────────────────────────────────────────────────


class CollaborationStatus(Enum):
    """Lifecycle status of a collaboration session."""

    PENDING = auto()
    PLANNING = auto()
    RUNNING = auto()
    RESOLVING_CONFLICTS = auto()
    MERGING = auto()
    COMPLETED = auto()
    FAILED = auto()


# ── Value objects ─────────────────────────────────────────────────────────────


@dataclass
class CollaborationSession:
    """Complete state of a single collaboration session.

    Attributes:
        collaboration_id: Unique session identifier.
        goal:             The original user goal.
        status:           Current lifecycle status.
        tasks:            Collaboration tasks in execution order.
        workspace:        The shared workspace for this session.
        conflict_report:  Conflict detection/resolution report.
        merged_result:    The final unified output.
        coordination_result: Raw coordinator output.
        timeline:         Chronological event log from TaskCoordinator.
        created_at:       Session creation timestamp.
        started_at:       Execution start timestamp.
        completed_at:     Execution completion timestamp.
        wall_duration_ms: Real wall-clock execution time.
        error:            Top-level error if status is FAILED.
        metadata:         Arbitrary extra metadata.
    """

    collaboration_id: str
    goal: str
    status: CollaborationStatus = CollaborationStatus.PENDING
    tasks: list[CollaborationTask] = field(default_factory=list)
    workspace: SharedWorkspace | None = None
    conflict_report: ConflictReport | None = None
    merged_result: MergedResult | None = None
    coordination_result: CoordinationResult | None = None
    timeline: list[dict[str, Any]] = field(default_factory=list)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    started_at: datetime | None = None
    completed_at: datetime | None = None
    wall_duration_ms: float = 0.0
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def is_terminal(self) -> bool:
        return self.status in (
            CollaborationStatus.COMPLETED,
            CollaborationStatus.FAILED,
        )

    def to_dict(self, include_workspace_snapshot: bool = False) -> dict[str, Any]:
        result: dict[str, Any] = {
            "collaboration_id": self.collaboration_id,
            "goal": self.goal,
            "status": self.status.name,
            "total_tasks": len(self.tasks),
            "tasks": [t.to_dict() for t in self.tasks],
            "created_at": self.created_at.isoformat(),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "wall_duration_ms": round(self.wall_duration_ms, 1),
            "error": self.error,
            "metadata": self.metadata,
        }
        if self.conflict_report is not None:
            result["conflict_report"] = self.conflict_report.to_dict()
        if self.merged_result is not None:
            result["merged_result"] = self.merged_result.to_dict()
        return result


# ── CollaborationManager ───────────────────────────────────────────────────────


class CollaborationManager:
    """Top-level orchestrator for multi-agent collaboration sessions.

    Args:
        employee_manager: Live EmployeeManager from the Kernel.
        task_planner:     Live TaskPlanner from the Kernel.
        memory_manager:   Optional MemoryManager for history persistence.
    """

    def __init__(
        self,
        employee_manager: "EmployeeManager",
        task_planner: "TaskPlanner",
        memory_manager: "MemoryManager | None" = None,
    ) -> None:
        self._employee_manager = employee_manager
        self._task_planner = task_planner
        self._memory_manager = memory_manager
        self._sessions: dict[str, CollaborationSession] = {}
        self._dependency_resolver = DependencyResolver()
        self._conflict_resolver = ConflictResolver()
        self._result_merger = ResultMerger()
        self._total_sessions: int = 0
        self._successful_sessions: int = 0
        self._failed_sessions: int = 0

    # ── Public API ────────────────────────────────────────────────────────────

    async def start(
        self,
        goal: str,
        *,
        session_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> CollaborationSession:
        """Start a new multi-agent collaboration session for ``goal``.

        Steps
        -----
        1. Create a CollaborationSession.
        2. Call TaskPlanner to get an ExecutionPlan.
        3. Translate the plan to CollaborationTask objects.
        4. Execute with TaskCoordinator (parallel + dependencies).
        5. Run ConflictResolver.
        6. Run ResultMerger.
        7. Store to memory if MemoryManager is available.

        Args:
            goal:       Natural language objective.
            session_id: Optional session ID for memory continuity.
            metadata:   Arbitrary caller metadata.

        Returns:
            The fully populated :class:`CollaborationSession`.
        """
        collaboration_id = str(uuid.uuid4())
        session = CollaborationSession(
            collaboration_id=collaboration_id,
            goal=goal,
            metadata=metadata or {},
        )
        self._sessions[collaboration_id] = session
        self._total_sessions += 1

        logger.info(
            "collaboration session created",
            collaboration_id=collaboration_id,
            goal=goal[:80],
        )

        try:
            await self._run_session(session, session_id=session_id)
        except Exception as exc:
            session.status = CollaborationStatus.FAILED
            session.error = str(exc)
            session.completed_at = datetime.now(timezone.utc)
            self._failed_sessions += 1
            logger.error(
                "collaboration session failed",
                collaboration_id=collaboration_id,
                error=str(exc),
                exc_info=True,
            )

        return session

    def get_session(self, collaboration_id: str) -> CollaborationSession | None:
        """Return the session for ``collaboration_id``, or None."""
        return self._sessions.get(collaboration_id)

    def list_sessions(self) -> list[CollaborationSession]:
        """Return all sessions in creation order."""
        return list(self._sessions.values())

    async def health(self) -> dict[str, Any]:
        """Return a health summary for the collaboration manager."""
        return {
            "status": "healthy",
            "total_sessions": self._total_sessions,
            "successful_sessions": self._successful_sessions,
            "failed_sessions": self._failed_sessions,
            "active_sessions": sum(
                1 for s in self._sessions.values()
                if not s.is_terminal
            ),
        }

    # ── Session execution ─────────────────────────────────────────────────────

    async def _run_session(
        self,
        session: CollaborationSession,
        session_id: str | None = None,
    ) -> None:
        """Internal: run a collaboration session end-to-end."""
        import time
        wall_start = time.monotonic()

        # ── Phase 1: Planning ─────────────────────────────────────────────────
        session.status = CollaborationStatus.PLANNING
        session.started_at = datetime.now(timezone.utc)

        logger.info(
            "collaboration: planning",
            collaboration_id=session.collaboration_id,
            goal=session.goal[:80],
        )

        try:
            if hasattr(self._task_planner, "async_plan"):
                execution_plan = await self._task_planner.async_plan(session.goal)
            else:
                execution_plan = self._task_planner.plan(session.goal)
        except Exception as exc:
            raise RuntimeError(f"Planning failed: {exc}") from exc

        # ── Phase 2: Build CollaborationTask list ─────────────────────────────
        collab_tasks = self._plan_to_collab_tasks(
            execution_plan, session.collaboration_id
        )
        session.tasks = collab_tasks

        logger.info(
            "collaboration: plan built",
            collaboration_id=session.collaboration_id,
            tasks=len(collab_tasks),
            category=getattr(execution_plan, "category", "unknown"),
        )

        # ── Phase 3: Create SharedWorkspace ───────────────────────────────────
        workspace = SharedWorkspace(session.collaboration_id)
        session.workspace = workspace

        # ── Phase 4: Execute via TaskCoordinator ──────────────────────────────
        session.status = CollaborationStatus.RUNNING

        coordinator = TaskCoordinator(
            collaboration_id=session.collaboration_id,
            employee_manager=self._employee_manager,
            workspace=workspace,
            session_id=session_id,
            max_retries=1,
        )

        try:
            coordination_result = await coordinator.coordinate(collab_tasks)
        except Exception as exc:
            raise RuntimeError(f"Coordination failed: {exc}") from exc

        session.coordination_result = coordination_result
        session.timeline = coordinator.timeline()

        # ── Phase 5: Conflict detection + resolution ──────────────────────────
        session.status = CollaborationStatus.RESOLVING_CONFLICTS

        workspace_snapshot = await workspace.read_all()
        resource_snapshot = await workspace.all_resource_claims()

        conflict_report = self._conflict_resolver.detect(
            collaboration_id=session.collaboration_id,
            tasks=collab_tasks,
            workspace_entries=workspace_snapshot,
            resource_claims=resource_snapshot,
        )
        self._conflict_resolver.resolve(conflict_report)
        session.conflict_report = conflict_report

        logger.info(
            "collaboration: conflict resolution done",
            collaboration_id=session.collaboration_id,
            conflicts=conflict_report.total,
            auto_resolved=conflict_report.auto_resolved,
            escalated=conflict_report.escalated,
        )

        # ── Phase 6: Merge results ────────────────────────────────────────────
        session.status = CollaborationStatus.MERGING

        wall_duration_ms = (time.monotonic() - wall_start) * 1000

        merged_result = self._result_merger.merge(
            collaboration_id=session.collaboration_id,
            goal=session.goal,
            tasks=collab_tasks,
            wall_duration_ms=wall_duration_ms,
            metadata={
                "plan_category": getattr(execution_plan, "category", "unknown"),
                "plan_id": getattr(execution_plan, "id", ""),
                "conflict_count": conflict_report.total,
            },
        )
        session.merged_result = merged_result

        # ── Phase 7: Persist to memory ────────────────────────────────────────
        if self._memory_manager is not None:
            try:
                await self._persist_to_memory(session, merged_result)
            except Exception as exc:
                logger.warning(
                    "collaboration: memory persistence failed (non-fatal)",
                    collaboration_id=session.collaboration_id,
                    error=str(exc),
                )

        session.status = CollaborationStatus.COMPLETED
        session.completed_at = datetime.now(timezone.utc)
        session.wall_duration_ms = (time.monotonic() - wall_start) * 1000
        self._successful_sessions += 1

        logger.info(
            "collaboration session completed",
            collaboration_id=session.collaboration_id,
            successful=coordination_result.successful,
            failed=coordination_result.failed,
            wall_ms=round(session.wall_duration_ms, 1),
        )

    # ── Plan translation ──────────────────────────────────────────────────────

    @staticmethod
    def _plan_to_collab_tasks(
        execution_plan: Any,
        collaboration_id: str,
    ) -> list[CollaborationTask]:
        """Convert an ExecutionPlan's tasks into CollaborationTask objects.

        Preserves task order, dependency chains, and employee assignments.
        Adds a workspace key (task title slug) to each task.
        """
        tasks: list[CollaborationTask] = []
        for plan_task in execution_plan.tasks:
            # Build a simple slug for the workspace key
            workspace_key = re.sub(
                r"[^a-z0-9_]+",
                "_",
                plan_task.title.lower(),
            ).strip("_")[:48]

            collab_task = CollaborationTask(
                id=plan_task.id,
                title=plan_task.title,
                description=plan_task.description,
                employee_type=plan_task.assigned_employee,
                dependencies=list(plan_task.dependencies or []),
                workspace_key=workspace_key or plan_task.id,
                priority=getattr(plan_task, "priority", None) and
                         plan_task.priority.value or 5,
                metadata={
                    "plan_task_status": plan_task.status.name
                    if hasattr(plan_task.status, "name")
                    else str(plan_task.status),
                    "estimated_duration": getattr(plan_task, "estimated_duration", 0),
                    "collaboration_id": collaboration_id,
                },
            )
            tasks.append(collab_task)
        return tasks

    # ── Memory persistence ────────────────────────────────────────────────────

    async def _persist_to_memory(
        self,
        session: CollaborationSession,
        merged: MergedResult,
    ) -> None:
        """Store collaboration history in the MemoryManager."""
        content = {
            "collaboration_id": session.collaboration_id,
            "goal": session.goal,
            "successful": merged.successful_count,
            "failed": merged.failed_count,
            "total": merged.total_tasks,
            "wall_duration_ms": merged.wall_duration_ms,
            "employees_used": list({t.employee_type for t in session.tasks}),
            "narrative_preview": merged.narrative[:500],
        }

        await self._memory_manager.store(  # type: ignore[union-attr]
            memory_type="task",
            title=f"Collaboration: {session.goal[:60]}",
            summary=(
                f"Multi-agent session with {merged.total_tasks} tasks. "
                f"{merged.successful_count} succeeded, {merged.failed_count} failed."
            ),
            content=str(content),
            importance_score=0.7,
            tags=["collaboration", "multi-agent"],
            source="collaboration_manager",
        )


# ── import re at module level ─────────────────────────────────────────────────
import re  # noqa: E402  (placed here to avoid circular import concerns)
