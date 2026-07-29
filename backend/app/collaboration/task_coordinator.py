"""TaskCoordinator — orchestrates parallel multi-agent task execution.

The TaskCoordinator is the execution heart of the Collaboration Engine.
It receives a list of CollaborationTask objects, resolves their dependency
order, and drives parallel execution using asyncio.

Responsibilities
----------------
- Translate an ExecutionPlan (from the existing TaskPlanner) into a list
  of CollaborationTask objects with dependency metadata.
- Execute tasks in dependency-aware parallel waves (same approach as
  TaskExecutor but with SharedWorkspace integration).
- Publish each worker's output to the SharedWorkspace after completion.
- Track progress, timelines, and per-task states.
- Expose the current worker roster for the UI.

Design
------
- TaskCoordinator is intentionally decoupled from EmployeeManager/Registry;
  it calls them through the injected ``employee_manager``.
- All state is per-session (created and owned by CollaborationManager).
- Does NOT redesign or replace TaskExecutor; it wraps/mirrors its approach
  while adding SharedWorkspace publication and collaboration tracking.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum, auto
from typing import TYPE_CHECKING, Any

from app.collaboration.dependency_resolver import DependencyResolver
from app.collaboration.shared_workspace import SharedWorkspace
from app.core.logging import get_logger

if TYPE_CHECKING:
    from app.employees.employee_manager import EmployeeManager

logger = get_logger(__name__)


# ── Enums ─────────────────────────────────────────────────────────────────────


class CollaborationTaskStatus(Enum):
    """Lifecycle status of a single collaboration task."""

    PENDING = auto()
    WAITING = auto()  # Waiting for dependencies
    RUNNING = auto()
    SUCCESS = auto()
    FAILED = auto()
    SKIPPED = auto()


# ── Value objects ─────────────────────────────────────────────────────────────


@dataclass
class CollaborationTask:
    """A single task within a multi-agent collaboration session.

    Extends the planner's EmployeeTask concept with collaboration-specific
    fields (worker assignment, shared workspace keys, claimed resources).

    Attributes:
        id:                 Unique task ID (UUID string).
        title:              Short human-readable title.
        description:        Full task instruction for the employee.
        employee_type:      Registered employee type name.
        dependencies:       IDs of tasks that must complete first.
        workspace_key:      Key under which the output is published.
        claimed_resources:  Resource names this task will claim exclusively.
        priority:           Integer priority (higher = more important).
        status:             Current lifecycle status.
        worker_id:          Instance ID of the employee running this task.
        output:             Text output produced (populated after completion).
        error:              Error message if failed.
        started_at:         UTC start timestamp.
        completed_at:       UTC completion timestamp.
        duration_ms:        Wall-clock execution time.
        metadata:           Arbitrary extra metadata.
    """

    title: str
    description: str
    employee_type: str
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    dependencies: list[str] = field(default_factory=list)
    workspace_key: str = ""
    claimed_resources: list[str] = field(default_factory=list)
    priority: int = 5
    status: CollaborationTaskStatus = CollaborationTaskStatus.PENDING
    worker_id: str | None = None
    output: str = ""
    error: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_ms: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def is_done(self) -> bool:
        return self.status in (
            CollaborationTaskStatus.SUCCESS,
            CollaborationTaskStatus.FAILED,
            CollaborationTaskStatus.SKIPPED,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "employee_type": self.employee_type,
            "dependencies": list(self.dependencies),
            "workspace_key": self.workspace_key,
            "claimed_resources": list(self.claimed_resources),
            "priority": self.priority,
            "status": self.status.name,
            "worker_id": self.worker_id,
            "output": self.output,
            "error": self.error,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat()
            if self.completed_at
            else None,
            "duration_ms": self.duration_ms,
            "metadata": self.metadata,
        }


@dataclass
class WorkerInfo:
    """Snapshot of an active worker's state for UI display.

    Attributes:
        worker_id:    Employee instance ID.
        worker_type:  Employee type name.
        task_id:      Current task ID.
        task_title:   Current task title.
        status:       One of IDLE, WORKING, DONE.
        started_at:   When the worker began its current task.
    """

    worker_id: str
    worker_type: str
    task_id: str
    task_title: str
    status: str  # "IDLE" | "WORKING" | "DONE"
    started_at: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "worker_id": self.worker_id,
            "worker_type": self.worker_type,
            "task_id": self.task_id,
            "task_title": self.task_title,
            "status": self.status,
            "started_at": self.started_at.isoformat() if self.started_at else None,
        }


@dataclass
class CoordinationResult:
    """The outcome of a full TaskCoordinator run.

    Attributes:
        collaboration_id:  The session this belongs to.
        tasks:             All tasks in execution order.
        total:             Total task count.
        successful:        Tasks that completed with SUCCESS.
        failed:            Tasks that ended with FAILED.
        skipped:           Tasks that were SKIPPED.
        total_duration_ms: Sum of all task durations.
        wall_duration_ms:  Real wall-clock time (parallel savings visible here).
        started_at:        Coordinator start timestamp.
        completed_at:      Coordinator completion timestamp.
    """

    collaboration_id: str
    tasks: list[CollaborationTask]
    started_at: datetime
    completed_at: datetime | None = None
    wall_duration_ms: float = 0.0

    @property
    def total(self) -> int:
        return len(self.tasks)

    @property
    def successful(self) -> int:
        return sum(1 for t in self.tasks if t.status == CollaborationTaskStatus.SUCCESS)

    @property
    def failed(self) -> int:
        return sum(1 for t in self.tasks if t.status == CollaborationTaskStatus.FAILED)

    @property
    def skipped(self) -> int:
        return sum(1 for t in self.tasks if t.status == CollaborationTaskStatus.SKIPPED)

    @property
    def total_duration_ms(self) -> float:
        return sum(t.duration_ms for t in self.tasks)

    @property
    def is_successful(self) -> bool:
        return self.failed == 0 and self.skipped == 0 and self.total > 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "collaboration_id": self.collaboration_id,
            "total": self.total,
            "successful": self.successful,
            "failed": self.failed,
            "skipped": self.skipped,
            "total_duration_ms": self.total_duration_ms,
            "wall_duration_ms": round(self.wall_duration_ms, 1),
            "is_successful": self.is_successful,
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat()
            if self.completed_at
            else None,
            "tasks": [t.to_dict() for t in self.tasks],
        }


# ── TaskCoordinator ───────────────────────────────────────────────────────────


class TaskCoordinator:
    """Executes a set of CollaborationTask objects in dependency-aware parallel waves.

    Each task is run by a temporarily spawned employee via EmployeeManager.
    Outputs are published to the SharedWorkspace after each task completes.

    Args:
        collaboration_id:  Session identifier (for logging and workspace).
        employee_manager:  The live EmployeeManager from the Kernel.
        workspace:         The SharedWorkspace for this session.
        session_id:        Session ID forwarded to employee run() calls.
        max_retries:       Per-task retry attempts (default 1).
    """

    def __init__(
        self,
        collaboration_id: str,
        employee_manager: EmployeeManager,
        workspace: SharedWorkspace,
        session_id: str | None = None,
        max_retries: int = 1,
    ) -> None:
        self._collab_id = collaboration_id
        self._manager = employee_manager
        self._workspace = workspace
        self._session_id = session_id or str(uuid.uuid4())
        self._max_retries = max_retries
        self._resolver = DependencyResolver()
        self._workers: dict[str, WorkerInfo] = {}  # task_id → WorkerInfo
        self._timeline: list[dict[str, Any]] = []  # chronological events

    # ── Public API ────────────────────────────────────────────────────────────

    async def coordinate(self, tasks: list[CollaborationTask]) -> CoordinationResult:
        """Execute all tasks in dependency-aware parallel waves.

        Args:
            tasks: List of :class:`CollaborationTask` to execute.

        Returns:
            A :class:`CoordinationResult` with per-task outcomes.
        """
        started_at = datetime.now(UTC)
        wall_start = time.monotonic()

        self._emit_event(
            "coordination_started",
            {
                "collaboration_id": self._collab_id,
                "total_tasks": len(tasks),
            },
        )

        if not tasks:
            return CoordinationResult(
                collaboration_id=self._collab_id,
                tasks=[],
                started_at=started_at,
                completed_at=datetime.now(UTC),
                wall_duration_ms=0.0,
            )

        # Compute waves for parallel scheduling
        try:
            waves = self._resolver.compute_waves(tasks)
        except Exception as exc:
            logger.error(
                "dependency resolution failed",
                collab_id=self._collab_id,
                error=str(exc),
            )
            # Mark all tasks failed
            for task in tasks:
                task.status = CollaborationTaskStatus.FAILED
                task.error = f"Dependency resolution failed: {exc}"
            return CoordinationResult(
                collaboration_id=self._collab_id,
                tasks=tasks,
                started_at=started_at,
                completed_at=datetime.now(UTC),
                wall_duration_ms=(time.monotonic() - wall_start) * 1000,
            )

        task_map = {t.id: t for t in tasks}
        completed_ids: set[str] = set()

        for wave in waves:
            wave_tasks = [task_map[tid] for tid in wave.task_ids if tid in task_map]
            if not wave_tasks:
                continue

            self._emit_event(
                "wave_started",
                {
                    "wave_index": wave.wave_index,
                    "task_ids": wave.task_ids,
                    "parallel": len(wave_tasks) > 1,
                },
            )

            # Mark as WAITING if dependencies aren't met, RUNNING otherwise
            for task in wave_tasks:
                deps_done = all(dep in completed_ids for dep in task.dependencies)
                task.status = (
                    CollaborationTaskStatus.RUNNING
                    if deps_done
                    else CollaborationTaskStatus.SKIPPED
                )

            runnable = [
                t for t in wave_tasks if t.status == CollaborationTaskStatus.RUNNING
            ]
            skipped = [
                t for t in wave_tasks if t.status == CollaborationTaskStatus.SKIPPED
            ]

            for task in skipped:
                completed_ids.add(task.id)

            if runnable:
                wave_results = await asyncio.gather(
                    *[self._run_one(task) for task in runnable],
                    return_exceptions=True,
                )
                for task, result in zip(runnable, wave_results):
                    if isinstance(result, Exception):
                        task.status = CollaborationTaskStatus.FAILED
                        task.error = str(result)
                        task.completed_at = datetime.now(UTC)
                    completed_ids.add(task.id)

            self._emit_event(
                "wave_completed",
                {
                    "wave_index": wave.wave_index,
                    "successful": sum(
                        1
                        for t in wave_tasks
                        if t.status == CollaborationTaskStatus.SUCCESS
                    ),
                    "failed": sum(
                        1
                        for t in wave_tasks
                        if t.status == CollaborationTaskStatus.FAILED
                    ),
                },
            )

        wall_duration_ms = (time.monotonic() - wall_start) * 1000
        completed_at = datetime.now(UTC)

        result = CoordinationResult(
            collaboration_id=self._collab_id,
            tasks=tasks,
            started_at=started_at,
            completed_at=completed_at,
            wall_duration_ms=wall_duration_ms,
        )

        self._emit_event(
            "coordination_completed",
            {
                "collaboration_id": self._collab_id,
                "successful": result.successful,
                "failed": result.failed,
                "skipped": result.skipped,
                "wall_duration_ms": round(wall_duration_ms, 1),
            },
        )

        logger.info(
            "coordination complete",
            collab_id=self._collab_id,
            total=result.total,
            successful=result.successful,
            failed=result.failed,
            wall_ms=round(wall_duration_ms, 1),
        )
        return result

    def workers_snapshot(self) -> list[WorkerInfo]:
        """Return the current snapshot of all workers."""
        return list(self._workers.values())

    def timeline(self) -> list[dict[str, Any]]:
        """Return the full event timeline in chronological order."""
        return list(self._timeline)

    # ── Private helpers ───────────────────────────────────────────────────────

    async def _run_one(self, task: CollaborationTask) -> None:
        """Execute a single CollaborationTask via EmployeeManager."""
        task.started_at = datetime.now(UTC)
        task_start = time.monotonic()

        # Claim any requested resources
        for resource in task.claimed_resources:
            await self._workspace.claim_resource(resource, task.id)

        # Register worker info
        worker_info = WorkerInfo(
            worker_id=task.id,  # use task id as worker key until employee spawned
            worker_type=task.employee_type,
            task_id=task.id,
            task_title=task.title,
            status="WORKING",
            started_at=task.started_at,
        )
        self._workers[task.id] = worker_info

        # Broadcast progress
        await self._workspace.post_progress(
            worker_id=task.id,
            worker_type=task.employee_type,
            message=f"Starting: {task.title}",
            pct_done=0.0,
        )

        self._emit_event(
            "task_started",
            {
                "task_id": task.id,
                "title": task.title,
                "employee_type": task.employee_type,
            },
        )

        employee = None
        last_error: str = ""

        for attempt in range(1, self._max_retries + 2):  # +2 for 0 retries = 1 attempt
            try:
                # Collect prior outputs from the workspace for context
                workspace_context = await self._build_workspace_context(task)

                # Spawn a temporary employee instance
                employee = await self._manager.start_employee(
                    task.employee_type,
                    name=f"{task.employee_type.capitalize()} (collab-{task.id[:8]})",
                )
                task.worker_id = employee.config.id
                worker_info.worker_id = employee.config.id

                # Build instruction (include workspace context for dependency awareness)
                instruction = task.description
                if workspace_context:
                    instruction = (
                        f"{task.description}\n\n"
                        f"--- Context from teammates ---\n{workspace_context}"
                    )

                task_result = await employee.run(
                    instruction,
                    session_id=self._session_id,
                )

                if task_result.success:
                    task.output = task_result.output
                    task.status = CollaborationTaskStatus.SUCCESS
                    task.duration_ms = task_result.duration_ms
                    break
                else:
                    last_error = task_result.error or "Employee returned failure"
                    if attempt <= self._max_retries:
                        await asyncio.sleep(0.5 * attempt)
                    continue

            except Exception as exc:
                last_error = str(exc)
                logger.warning(
                    "task execution attempt failed",
                    task_id=task.id,
                    attempt=attempt,
                    error=last_error,
                )
                if attempt <= self._max_retries:
                    await asyncio.sleep(0.5 * attempt)
            finally:
                # Always stop the employee after each attempt
                if employee is not None:
                    try:
                        await self._manager.stop_employee(employee.config.id)
                    except Exception:
                        pass
                    employee = None

        if task.status != CollaborationTaskStatus.SUCCESS:
            task.status = CollaborationTaskStatus.FAILED
            task.error = last_error or "Task failed after all attempts"

        task.completed_at = datetime.now(UTC)
        task.duration_ms = (time.monotonic() - task_start) * 1000

        # Release claimed resources
        for resource in task.claimed_resources:
            await self._workspace.release_resource(resource, task.id)

        # Publish output to shared workspace
        workspace_key = task.workspace_key or task.id
        if task.output:
            await self._workspace.publish(
                key=workspace_key,
                worker_id=task.worker_id or task.id,
                worker_type=task.employee_type,
                content=task.output,
                metadata={"task_id": task.id, "title": task.title},
                allow_update=True,
            )

        # Broadcast completion
        await self._workspace.post_progress(
            worker_id=task.worker_id or task.id,
            worker_type=task.employee_type,
            message=(
                f"Completed: {task.title}"
                if task.status == CollaborationTaskStatus.SUCCESS
                else f"Failed: {task.title} — {task.error}"
            ),
            pct_done=100.0 if task.status == CollaborationTaskStatus.SUCCESS else None,
        )

        worker_info.status = "DONE"

        self._emit_event(
            "task_completed",
            {
                "task_id": task.id,
                "title": task.title,
                "employee_type": task.employee_type,
                "status": task.status.name,
                "duration_ms": round(task.duration_ms, 1),
            },
        )

        logger.info(
            "collaboration task done",
            task_id=task.id,
            status=task.status.name,
            duration_ms=round(task.duration_ms, 1),
        )

    async def _build_workspace_context(self, task: CollaborationTask) -> str:
        """Build a context string from prior workspace entries relevant to this task."""
        entries = await self._workspace.read_all()
        if not entries:
            return ""
        # Only include entries from tasks this task depends on
        relevant_keys = set(task.dependencies) | {dep for dep in task.dependencies}
        # Also include all entries if dependencies are by workspace key
        lines: list[str] = []
        for key, entry in entries.items():
            meta = entry.metadata if hasattr(entry, "metadata") else {}
            entry_task_id = meta.get("task_id", "")
            if entry_task_id in relevant_keys or key in relevant_keys:
                worker_type = (
                    entry.worker_type
                    if hasattr(entry, "worker_type")
                    else meta.get("worker_type", "teammate")
                )
                content = entry.content if hasattr(entry, "content") else str(entry)
                lines.append(f"[{worker_type.capitalize()}] {content[:500]}")

        return "\n\n".join(lines)

    def _emit_event(self, event_type: str, data: dict[str, Any]) -> None:
        """Append a timestamped event to the timeline."""
        self._timeline.append(
            {
                "event": event_type,
                "occurred_at": datetime.now(UTC).isoformat(),
                "data": data,
            }
        )
