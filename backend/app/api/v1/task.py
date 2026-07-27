"""Task API — /api/v1/task

Real orchestration pipeline with per-stage event emission.

Each submitted task runs the FULL workforce pipeline:
    TaskPlanner → TaskDispatcher → TaskExecutor → ResultAggregator

Events are emitted at every stage boundary and streamed to the browser
via Server-Sent Events (SSE).  The WorkflowTimeline in the UI is driven
by per-task plan data returned from the /workflow endpoint.

Routes
------
POST /api/v1/task                  — create and start a task
GET  /api/v1/task/{id}             — poll task status
GET  /api/v1/task/{id}/workflow    — WorkflowPlan steps (for UI timeline)
GET  /api/v1/task/{id}/logs        — SSE stream of structured events
GET  /api/v1/task/{id}/result      — final aggregated result
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import Field

from app.core.logging import get_logger
from app.schemas.base import BaseSchema
from app.api.v1.task_events import (
    TaskEventBus,
    create_bus,
    get_bus,
    remove_bus,
    # event type constants
    TASK_CREATED,
    PLANNING_STARTED,
    PLANNING_FINISHED,
    WORKFLOW_BUILT,
    EMPLOYEE_ASSIGNED,
    TOOL_SELECTED,
    AGGREGATION_STARTED,
    AGGREGATION_FINISHED,
    TASK_COMPLETED,
    TASK_FAILED,
)

router = APIRouter(prefix="/task", tags=["task"])
logger = get_logger(__name__)

# ── In-memory task store ──────────────────────────────────────────────────────
_TASKS: dict[str, dict[str, Any]] = {}


# ── Schemas ───────────────────────────────────────────────────────────────────

class CreateTaskRequest(BaseSchema):
    goal: str = Field(min_length=1, description="Natural-language goal.")
    priority: int = Field(default=5, ge=1, le=10)


class TaskStatusResponse(BaseSchema):
    task_id: str
    status: str  # PENDING | PLANNING | DISPATCHING | EXECUTING | AGGREGATING | COMPLETED | FAILED
    goal: str
    created_at: str
    started_at: str | None = None
    completed_at: str | None = None
    duration_ms: float = 0.0
    step_count: int = 0
    log_count: int = 0
    plan_category: str | None = None


class WorkflowStepResponse(BaseSchema):
    step_index: int
    task_id: str
    title: str
    description: str
    employee_type: str
    status: str  # pending | running | success | failed | skipped
    duration_ms: float = 0.0
    output_preview: str = ""
    error: str | None = None


class WorkflowResponse(BaseSchema):
    task_id: str
    goal: str
    plan_id: str | None = None
    plan_category: str | None = None
    total_steps: int
    completed_steps: int
    failed_steps: int
    steps: list[WorkflowStepResponse]


class TaskResultResponse(BaseSchema):
    task_id: str
    status: str
    output: str
    error: str | None = None
    duration_ms: float
    metadata: dict[str, Any] = Field(default_factory=dict)


# ── Kernel accessor ───────────────────────────────────────────────────────────

def _kernel():
    """Return the kernel singleton.  Importable name so tests can patch it."""
    from app.kernel import kernel as _k
    return _k


def _get_kernel_components() -> tuple[Any, Any, Any, Any, Any]:
    """Return (planner, dispatcher, executor, aggregator, tool_manager) from kernel.

    Raises HTTPException 503 if kernel is not ready.
    """
    kernel = _kernel()
    if not kernel.is_initialized:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Kernel not yet initialized.",
        )
    orch = kernel.orchestrator
    if orch is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Orchestrator not yet initialized.",
        )
    # Access internal components through the orchestrator
    missing = []
    for attr in ("_task_planner", "_task_dispatcher", "_task_executor", "_result_aggregator", "_tool_manager"):
        if getattr(orch, attr, None) is None:
            missing.append(attr)
    if missing:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Orchestrator components not ready: {missing}",
        )
    return (
        orch._task_planner,
        orch._task_dispatcher,
        orch._task_executor,
        orch._result_aggregator,
        orch._tool_manager,
    )


# ── Real pipeline runner ──────────────────────────────────────────────────────

async def _run_pipeline(
    task_id: str,
    goal: str,
    priority: int,
    bus: TaskEventBus,
) -> None:
    """Execute the full workforce pipeline with per-stage event emission.

    Stages
    ------
    1. Plan     — TaskPlanner.plan() / async_plan()
    2. Dispatch — TaskDispatcher.dispatch()
    3. Execute  — TaskExecutor.execute()
    4. Aggregate— ResultAggregator.aggregate()

    Every stage emits structured events consumed by the SSE stream.
    """
    task = _TASKS[task_id]
    t0 = time.monotonic()

    # ── Stage 1: Planning ─────────────────────────────────────────────────────
    task["status"] = "PLANNING"
    task["started_at"] = datetime.now(timezone.utc).isoformat()

    bus.emit(PLANNING_STARTED, f"Decomposing goal into tasks…", {"goal": goal[:120]})

    try:
        kernel = _kernel()
        if not kernel.is_initialized or kernel.orchestrator is None:
            raise RuntimeError("Kernel / Orchestrator not available.")

        orch = kernel.orchestrator
        planner    = orch._task_planner
        dispatcher = orch._task_dispatcher
        executor   = orch._task_executor
        aggregator = orch._result_aggregator
        tool_mgr   = orch._tool_manager

        # Run planning — prefer async_plan (AI + fallback) when available
        if hasattr(planner, "async_plan"):
            workforce_plan = await planner.async_plan(goal)
        else:
            workforce_plan = planner.plan(goal)

    except Exception as exc:
        elapsed = (time.monotonic() - t0) * 1000
        _fail_task(task_id, task, str(exc), elapsed)
        bus.emit(TASK_FAILED, str(exc))
        bus.close()
        logger.error("pipeline: planning failed", task_id=task_id, error=str(exc))
        return

    # Emit plan details — drives WorkflowTimeline
    plan_steps_meta = [
        {
            "task_id":       t.id,
            "title":         t.title,
            "description":   t.description[:200],
            "employee_type": t.assigned_employee,
            "status":        "pending",
        }
        for t in workforce_plan.tasks
    ]
    task["plan_id"]       = workforce_plan.id
    task["plan_category"] = workforce_plan.category
    task["plan_steps"]    = plan_steps_meta
    task["step_count"]    = workforce_plan.total_tasks

    bus.emit(
        PLANNING_FINISHED,
        f"Plan ready · {workforce_plan.total_tasks} tasks · category: {workforce_plan.category}",
        {
            "plan_id":       workforce_plan.id,
            "plan_category": workforce_plan.category,
            "total_tasks":   workforce_plan.total_tasks,
            "plan_steps":    plan_steps_meta,
        },
    )

    # Emit per-task employee assignments
    for t in workforce_plan.tasks:
        bus.emit(
            EMPLOYEE_ASSIGNED,
            f"{t.assigned_employee.capitalize()} → {t.title}",
            {"task_id": t.id, "employee_type": t.assigned_employee, "title": t.title},
        )
        bus.emit(
            TOOL_SELECTED,
            f"Tools available for {t.assigned_employee}",
            {"task_id": t.id, "employee_type": t.assigned_employee},
        )

    bus.emit(WORKFLOW_BUILT, f"Workflow ready — {workforce_plan.total_tasks} step(s)")

    # ── Stage 2: Dispatch ─────────────────────────────────────────────────────
    task["status"] = "DISPATCHING"

    try:
        tools_allowed: list[str] = tool_mgr.list_tools() if tool_mgr else []
        dispatch_summary = dispatcher.dispatch(
            workforce_plan,
            run_context={
                "session_id":   None,
                "tools_allowed": tools_allowed,
                "metadata":     {"task_id": task_id, "priority": priority},
            },
        )
    except Exception as exc:
        elapsed = (time.monotonic() - t0) * 1000
        _fail_task(task_id, task, f"Dispatch failed: {exc}", elapsed)
        bus.emit(TASK_FAILED, f"Dispatch error: {exc}")
        bus.close()
        logger.error("pipeline: dispatch failed", task_id=task_id, error=str(exc))
        return

    logger.info(
        "pipeline: dispatch complete",
        task_id=task_id,
        dispatched=dispatch_summary.dispatched_count,
        failed=dispatch_summary.failed_count,
    )

    # ── Stage 3: Execute ──────────────────────────────────────────────────────
    task["status"] = "EXECUTING"

    # Mark plan steps as running — update step status table
    _update_all_plan_steps(task_id, "running")

    try:
        exec_summary = await executor.execute(dispatch_summary)
    except Exception as exc:
        elapsed = (time.monotonic() - t0) * 1000
        _fail_task(task_id, task, f"Execution failed: {exc}", elapsed)
        bus.emit(TASK_FAILED, f"Execution error: {exc}")
        bus.close()
        logger.error("pipeline: execution failed", task_id=task_id, error=str(exc))
        return

    # Emit per-task execution results
    for er in exec_summary.results:
        step_status = "success" if er.is_successful else ("failed" if er.is_failed else "skipped")
        _update_plan_step(task_id, er.dispatch_task_id, step_status, er.duration_ms, er.output)

        if er.is_successful:
            bus.emit(
                "tool_finished",
                f"{er.employee_type or 'employee'} · {er.task_title} · OK ({er.duration_ms:.0f}ms)",
                {
                    "task_id":       er.dispatch_task_id,
                    "employee_type": er.employee_type,
                    "title":         er.task_title,
                    "status":        "success",
                    "duration_ms":   er.duration_ms,
                    "output_preview": er.output[:200] if er.output else "",
                },
            )
        else:
            error_msg = er.error.message if er.error else "Unknown error"
            bus.emit(
                TASK_FAILED,
                f"{er.employee_type or 'employee'} · {er.task_title} · FAILED: {error_msg}",
                {
                    "task_id":       er.dispatch_task_id,
                    "employee_type": er.employee_type,
                    "title":         er.task_title,
                    "status":        "failed",
                    "error":         error_msg,
                },
            )

    # ── Stage 4: Aggregate ────────────────────────────────────────────────────
    task["status"] = "AGGREGATING"
    bus.emit(AGGREGATION_STARTED, f"Aggregating {exec_summary.total_tasks} task results…")

    try:
        agg_result = aggregator.aggregate(
            exec_summary,
            plan_goal=goal,
            plan_metadata={"plan_category": workforce_plan.category},
        )
    except Exception as exc:
        elapsed = (time.monotonic() - t0) * 1000
        _fail_task(task_id, task, f"Aggregation failed: {exc}", elapsed)
        bus.emit(TASK_FAILED, f"Aggregation error: {exc}")
        bus.close()
        logger.error("pipeline: aggregation failed", task_id=task_id, error=str(exc))
        return

    elapsed = (time.monotonic() - t0) * 1000
    final_status = "COMPLETED" if agg_result.is_successful else "FAILED"

    bus.emit(
        AGGREGATION_FINISHED,
        f"Aggregation complete · {agg_result.successful_count}/{agg_result.total_tasks} tasks succeeded",
        {
            "total_tasks":      agg_result.total_tasks,
            "successful_count": agg_result.successful_count,
            "failed_count":     agg_result.failed_count,
            "duration_ms":      round(elapsed, 1),
        },
    )

    # Store final result
    task["status"]       = final_status
    task["completed_at"] = datetime.now(timezone.utc).isoformat()
    task["duration_ms"]  = elapsed
    task["result"] = {
        "task_id":    task_id,
        "status":     final_status,
        "output":     agg_result.narrative,
        "error":      agg_result.error_summary,
        "duration_ms": elapsed,
        "metadata": {
            "plan_id":          workforce_plan.id,
            "plan_category":    workforce_plan.category,
            "total_tasks":      agg_result.total_tasks,
            "successful_tasks": agg_result.successful_count,
            "failed_tasks":     agg_result.failed_count,
            "skipped_tasks":    agg_result.skipped_count,
            "task_outputs":     [t.to_dict() for t in agg_result.task_outputs],
            **agg_result.metadata,
        },
    }

    if final_status == "COMPLETED":
        bus.emit(TASK_COMPLETED, f"Done in {elapsed / 1000:.1f}s · {agg_result.successful_count} tasks completed")
    else:
        bus.emit(TASK_FAILED, agg_result.error_summary or "One or more tasks failed.")

    bus.close()
    logger.info(
        "pipeline: complete",
        task_id=task_id,
        status=final_status,
        duration_ms=round(elapsed, 1),
        tasks=agg_result.total_tasks,
    )


# ── Helper mutations ──────────────────────────────────────────────────────────

def _fail_task(task_id: str, task: dict[str, Any], error: str, elapsed_ms: float) -> None:
    task["status"]       = "FAILED"
    task["completed_at"] = datetime.now(timezone.utc).isoformat()
    task["duration_ms"]  = elapsed_ms
    task["result"] = {
        "task_id":    task_id,
        "status":     "FAILED",
        "output":     "",
        "error":      error,
        "duration_ms": elapsed_ms,
        "metadata":   {},
    }


def _update_all_plan_steps(task_id: str, new_status: str) -> None:
    for step in _TASKS.get(task_id, {}).get("plan_steps", []):
        step["status"] = new_status


def _update_plan_step(
    task_id: str,
    dispatch_task_id: str,
    new_status: str,
    duration_ms: float = 0.0,
    output: str = "",
) -> None:
    for step in _TASKS.get(task_id, {}).get("plan_steps", []):
        if step.get("task_id") == dispatch_task_id:
            step["status"]   = new_status
            step["duration_ms"] = duration_ms
            step["output_preview"] = output[:200] if output else ""
            break


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("", response_model=TaskStatusResponse, status_code=202)
async def create_task(body: CreateTaskRequest) -> TaskStatusResponse:
    """Create and start a task. Returns immediately; poll /{id} for updates."""
    task_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    _TASKS[task_id] = {
        "task_id":      task_id,
        "status":       "PENDING",
        "goal":         body.goal,
        "created_at":   now,
        "started_at":   None,
        "completed_at": None,
        "duration_ms":  0.0,
        "step_count":   0,
        "plan_id":      None,
        "plan_category": None,
        "plan_steps":   [],
        "logs":         [],      # kept for legacy compat — SSE uses bus
        "result":       None,
    }

    bus = create_bus(task_id)
    bus.emit(TASK_CREATED, body.goal[:120], {"goal": body.goal, "priority": body.priority})

    asyncio.create_task(_run_pipeline(task_id, body.goal, body.priority, bus))
    return _status_response(task_id)


@router.get("/{task_id}", response_model=TaskStatusResponse)
async def get_task(task_id: str) -> TaskStatusResponse:
    _require(task_id)
    return _status_response(task_id)


@router.get("/{task_id}/workflow", response_model=WorkflowResponse)
async def get_workflow(task_id: str) -> WorkflowResponse:
    """Return the WorkflowPlan steps so the UI timeline can render actual tasks."""
    _require(task_id)
    task = _TASKS[task_id]

    steps: list[WorkflowStepResponse] = []
    for i, s in enumerate(task.get("plan_steps", [])):
        steps.append(WorkflowStepResponse(
            step_index     = i,
            task_id        = s.get("task_id", ""),
            title          = s.get("title", ""),
            description    = s.get("description", ""),
            employee_type  = s.get("employee_type", ""),
            status         = s.get("status", "pending"),
            duration_ms    = s.get("duration_ms", 0.0),
            output_preview = s.get("output_preview", ""),
            error          = s.get("error"),
        ))

    completed = sum(1 for s in steps if s.status == "success")
    failed    = sum(1 for s in steps if s.status == "failed")

    return WorkflowResponse(
        task_id          = task_id,
        goal             = task["goal"],
        plan_id          = task.get("plan_id"),
        plan_category    = task.get("plan_category"),
        total_steps      = len(steps),
        completed_steps  = completed,
        failed_steps     = failed,
        steps            = steps,
    )


@router.get("/{task_id}/result", response_model=TaskResultResponse)
async def get_result(task_id: str) -> TaskResultResponse:
    _require(task_id)
    task = _TASKS[task_id]
    if task["result"] is None:
        raise HTTPException(status_code=202, detail="Task not yet complete.")
    return TaskResultResponse(**task["result"])


@router.get("/{task_id}/logs")
async def stream_logs(task_id: str) -> StreamingResponse:
    """SSE stream of structured events.  Closes automatically when task finishes."""
    _require(task_id)

    async def event_gen():
        bus = get_bus(task_id)

        # If task already finished before the client connected, drain any
        # queued events then send __done__ immediately.
        if bus is None:
            task = _TASKS[task_id]
            # Re-synthesise a minimal closed-session event
            yield _sse({"ts": datetime.now(timezone.utc).isoformat(),
                         "type": "task_completed" if task["status"] == "COMPLETED" else "task_failed",
                         "event": task["status"],
                         "detail": f"Task {task['status'].lower()}",
                         "stage": "done" if task["status"] == "COMPLETED" else "error",
                         "metadata": {}})
            yield _sse({"event": "__done__"})
            return

        while True:
            try:
                entry = await asyncio.wait_for(bus.get(), timeout=30.0)
            except asyncio.TimeoutError:
                # Send a heartbeat comment so nginx/proxy doesn't close the conn
                yield ": heartbeat\n\n"
                continue

            if entry.get("event") == "__done__":
                yield _sse(entry)
                remove_bus(task_id)
                break

            yield _sse(entry)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control":    "no-cache",
            "X-Accel-Buffering": "no",
            "Connection":       "keep-alive",
        },
    )


# ── Private helpers ───────────────────────────────────────────────────────────

def _sse(data: dict[str, Any]) -> str:
    return f"data: {json.dumps(data)}\n\n"


def _require(task_id: str) -> None:
    if task_id not in _TASKS:
        raise HTTPException(status_code=404, detail=f"Task '{task_id}' not found.")


def _status_response(task_id: str) -> TaskStatusResponse:
    t = _TASKS[task_id]
    return TaskStatusResponse(
        task_id      = t["task_id"],
        status       = t["status"],
        goal         = t["goal"],
        created_at   = t["created_at"],
        started_at   = t["started_at"],
        completed_at = t["completed_at"],
        duration_ms  = t["duration_ms"],
        step_count   = t["step_count"],
        log_count    = len(t.get("plan_steps", [])),
        plan_category = t.get("plan_category"),
    )
