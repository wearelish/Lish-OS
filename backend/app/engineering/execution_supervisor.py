"""ExecutionSupervisor — tracks and coordinates worker progress during execution.

The ExecutionSupervisor is injected into the engineering pipeline to:

1. Register worker instances as they are created.
2. Record task state transitions (PENDING → RUNNING → DONE / FAILED).
3. Accumulate retry counts and an ordered execution timeline.
4. Attempt automatic recovery when a worker fails (re-queue with backoff).
5. Expose a snapshot of current progress for the EngineeringReporter.

Design
------
The supervisor is stateful per engineering session.  A new instance is
created for each :class:`EngineeringSession`.  It does not run I/O itself —
callers invoke its registration and update methods, and the EngineeringManager
drives the underlying collaboration / execution.

Worker lifecycle
----------------
    register_worker()  — announce a worker before it starts
    start_task()       — mark a task as RUNNING
    complete_task()    — mark a task as DONE
    fail_task()        — mark a task as FAILED (triggers retry logic)
    snapshot()         — return current SupervisorState for reporting
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)


# ── Enums ─────────────────────────────────────────────────────────────────────


class WorkerStatus(StrEnum):
    """Lifecycle status of a single worker in the engineering pipeline."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    RETRYING = "RETRYING"


# ── WorkerProgress ────────────────────────────────────────────────────────────


@dataclass
class WorkerProgress:
    """Progress snapshot for a single worker.

    Attributes:
        worker_id:     Unique identifier for this worker.
        worker_type:   Employee type (e.g. ``"developer"``).
        task_id:       ID of the task this worker is executing.
        task_title:    Human-readable task title.
        status:        Current worker status.
        started_at:    When this worker started the task.
        completed_at:  When this worker finished the task.
        duration_ms:   Wall-clock task duration in milliseconds.
        output:        Captured task output (truncated to 500 chars in summary).
        error:         Error message if status is FAILED.
        retries:       Number of retries attempted for this task.
        metadata:      Arbitrary extra context.
    """

    worker_id: str
    worker_type: str
    task_id: str
    task_title: str
    status: WorkerStatus = WorkerStatus.PENDING
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_ms: float = 0.0
    output: str = ""
    error: str | None = None
    retries: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "worker_id": self.worker_id,
            "worker_type": self.worker_type,
            "task_id": self.task_id,
            "task_title": self.task_title,
            "status": self.status.value,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat()
            if self.completed_at
            else None,
            "duration_ms": round(self.duration_ms, 1),
            "output": self.output[:500],
            "error": self.error,
            "retries": self.retries,
            "metadata": self.metadata,
        }


# ── SupervisorState ───────────────────────────────────────────────────────────


@dataclass
class SupervisorState:
    """Complete state snapshot of the ExecutionSupervisor.

    Attributes:
        session_id:        Back-reference to the engineering session.
        total_workers:     Total registered workers.
        completed_workers: Workers that reached COMPLETED status.
        failed_workers:    Workers that reached FAILED status (after retries).
        pending_workers:   Workers that have not started yet.
        running_workers:   Workers currently executing a task.
        total_retries:     Cumulative retry count.
        timeline:          Ordered list of state-change events.
        workers:           All worker progress objects.
    """

    session_id: str
    total_workers: int = 0
    completed_workers: int = 0
    failed_workers: int = 0
    pending_workers: int = 0
    running_workers: int = 0
    total_retries: int = 0
    timeline: list[dict[str, Any]] = field(default_factory=list)
    workers: list[WorkerProgress] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "total_workers": self.total_workers,
            "completed_workers": self.completed_workers,
            "failed_workers": self.failed_workers,
            "pending_workers": self.pending_workers,
            "running_workers": self.running_workers,
            "total_retries": self.total_retries,
            "is_successful": self.failed_workers == 0 and self.total_workers > 0,
            "timeline": self.timeline,
            "workers": [w.to_dict() for w in self.workers],
        }


# ── ExecutionSupervisor ───────────────────────────────────────────────────────


class ExecutionSupervisor:
    """Tracks worker progress for a single engineering session.

    Args:
        session_id:  ID of the owning :class:`EngineeringSession`.
        max_retries: Maximum times a failed task may be retried (default 1).
    """

    def __init__(self, session_id: str, *, max_retries: int = 1) -> None:
        self._session_id = session_id
        self._max_retries = max_retries
        self._workers: dict[str, WorkerProgress] = {}
        self._timeline: list[dict[str, Any]] = []
        self._total_retries: int = 0

    # ── Registration ──────────────────────────────────────────────────────────

    def register_worker(
        self,
        worker_type: str,
        task_id: str,
        task_title: str,
        *,
        worker_id: str | None = None,
    ) -> WorkerProgress:
        """Register a new worker before it starts executing.

        Args:
            worker_type: Employee type (e.g. ``"developer"``).
            task_id:     ID of the task this worker will execute.
            task_title:  Human-readable task title.
            worker_id:   Optional explicit ID (auto-generated if not given).

        Returns:
            A new :class:`WorkerProgress` in PENDING state.
        """
        wid = worker_id or str(uuid.uuid4())
        progress = WorkerProgress(
            worker_id=wid,
            worker_type=worker_type,
            task_id=task_id,
            task_title=task_title,
        )
        self._workers[wid] = progress
        self._record_event(
            "worker_registered", worker_id=wid, worker_type=worker_type, task_id=task_id
        )
        logger.debug(
            "supervisor: worker registered",
            worker_id=wid,
            worker_type=worker_type,
            task_id=task_id,
        )
        return progress

    # ── State transitions ─────────────────────────────────────────────────────

    def start_task(self, worker_id: str) -> None:
        """Transition a worker to RUNNING.

        Args:
            worker_id: The worker's unique ID.

        Raises:
            KeyError: If the worker is not registered.
        """
        wp = self._get(worker_id)
        wp.status = WorkerStatus.RUNNING
        wp.started_at = datetime.now(UTC)
        self._record_event("task_started", worker_id=worker_id, task_id=wp.task_id)
        logger.info(
            "supervisor: task started",
            worker_id=worker_id,
            task_id=wp.task_id,
            worker_type=wp.worker_type,
        )

    def complete_task(self, worker_id: str, *, output: str = "") -> None:
        """Transition a worker to COMPLETED.

        Args:
            worker_id: The worker's unique ID.
            output:    Captured task output.

        Raises:
            KeyError: If the worker is not registered.
        """
        wp = self._get(worker_id)
        wp.status = WorkerStatus.COMPLETED
        wp.completed_at = datetime.now(UTC)
        wp.output = output
        if wp.started_at:
            wp.duration_ms = (wp.completed_at - wp.started_at).total_seconds() * 1000
        self._record_event(
            "task_completed",
            worker_id=worker_id,
            task_id=wp.task_id,
            duration_ms=round(wp.duration_ms, 1),
        )
        logger.info(
            "supervisor: task completed",
            worker_id=worker_id,
            task_id=wp.task_id,
            duration_ms=round(wp.duration_ms, 1),
        )

    def fail_task(self, worker_id: str, *, error: str) -> bool:
        """Transition a worker to FAILED or RETRYING.

        If the worker has not exceeded ``max_retries``, the status is set
        to RETRYING and the caller should re-queue the task.  Otherwise
        the worker is marked FAILED.

        Args:
            worker_id: The worker's unique ID.
            error:     Error description.

        Returns:
            ``True`` if the task will be retried, ``False`` if it is
            permanently failed.

        Raises:
            KeyError: If the worker is not registered.
        """
        wp = self._get(worker_id)
        wp.error = error
        wp.completed_at = datetime.now(UTC)
        if wp.started_at:
            wp.duration_ms = (wp.completed_at - wp.started_at).total_seconds() * 1000

        if wp.retries < self._max_retries:
            wp.retries += 1
            wp.status = WorkerStatus.RETRYING
            wp.started_at = None
            wp.completed_at = None
            wp.duration_ms = 0.0
            self._total_retries += 1
            self._record_event(
                "task_retrying",
                worker_id=worker_id,
                task_id=wp.task_id,
                retry=wp.retries,
                error=error[:200],
            )
            logger.warning(
                "supervisor: task retrying",
                worker_id=worker_id,
                task_id=wp.task_id,
                retry=wp.retries,
                max_retries=self._max_retries,
            )
            return True

        wp.status = WorkerStatus.FAILED
        self._record_event(
            "task_failed",
            worker_id=worker_id,
            task_id=wp.task_id,
            error=error[:200],
        )
        logger.error(
            "supervisor: task failed permanently",
            worker_id=worker_id,
            task_id=wp.task_id,
            retries=wp.retries,
        )
        return False

    # ── Query API ─────────────────────────────────────────────────────────────

    def get_worker(self, worker_id: str) -> WorkerProgress | None:
        """Return a worker progress record, or None."""
        return self._workers.get(worker_id)

    def list_workers(self) -> list[WorkerProgress]:
        """Return all registered workers."""
        return list(self._workers.values())

    def snapshot(self) -> SupervisorState:
        """Return an immutable progress snapshot.

        Returns:
            A :class:`SupervisorState` summarising all workers.
        """
        workers = list(self._workers.values())
        state = SupervisorState(
            session_id=self._session_id,
            total_workers=len(workers),
            completed_workers=sum(
                1 for w in workers if w.status == WorkerStatus.COMPLETED
            ),
            failed_workers=sum(1 for w in workers if w.status == WorkerStatus.FAILED),
            pending_workers=sum(1 for w in workers if w.status == WorkerStatus.PENDING),
            running_workers=sum(1 for w in workers if w.status == WorkerStatus.RUNNING),
            total_retries=self._total_retries,
            timeline=list(self._timeline),
            workers=workers,
        )
        return state

    def timeline(self) -> list[dict[str, Any]]:
        """Return the raw event timeline list."""
        return list(self._timeline)

    # ── Private helpers ───────────────────────────────────────────────────────

    def _get(self, worker_id: str) -> WorkerProgress:
        if worker_id not in self._workers:
            raise KeyError(
                f"Worker '{worker_id}' is not registered with this supervisor."
            )
        return self._workers[worker_id]

    def _record_event(self, event: str, **data: Any) -> None:
        self._timeline.append(
            {
                "event": event,
                "occurred_at": datetime.now(UTC).isoformat(),
                "data": dict(data),
            }
        )
