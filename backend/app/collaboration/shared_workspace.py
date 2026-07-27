"""SharedWorkspace — in-process shared state bus for multi-agent collaboration.

Employees read and write to a SharedWorkspace so they can:

- Publish intermediate outputs (``publish``)
- Read outputs from teammates (``read``)
- Claim exclusive ownership of a resource (``claim_resource``)
- Release ownership when done (``release_resource``)
- Broadcast progress notes (``post_progress``)
- List all activity in arrival order (``activity_log``)

Each collaboration session has exactly one SharedWorkspace instance,
created by CollaborationManager and injected into TaskCoordinator.

Design
------
- Thread-safe via asyncio.Lock (single-event-loop assumption).
- All public methods are coroutines so callers can be awaited uniformly.
- Typed WorkspaceEntry dataclass carries provenance for every entry.
- WorkspaceConflict raised when two employees try to publish the same key.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass
class WorkspaceEntry:
    """A single entry published to the shared workspace.

    Attributes:
        key:           Unique identifier for this piece of work.
        worker_id:     ID of the employee that published this entry.
        worker_type:   Employee type that published this entry.
        content:       The actual payload (string output from the employee).
        metadata:      Arbitrary extra context (task_id, model, tokens…).
        published_at:  UTC timestamp of publication.
        revision:      Monotonically increasing update counter for this key.
    """

    key: str
    worker_id: str
    worker_type: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)
    published_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    revision: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "worker_id": self.worker_id,
            "worker_type": self.worker_type,
            "content": self.content,
            "metadata": self.metadata,
            "published_at": self.published_at.isoformat(),
            "revision": self.revision,
        }


@dataclass
class ProgressNote:
    """A progress broadcast from an employee.

    Attributes:
        worker_id:   ID of the broadcasting employee.
        worker_type: Employee type.
        message:     Human-readable progress message.
        pct_done:    Optional completion percentage (0–100).
        posted_at:   UTC timestamp.
    """

    worker_id: str
    worker_type: str
    message: str
    pct_done: float | None = None
    posted_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        return {
            "worker_id": self.worker_id,
            "worker_type": self.worker_type,
            "message": self.message,
            "pct_done": self.pct_done,
            "posted_at": self.posted_at.isoformat(),
        }


@dataclass
class ActivityRecord:
    """One entry in the workspace activity log.

    Attributes:
        action:     One of ``"publish"``, ``"update"``, ``"claim"``,
                    ``"release"``, ``"progress"``.
        worker_id:  The employee that performed this action.
        subject:    The key or resource name the action was about.
        detail:     Optional human-readable summary.
        occurred_at: UTC timestamp.
    """

    action: str
    worker_id: str
    subject: str
    detail: str = ""
    occurred_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "worker_id": self.worker_id,
            "subject": self.subject,
            "detail": self.detail,
            "occurred_at": self.occurred_at.isoformat(),
        }


class WorkspaceConflict(Exception):
    """Raised when two employees attempt to publish to the same key
    without the caller explicitly opting in to an update."""

    def __init__(self, key: str, existing_worker: str, new_worker: str) -> None:
        super().__init__(
            f"Workspace conflict on key '{key}': "
            f"already owned by worker '{existing_worker}', "
            f"attempted overwrite by '{new_worker}'"
        )
        self.key = key
        self.existing_worker = existing_worker
        self.new_worker = new_worker


class SharedWorkspace:
    """In-process shared state bus used during a single collaboration session.

    Each session gets a fresh instance.  Employees interact with it using
    the async API so no blocking occurs in the event loop.

    Args:
        collaboration_id: The owning session ID (for logging / provenance).
    """

    def __init__(self, collaboration_id: str) -> None:
        self._collaboration_id = collaboration_id
        self._lock = asyncio.Lock()
        # key → WorkspaceEntry
        self._entries: dict[str, WorkspaceEntry] = {}
        # resource_name → worker_id that owns it
        self._resource_claims: dict[str, str] = {}
        # flat activity log in arrival order
        self._activity: list[ActivityRecord] = []
        # progress notes in arrival order
        self._progress_notes: list[ProgressNote] = []

    # ── Publishing ────────────────────────────────────────────────────────────

    async def publish(
        self,
        key: str,
        worker_id: str,
        worker_type: str,
        content: str,
        metadata: dict[str, Any] | None = None,
        *,
        allow_update: bool = False,
    ) -> WorkspaceEntry:
        """Publish output to the shared workspace under ``key``.

        Args:
            key:          Unique workspace key (e.g. ``"repo_analysis"``).
            worker_id:    ID of the publishing employee instance.
            worker_type:  Employee type name.
            content:      Text content to share.
            metadata:     Optional provenance metadata.
            allow_update: When ``True``, silently overwrite an existing entry
                          (increments revision).  When ``False`` (default)
                          and the key already exists owned by a different worker,
                          raises :class:`WorkspaceConflict`.

        Returns:
            The newly created or updated :class:`WorkspaceEntry`.

        Raises:
            WorkspaceConflict: On key collision when ``allow_update=False``.
        """
        async with self._lock:
            existing = self._entries.get(key)

            if existing is not None and not allow_update:
                if existing.worker_id != worker_id:
                    raise WorkspaceConflict(key, existing.worker_id, worker_id)

            if existing is not None and allow_update:
                entry = WorkspaceEntry(
                    key=key,
                    worker_id=worker_id,
                    worker_type=worker_type,
                    content=content,
                    metadata=metadata or {},
                    revision=existing.revision + 1,
                )
                action = "update"
            else:
                entry = WorkspaceEntry(
                    key=key,
                    worker_id=worker_id,
                    worker_type=worker_type,
                    content=content,
                    metadata=metadata or {},
                )
                action = "publish"

            self._entries[key] = entry
            self._activity.append(
                ActivityRecord(
                    action=action,
                    worker_id=worker_id,
                    subject=key,
                    detail=f"{worker_type} {action}d '{key}' (rev {entry.revision})",
                )
            )
            return entry

    async def read(self, key: str) -> WorkspaceEntry | None:
        """Return the workspace entry for ``key``, or ``None``."""
        async with self._lock:
            return self._entries.get(key)

    async def read_all(self) -> dict[str, WorkspaceEntry]:
        """Return a snapshot of all entries (shallow copy, safe to iterate)."""
        async with self._lock:
            return dict(self._entries)

    async def keys(self) -> list[str]:
        """Return the list of all published keys."""
        async with self._lock:
            return list(self._entries.keys())

    # ── Resource ownership ────────────────────────────────────────────────────

    async def claim_resource(
        self,
        resource: str,
        worker_id: str,
        *,
        force: bool = False,
    ) -> bool:
        """Attempt to claim exclusive ownership of a named resource.

        Args:
            resource:  Logical resource name (e.g. ``"codebase"``, ``"docs"``).
            worker_id: The employee trying to claim it.
            force:     Override an existing claim (use only for conflict resolution).

        Returns:
            ``True`` if the claim was granted, ``False`` if already claimed
            by another worker (and ``force=False``).
        """
        async with self._lock:
            current = self._resource_claims.get(resource)
            if current is not None and current != worker_id and not force:
                return False
            self._resource_claims[resource] = worker_id
            self._activity.append(
                ActivityRecord(
                    action="claim",
                    worker_id=worker_id,
                    subject=resource,
                    detail=f"'{worker_id}' claimed resource '{resource}'",
                )
            )
            return True

    async def release_resource(self, resource: str, worker_id: str) -> None:
        """Release a resource claim held by ``worker_id``.

        No-op if the resource is not claimed by this worker.
        """
        async with self._lock:
            if self._resource_claims.get(resource) == worker_id:
                del self._resource_claims[resource]
                self._activity.append(
                    ActivityRecord(
                        action="release",
                        worker_id=worker_id,
                        subject=resource,
                        detail=f"'{worker_id}' released resource '{resource}'",
                    )
                )

    async def resource_owner(self, resource: str) -> str | None:
        """Return the worker_id that owns a resource, or ``None``."""
        async with self._lock:
            return self._resource_claims.get(resource)

    async def all_resource_claims(self) -> dict[str, str]:
        """Return a snapshot of all current resource claims."""
        async with self._lock:
            return dict(self._resource_claims)

    # ── Progress broadcast ────────────────────────────────────────────────────

    async def post_progress(
        self,
        worker_id: str,
        worker_type: str,
        message: str,
        pct_done: float | None = None,
    ) -> None:
        """Broadcast a progress message from a worker.

        Args:
            worker_id:   Publishing employee ID.
            worker_type: Employee type name.
            message:     Progress description.
            pct_done:    Optional 0–100 completion percentage.
        """
        async with self._lock:
            note = ProgressNote(
                worker_id=worker_id,
                worker_type=worker_type,
                message=message,
                pct_done=pct_done,
            )
            self._progress_notes.append(note)
            self._activity.append(
                ActivityRecord(
                    action="progress",
                    worker_id=worker_id,
                    subject=worker_type,
                    detail=message,
                )
            )

    async def progress_notes(self) -> list[ProgressNote]:
        """Return all progress notes in arrival order."""
        async with self._lock:
            return list(self._progress_notes)

    # ── Activity log ──────────────────────────────────────────────────────────

    async def activity_log(self) -> list[ActivityRecord]:
        """Return the full activity log in arrival order."""
        async with self._lock:
            return list(self._activity)

    # ── Serialisation ─────────────────────────────────────────────────────────

    async def snapshot(self) -> dict[str, Any]:
        """Return a JSON-serialisable snapshot of the entire workspace state."""
        async with self._lock:
            return {
                "collaboration_id": self._collaboration_id,
                "entries": {k: v.to_dict() for k, v in self._entries.items()},
                "resource_claims": dict(self._resource_claims),
                "activity_count": len(self._activity),
                "progress_note_count": len(self._progress_notes),
                "activity": [a.to_dict() for a in self._activity],
                "progress_notes": [p.to_dict() for p in self._progress_notes],
            }

    def __repr__(self) -> str:
        return (
            f"<SharedWorkspace collaboration={self._collaboration_id!r} "
            f"entries={len(self._entries)} "
            f"claims={len(self._resource_claims)}>"
        )
