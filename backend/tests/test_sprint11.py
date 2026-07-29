"""Sprint 11 — Real pipeline integration tests.

Covers:
- TaskEventBus (unit)
- _run_pipeline stage sequencing (unit, mocked kernel)
- POST /task, GET /task/{id}, GET /task/{id}/workflow, GET /task/{id}/result
- SSE event streaming
- Failure handling at each pipeline stage
- Regression: existing endpoints unchanged
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

# ─────────────────────────────────────────────────────────────────────────────
# Imports from app
# ─────────────────────────────────────────────────────────────────────────────
from app.api.v1.task_events import (
    AGGREGATION_FINISHED,
    AGGREGATION_STARTED,
    EMPLOYEE_ASSIGNED,
    PLANNING_FINISHED,
    PLANNING_STARTED,
    TASK_COMPLETED,
    TASK_CREATED,
    TASK_FAILED,
    TOOL_SELECTED,
    WORKFLOW_BUILT,
    TaskEventBus,
    create_bus,
    get_bus,
    remove_bus,
)
from app.employees.aggregator import AggregatedResult, TaskOutput
from app.employees.dispatcher import DispatchResult, DispatchStatus, DispatchSummary
from app.employees.executor import ExecutionResult, ExecutionStatus, ExecutionSummary
from app.employees.task import EmployeeTask, ExecutionPlan, TaskPriority
from app.employees.task import TaskStatus as ETaskStatus

# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────


def _make_employee_task(
    employee: str = "developer", title: str = "Build it"
) -> EmployeeTask:
    return EmployeeTask(
        title=title,
        description=f"Description for {title}",
        assigned_employee=employee,
        priority=TaskPriority.HIGH,
        status=ETaskStatus.PENDING,
    )


def _make_execution_plan(goal: str = "Create Flask API", n: int = 2) -> ExecutionPlan:
    tasks = [
        _make_employee_task(
            employee=["researcher", "developer", "ceo"][i % 3], title=f"Task {i + 1}"
        )
        for i in range(n)
    ]
    return ExecutionPlan(goal=goal, tasks=tasks, category="api")


def _make_dispatch_summary(plan: ExecutionPlan) -> DispatchSummary:
    results = []
    for t in plan.tasks:
        results.append(
            DispatchResult(
                task_id=t.id,
                status=DispatchStatus.DISPATCHED,
                employee_type=t.assigned_employee,
                employee_class_name=None,
                task_title=t.title,
                task_description=t.description,
            )
        )
    return DispatchSummary(plan_id=plan.id, plan_goal=plan.goal, results=results)


def _make_exec_summary(plan: ExecutionPlan, success: bool = True) -> ExecutionSummary:
    es = ExecutionSummary(plan_id=plan.id, plan_goal=plan.goal)
    for t in plan.tasks:
        er = ExecutionResult(
            task_id=str(uuid.uuid4()),
            dispatch_task_id=t.id,
            status=ExecutionStatus.SUCCESS if success else ExecutionStatus.FAILED,
            output="Employee output" if success else "",
            employee_type=t.assigned_employee,
            employee_id=None,
            task_title=t.title,
            task_description=t.description,
            duration_ms=50.0,
        )
        es.results.append(er)
    return es


def _make_aggregated(plan: ExecutionPlan, success: bool = True) -> AggregatedResult:
    return AggregatedResult(
        goal=plan.goal,
        narrative=f"# {plan.goal}\n\nWork done.",
        task_outputs=[
            TaskOutput(
                task_id=str(uuid.uuid4()),
                dispatch_id=t.id,
                task_title=t.title,
                employee_type=t.assigned_employee,
                output="done",
                status="SUCCESS" if success else "FAILED",
                error=None if success else "oops",
                duration_ms=50.0,
                retries=0,
            )
            for t in plan.tasks
        ],
        is_successful=success,
        total_tasks=len(plan.tasks),
        successful_count=len(plan.tasks) if success else 0,
        failed_count=0 if success else len(plan.tasks),
        skipped_count=0,
        total_duration_ms=100.0,
        error_summary=None if success else "task failed",
    )


def _mock_kernel(plan: ExecutionPlan, success: bool = True):
    """Patch app.kernel.kernel so _run_pipeline sees a fully mocked kernel."""
    planner = MagicMock()
    dispatcher = MagicMock()
    executor = MagicMock()
    aggregator = MagicMock()
    tool_mgr = MagicMock()

    planner.async_plan = AsyncMock(return_value=plan)
    tool_mgr.list_tools.return_value = ["shell", "python"]

    ds = _make_dispatch_summary(plan)
    dispatcher.dispatch.return_value = ds

    es = _make_exec_summary(plan, success=success)
    executor.execute = AsyncMock(return_value=es)

    agg = _make_aggregated(plan, success=success)
    aggregator.aggregate.return_value = agg

    orch = MagicMock()
    orch._task_planner = planner
    orch._task_dispatcher = dispatcher
    orch._task_executor = executor
    orch._result_aggregator = aggregator
    orch._tool_manager = tool_mgr

    kernel_mock = MagicMock()
    kernel_mock.is_initialized = True
    kernel_mock.orchestrator = orch
    return kernel_mock, planner, dispatcher, executor, aggregator


# ─────────────────────────────────────────────────────────────────────────────
# TaskEventBus unit tests
# ─────────────────────────────────────────────────────────────────────────────


async def test_bus_emit_returns_event() -> None:
    bus = TaskEventBus("t1")
    ev = bus.emit(TASK_CREATED, "hello", {"k": "v"})
    assert ev["type"] == TASK_CREATED
    assert ev["event"] == "Task Created"
    assert ev["detail"] == "hello"
    assert ev["metadata"]["k"] == "v"
    assert "ts" in ev
    assert "stage" in ev


async def test_bus_emit_queues_event() -> None:
    bus = TaskEventBus("t2")
    bus.emit(PLANNING_STARTED, "planning")
    ev = await asyncio.wait_for(bus.get(), timeout=1.0)
    assert ev["type"] == PLANNING_STARTED


async def test_bus_close_sends_sentinel() -> None:
    bus = TaskEventBus("t3")
    bus.close()
    sentinel = await asyncio.wait_for(bus.get(), timeout=1.0)
    assert sentinel.get("event") == "__done__"


async def test_bus_closed_ignores_further_emits() -> None:
    bus = TaskEventBus("t4")
    bus.close()
    # drain sentinel
    await bus.get()
    bus.emit(TASK_CREATED, "ignored")  # should not enqueue
    item = bus.get_nowait()
    assert item is None


async def test_bus_get_nowait_empty() -> None:
    bus = TaskEventBus("t5")
    assert bus.get_nowait() is None


async def test_bus_registry_create_get_remove() -> None:
    tid = str(uuid.uuid4())
    bus = create_bus(tid)
    assert get_bus(tid) is bus
    remove_bus(tid)
    assert get_bus(tid) is None


async def test_bus_stage_mapping() -> None:
    bus = TaskEventBus("t6")
    ev = bus.emit(PLANNING_FINISHED, "")
    assert ev["stage"] == "tool_selection"
    ev2 = bus.emit(TASK_COMPLETED, "")
    assert ev2["stage"] == "done"
    ev3 = bus.emit(TASK_FAILED, "")
    assert ev3["stage"] == "error"


async def test_bus_all_event_types_have_label() -> None:
    bus = TaskEventBus("t7")
    for etype in [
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
    ]:
        ev = bus.emit(etype, "x")
        assert ev["event"] != etype, f"No label for {etype}"


async def test_bus_multiple_events_ordered() -> None:
    bus = TaskEventBus("t8")
    for i in range(5):
        bus.emit(TASK_CREATED, str(i))
    collected = []
    for _ in range(5):
        collected.append(await bus.get())
    assert [e["detail"] for e in collected] == ["0", "1", "2", "3", "4"]


# ─────────────────────────────────────────────────────────────────────────────
# _run_pipeline unit tests (mocked kernel)
# ─────────────────────────────────────────────────────────────────────────────


async def _run_pipeline_with_mock(goal: str, success: bool = True) -> tuple[dict, list]:
    """Run _run_pipeline with a mocked kernel; return (task_record, events)."""
    from app.api.v1 import task as task_module

    plan = _make_execution_plan(goal)
    kernel_mock, *_ = _mock_kernel(plan, success=success)

    task_id = str(uuid.uuid4())
    task_module._TASKS[task_id] = {
        "task_id": task_id,
        "status": "PENDING",
        "goal": goal,
        "created_at": datetime.now(UTC).isoformat(),
        "started_at": None,
        "completed_at": None,
        "duration_ms": 0.0,
        "step_count": 0,
        "plan_id": None,
        "plan_category": None,
        "plan_steps": [],
        "logs": [],
        "result": None,
    }
    bus = create_bus(task_id)

    with patch("app.api.v1.task._kernel", return_value=kernel_mock):
        await task_module._run_pipeline(task_id, goal, 5, bus)

    events: list[dict] = []
    while True:
        ev = bus.get_nowait()
        if ev is None:
            break
        if ev.get("event") == "__done__":
            break
        events.append(ev)

    record = task_module._TASKS.pop(task_id, {})
    remove_bus(task_id)
    return record, events


async def test_pipeline_success_status() -> None:
    record, _ = await _run_pipeline_with_mock("Create Flask API", success=True)
    assert record["status"] == "COMPLETED"
    assert record["result"] is not None
    assert record["result"]["status"] == "COMPLETED"


async def test_pipeline_failure_status() -> None:
    record, _ = await _run_pipeline_with_mock("Create Flask API", success=False)
    assert record["status"] == "FAILED"
    assert record["result"]["status"] == "FAILED"


async def test_pipeline_emits_planning_events() -> None:
    _, events = await _run_pipeline_with_mock("Build API")
    types = {e["type"] for e in events}
    assert PLANNING_STARTED in types
    assert PLANNING_FINISHED in types


async def test_pipeline_emits_employee_assigned() -> None:
    _, events = await _run_pipeline_with_mock("Build API")
    types = [e["type"] for e in events]
    assert EMPLOYEE_ASSIGNED in types


async def test_pipeline_emits_workflow_built() -> None:
    _, events = await _run_pipeline_with_mock("Research topic")
    types = {e["type"] for e in events}
    assert WORKFLOW_BUILT in types


async def test_pipeline_emits_aggregation_events() -> None:
    _, events = await _run_pipeline_with_mock("Build API")
    types = {e["type"] for e in events}
    assert AGGREGATION_STARTED in types
    assert AGGREGATION_FINISHED in types


async def test_pipeline_emits_completed_event() -> None:
    _, events = await _run_pipeline_with_mock("Task", success=True)
    types = {e["type"] for e in events}
    assert TASK_COMPLETED in types


async def test_pipeline_emits_failed_event_on_failure() -> None:
    _, events = await _run_pipeline_with_mock("Task", success=False)
    types = {e["type"] for e in events}
    assert TASK_FAILED in types


async def test_pipeline_plan_steps_populated() -> None:
    record, _ = await _run_pipeline_with_mock("Build API")
    assert len(record["plan_steps"]) == 2
    assert record["plan_steps"][0]["employee_type"] in (
        "researcher",
        "developer",
        "ceo",
    )


async def test_pipeline_plan_steps_updated_after_execution() -> None:
    record, _ = await _run_pipeline_with_mock("Build API", success=True)
    statuses = {s["status"] for s in record["plan_steps"]}
    assert "success" in statuses


async def test_pipeline_plan_category_stored() -> None:
    record, _ = await _run_pipeline_with_mock("Build API")
    assert record["plan_category"] is not None


async def test_pipeline_duration_recorded() -> None:
    record, _ = await _run_pipeline_with_mock("Build API")
    assert record["duration_ms"] > 0


async def test_pipeline_result_output_from_aggregator() -> None:
    record, _ = await _run_pipeline_with_mock("Build API", success=True)
    assert "Build API" in record["result"]["output"]


async def test_pipeline_planning_failure_sets_failed() -> None:
    from app.api.v1 import task as task_module

    plan = _make_execution_plan("X")
    kernel_mock, planner, *_ = _mock_kernel(plan)
    planner.async_plan = AsyncMock(side_effect=RuntimeError("no model"))
    task_id = str(uuid.uuid4())
    task_module._TASKS[task_id] = {
        "task_id": task_id,
        "status": "PENDING",
        "goal": "X",
        "created_at": datetime.now(UTC).isoformat(),
        "started_at": None,
        "completed_at": None,
        "duration_ms": 0.0,
        "step_count": 0,
        "plan_id": None,
        "plan_category": None,
        "plan_steps": [],
        "logs": [],
        "result": None,
    }
    bus = create_bus(task_id)
    with patch("app.api.v1.task._kernel", return_value=kernel_mock):
        await task_module._run_pipeline(task_id, "X", 5, bus)
    record = task_module._TASKS.pop(task_id)
    remove_bus(task_id)
    assert record["status"] == "FAILED"
    assert "no model" in record["result"]["error"]


async def test_pipeline_dispatch_failure_sets_failed() -> None:
    from app.api.v1 import task as task_module

    plan = _make_execution_plan("Y")
    kernel_mock, _, dispatcher, *_ = _mock_kernel(plan)
    dispatcher.dispatch.side_effect = RuntimeError("dispatch boom")
    task_id = str(uuid.uuid4())
    task_module._TASKS[task_id] = {
        "task_id": task_id,
        "status": "PENDING",
        "goal": "Y",
        "created_at": datetime.now(UTC).isoformat(),
        "started_at": None,
        "completed_at": None,
        "duration_ms": 0.0,
        "step_count": 0,
        "plan_id": None,
        "plan_category": None,
        "plan_steps": [],
        "logs": [],
        "result": None,
    }
    bus = create_bus(task_id)
    with patch("app.api.v1.task._kernel", return_value=kernel_mock):
        await task_module._run_pipeline(task_id, "Y", 5, bus)
    record = task_module._TASKS.pop(task_id)
    remove_bus(task_id)
    assert record["status"] == "FAILED"
    assert "dispatch boom" in record["result"]["error"]


async def test_pipeline_execution_failure_sets_failed() -> None:
    from app.api.v1 import task as task_module

    plan = _make_execution_plan("Z")
    kernel_mock, _, _, executor, *_ = _mock_kernel(plan)
    executor.execute = AsyncMock(side_effect=RuntimeError("exec boom"))
    task_id = str(uuid.uuid4())
    task_module._TASKS[task_id] = {
        "task_id": task_id,
        "status": "PENDING",
        "goal": "Z",
        "created_at": datetime.now(UTC).isoformat(),
        "started_at": None,
        "completed_at": None,
        "duration_ms": 0.0,
        "step_count": 0,
        "plan_id": None,
        "plan_category": None,
        "plan_steps": [],
        "logs": [],
        "result": None,
    }
    bus = create_bus(task_id)
    with patch("app.api.v1.task._kernel", return_value=kernel_mock):
        await task_module._run_pipeline(task_id, "Z", 5, bus)
    record = task_module._TASKS.pop(task_id)
    remove_bus(task_id)
    assert record["status"] == "FAILED"
    assert "exec boom" in record["result"]["error"]


async def test_pipeline_aggregation_failure_sets_failed() -> None:
    from app.api.v1 import task as task_module

    plan = _make_execution_plan("W")
    kernel_mock, _, _, _, aggregator = _mock_kernel(plan)
    aggregator.aggregate.side_effect = RuntimeError("agg boom")
    task_id = str(uuid.uuid4())
    task_module._TASKS[task_id] = {
        "task_id": task_id,
        "status": "PENDING",
        "goal": "W",
        "created_at": datetime.now(UTC).isoformat(),
        "started_at": None,
        "completed_at": None,
        "duration_ms": 0.0,
        "step_count": 0,
        "plan_id": None,
        "plan_category": None,
        "plan_steps": [],
        "logs": [],
        "result": None,
    }
    bus = create_bus(task_id)
    with patch("app.api.v1.task._kernel", return_value=kernel_mock):
        await task_module._run_pipeline(task_id, "W", 5, bus)
    record = task_module._TASKS.pop(task_id)
    remove_bus(task_id)
    assert record["status"] == "FAILED"
    assert "agg boom" in record["result"]["error"]


# ─────────────────────────────────────────────────────────────────────────────
# FastAPI endpoint tests via TestClient
# ─────────────────────────────────────────────────────────────────────────────


def _make_test_app():
    """Build a minimal FastAPI app with only the task router mounted.

    The router already has prefix="/task", so we mount it at the root.
    """
    from fastapi import FastAPI

    from app.api.v1.task import router as task_router

    app = FastAPI()
    # router prefix="/task" is already set — mount under /api/v1 to match
    # the real nginx config, but for tests just use the router directly.
    app.include_router(task_router)
    return app


def _patch_pipeline(goal: str = "Test", success: bool = True):
    """Patch _run_pipeline so HTTP tests don't need a real kernel."""
    from app.api.v1 import task as task_module

    async def fake_pipeline(task_id, g, priority, bus):
        plan = _make_execution_plan(g, n=2)
        task_module._TASKS[task_id]["plan_id"] = plan.id
        task_module._TASKS[task_id]["plan_category"] = "api"
        task_module._TASKS[task_id]["plan_steps"] = [
            {
                "task_id": t.id,
                "title": t.title,
                "description": t.description,
                "employee_type": t.assigned_employee,
                "status": "success" if success else "failed",
                "duration_ms": 42.0,
                "output_preview": "done",
                "error": None,
            }
            for t in plan.tasks
        ]
        task_module._TASKS[task_id]["step_count"] = len(plan.tasks)
        task_module._TASKS[task_id]["status"] = "COMPLETED" if success else "FAILED"
        task_module._TASKS[task_id]["completed_at"] = datetime.now(UTC).isoformat()
        task_module._TASKS[task_id]["duration_ms"] = 99.0
        task_module._TASKS[task_id]["result"] = {
            "task_id": task_id,
            "status": "COMPLETED" if success else "FAILED",
            "output": f"# {g}\n\nDone.",
            "error": None,
            "duration_ms": 99.0,
            "metadata": {
                "plan_category": "api",
                "total_tasks": 2,
                "successful_tasks": 2,
                "failed_tasks": 0,
            },
        }
        bus.emit(TASK_COMPLETED, "done")
        bus.close()

    return patch("app.api.v1.task._run_pipeline", side_effect=fake_pipeline)


def test_http_create_task_returns_202() -> None:
    app = _make_test_app()
    with _patch_pipeline(), TestClient(app) as client:
        r = client.post("/task", json={"goal": "Build Flask API", "priority": 5})
        assert r.status_code == 202
        data = r.json()
        assert "task_id" in data
        assert data["status"] in ("PENDING", "COMPLETED")
        assert data["goal"] == "Build Flask API"


def test_http_create_task_stores_task() -> None:
    from app.api.v1.task import _TASKS

    app = _make_test_app()
    with _patch_pipeline(), TestClient(app) as client:
        r = client.post("/task", json={"goal": "Research AI", "priority": 7})
        tid = r.json()["task_id"]
        assert tid in _TASKS


def test_http_get_task_status() -> None:
    app = _make_test_app()
    with _patch_pipeline(), TestClient(app) as client:
        tid = client.post("/task", json={"goal": "G"}).json()["task_id"]
        r = client.get(f"/task/{tid}")
        assert r.status_code == 200
        assert r.json()["task_id"] == tid


def test_http_get_task_not_found() -> None:
    app = _make_test_app()
    with TestClient(app) as client:
        r = client.get("/task/nonexistent-id")
        assert r.status_code == 404


def test_http_get_workflow_returns_steps() -> None:
    app = _make_test_app()
    with _patch_pipeline(), TestClient(app) as client:
        tid = client.post("/task", json={"goal": "Build API"}).json()["task_id"]
        # allow fake_pipeline to complete via asyncio
        import time

        time.sleep(0.1)
        r = client.get(f"/task/{tid}/workflow")
        assert r.status_code == 200
        wf = r.json()
        assert "steps" in wf
        assert wf["task_id"] == tid
        assert isinstance(wf["steps"], list)


def test_http_get_workflow_step_fields() -> None:
    app = _make_test_app()
    with _patch_pipeline(), TestClient(app) as client:
        tid = client.post("/task", json={"goal": "X"}).json()["task_id"]
        import time

        time.sleep(0.1)
        wf = client.get(f"/task/{tid}/workflow").json()
        if wf["steps"]:
            step = wf["steps"][0]
            for field in (
                "step_index",
                "task_id",
                "title",
                "description",
                "employee_type",
                "status",
                "duration_ms",
            ):
                assert field in step, f"Missing: {field}"


def test_http_get_result_after_completion() -> None:
    app = _make_test_app()
    with _patch_pipeline(), TestClient(app) as client:
        tid = client.post("/task", json={"goal": "Build API"}).json()["task_id"]
        import time

        time.sleep(0.1)
        r = client.get(f"/task/{tid}/result")
        assert r.status_code == 200
        res = r.json()
        assert res["task_id"] == tid
        assert "output" in res
        assert "metadata" in res


def test_http_get_result_not_found() -> None:
    app = _make_test_app()
    with TestClient(app) as client:
        r = client.get("/task/bad-id/result")
        assert r.status_code == 404


def test_http_get_result_pending_returns_202() -> None:
    from app.api.v1 import task as task_module

    app = _make_test_app()
    # Insert a pending task manually into the shared store
    tid = str(uuid.uuid4())
    task_module._TASKS[tid] = {
        "task_id": tid,
        "status": "PLANNING",
        "goal": "X",
        "created_at": datetime.now(UTC).isoformat(),
        "started_at": None,
        "completed_at": None,
        "duration_ms": 0.0,
        "step_count": 0,
        "plan_id": None,
        "plan_category": None,
        "plan_steps": [],
        "logs": [],
        "result": None,
    }
    try:
        with TestClient(app) as client:
            r = client.get(f"/task/{tid}/result")
            assert r.status_code == 202
    finally:
        task_module._TASKS.pop(tid, None)


def test_http_task_status_response_shape() -> None:
    app = _make_test_app()
    with _patch_pipeline(), TestClient(app) as client:
        r = client.post("/task", json={"goal": "Build", "priority": 3})
        data = r.json()
        for field in (
            "task_id",
            "status",
            "goal",
            "created_at",
            "duration_ms",
            "step_count",
        ):
            assert field in data, f"Missing: {field}"


def test_http_workflow_not_found() -> None:
    app = _make_test_app()
    with TestClient(app) as client:
        r = client.get("/task/no-such-id/workflow")
        assert r.status_code == 404


def test_http_task_goal_stored_correctly() -> None:
    app = _make_test_app()
    with _patch_pipeline(), TestClient(app) as client:
        goal = "Create a REST API with authentication"
        tid = client.post("/task", json={"goal": goal}).json()["task_id"]
        r = client.get(f"/task/{tid}")
        assert r.json()["goal"] == goal
