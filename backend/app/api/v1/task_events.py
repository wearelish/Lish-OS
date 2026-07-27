"""TaskEventBus — per-task structured event queue for SSE streaming.

Each task gets its own isolated asyncio.Queue.  The queue accepts
structured event dicts that are streamed to the browser via SSE in
task.py's ``stream_logs`` endpoint.

No changes to any core pipeline class are required.  The task runner
in task.py produces events; the SSE generator in task.py consumes them.

Event shape
-----------
Every event is a plain dict::

    {
        "ts":       "<ISO-8601 UTC>",
        "type":     "<event_type>",       # see EventType constants below
        "event":    "<human label>",      # shown in LogPanel
        "detail":   "<detail string>",    # shown alongside label
        "stage":    "<pipeline_stage>",   # drives WorkflowTimeline
        "metadata": { ... },              # optional structured payload
    }

Pipeline stage values (``stage``)
-----------------------------------
planning | tool_selection | dispatch | executing | aggregation | done | error

Event type constants
--------------------
TASK_CREATED  PLANNING_STARTED  PLANNING_FINISHED
WORKFLOW_BUILT  EMPLOYEE_ASSIGNED  TOOL_SELECTED
TOOL_STARTED  TOOL_FINISHED
AGGREGATION_STARTED  AGGREGATION_FINISHED
TASK_COMPLETED  TASK_FAILED
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

# ── Event type constants ──────────────────────────────────────────────────────

TASK_CREATED          = "task_created"
PLANNING_STARTED      = "planning_started"
PLANNING_FINISHED     = "planning_finished"
WORKFLOW_BUILT        = "workflow_built"
EMPLOYEE_ASSIGNED     = "employee_assigned"
TOOL_SELECTED         = "tool_selected"
TOOL_STARTED          = "tool_started"
TOOL_FINISHED         = "tool_finished"
AGGREGATION_STARTED   = "aggregation_started"
AGGREGATION_FINISHED  = "aggregation_finished"
TASK_COMPLETED        = "task_completed"
TASK_FAILED           = "task_failed"

# Sentinel – SSE generator closes on this
_DONE_SENTINEL: dict[str, Any] = {"event": "__done__"}

# ── Stage labels ──────────────────────────────────────────────────────────────

_TYPE_TO_STAGE: dict[str, str] = {
    TASK_CREATED:         "planning",
    PLANNING_STARTED:     "planning",
    PLANNING_FINISHED:    "tool_selection",
    WORKFLOW_BUILT:       "tool_selection",
    EMPLOYEE_ASSIGNED:    "dispatch",
    TOOL_SELECTED:        "dispatch",
    TOOL_STARTED:         "executing",
    TOOL_FINISHED:        "executing",
    AGGREGATION_STARTED:  "aggregation",
    AGGREGATION_FINISHED: "aggregation",
    TASK_COMPLETED:       "done",
    TASK_FAILED:          "error",
}

# ── Human-readable labels ─────────────────────────────────────────────────────

_TYPE_TO_LABEL: dict[str, str] = {
    TASK_CREATED:         "Task Created",
    PLANNING_STARTED:     "Planning Started",
    PLANNING_FINISHED:    "Planning Finished",
    WORKFLOW_BUILT:       "Workflow Built",
    EMPLOYEE_ASSIGNED:    "Employee Assigned",
    TOOL_SELECTED:        "Tool Selected",
    TOOL_STARTED:         "Tool Started",
    TOOL_FINISHED:        "Tool Finished",
    AGGREGATION_STARTED:  "Aggregation Started",
    AGGREGATION_FINISHED: "Aggregation Finished",
    TASK_COMPLETED:       "Completed",
    TASK_FAILED:          "Failed",
}


# ── TaskEventBus ──────────────────────────────────────────────────────────────

class TaskEventBus:
    """Per-task event queue.  Thread-safe within a single asyncio event loop.

    Args:
        task_id: The task UUID this bus belongs to.
    """

    def __init__(self, task_id: str) -> None:
        self._task_id = task_id
        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._closed = False

    # ── Emit ──────────────────────────────────────────────────────────────────

    def emit(
        self,
        event_type: str,
        detail: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Put a structured event onto the queue and return it.

        Args:
            event_type: One of the module-level constants.
            detail:     Human-readable detail string (shown in LogPanel).
            metadata:   Optional structured payload (plan steps, tool name…).

        Returns:
            The event dict that was queued.
        """
        event: dict[str, Any] = {
            "ts":       datetime.now(timezone.utc).isoformat(),
            "type":     event_type,
            "event":    _TYPE_TO_LABEL.get(event_type, event_type),
            "detail":   detail,
            "stage":    _TYPE_TO_STAGE.get(event_type, "executing"),
            "metadata": metadata or {},
        }
        if not self._closed:
            self._queue.put_nowait(event)
        return event

    def close(self) -> None:
        """Signal the SSE generator that no more events will arrive."""
        if not self._closed:
            self._closed = True
            self._queue.put_nowait(_DONE_SENTINEL)

    # ── Consume ───────────────────────────────────────────────────────────────

    async def get(self) -> dict[str, Any]:
        """Wait for and return the next event (or the done sentinel)."""
        return await self._queue.get()

    def get_nowait(self) -> dict[str, Any] | None:
        """Return next event without blocking, or None if queue is empty."""
        try:
            return self._queue.get_nowait()
        except asyncio.QueueEmpty:
            return None

    def __repr__(self) -> str:
        return (
            f"<TaskEventBus task={self._task_id[:8]!r} "
            f"qsize={self._queue.qsize()} closed={self._closed}>"
        )


# ── Registry ──────────────────────────────────────────────────────────────────

# Module-level dict maps task_id → TaskEventBus.
# Populated by task.py when a task is created; consumed by the SSE generator.
_BUSES: dict[str, TaskEventBus] = {}


def create_bus(task_id: str) -> TaskEventBus:
    """Create and register a TaskEventBus for *task_id*."""
    bus = TaskEventBus(task_id)
    _BUSES[task_id] = bus
    return bus


def get_bus(task_id: str) -> TaskEventBus | None:
    """Return the bus for *task_id*, or None if it doesn't exist."""
    return _BUSES.get(task_id)


def remove_bus(task_id: str) -> None:
    """Remove the bus for *task_id* (call after SSE stream closes)."""
    _BUSES.pop(task_id, None)
