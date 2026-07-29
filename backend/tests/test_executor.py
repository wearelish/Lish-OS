"""Unit tests for Sprint 6 Phase 4 — Task Executor.

Coverage
--------
ExecutionStatus enum — all five values present
ExecutionError — to_dict() shape, defaults
ExecutionResult — is_successful / is_failed / is_skipped, to_dict() shape
ExecutionSummary — counts, is_fully_successful, errors, helpers, to_dict()

TaskExecutor.execute_one()
  - SUCCESS for a task whose employee returns success=True
  - FAILED when task_result.success is False (employee ran, reported failure)
  - SKIPPED when dispatch_result is FAILED/SKIPPED
  - FAILED when EmployeeManager is None
  - FAILED when employee spawn raises
  - retries on exception; succeeds after 1 retry
  - FAILED after max_retries exhausted
  - retry counter captured in result
  - duration_ms populated
  - employee instance torn down after each execution (stop called)

TaskExecutor.execute()
  - all DISPATCHED → all SUCCESS
  - mixed: DISPATCHED + SKIPPED dispatch → SUCCESS + SKIPPED execution
  - counters increment correctly across multiple execute() calls
  - ExecutionSummary.plan_id and plan_goal match DispatchSummary
  - completed_at is set after execute()

TaskExecutor.health()
  - status == "healthy"
  - executed_tasks, successful_tasks, failed_tasks, running_tasks
  - average_execution_time_ms computed correctly

Integration with Planner + Dispatcher
  - plan → dispatch → execute full pipeline succeeds
  - partial failure (one type missing) propagates correctly
"""

from __future__ import annotations

import uuid
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

from app.employees.dispatcher import (
    DispatchResult,
    DispatchStatus,
    DispatchSummary,
)
from app.employees.executor import (
    _ERR_EXECUTION_FAILED,
    _ERR_MAX_RETRIES,
    _ERR_NO_MANAGER,
    _ERR_NOT_DISPATCHED,
    _ERR_SPAWN_FAILED,
    ExecutionError,
    ExecutionResult,
    ExecutionStatus,
    ExecutionSummary,
    TaskExecutor,
)

# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────


def _make_dispatch_result(
    status: DispatchStatus = DispatchStatus.DISPATCHED,
    employee_type: str = "developer",
    title: str = "Do work",
    description: str = "Implement something useful.",
) -> DispatchResult:
    return DispatchResult(
        task_id=str(uuid.uuid4()),
        status=status,
        employee_type=employee_type if status == DispatchStatus.DISPATCHED else None,
        employee_class_name=f"{employee_type.capitalize()}Employee"
        if status == DispatchStatus.DISPATCHED
        else None,
        task_title=title,
        task_description=description,
    )


def _make_dispatch_summary(
    results: list[DispatchResult],
    plan_id: str | None = None,
    goal: str = "Test goal",
) -> DispatchSummary:
    s = DispatchSummary(plan_id=plan_id or str(uuid.uuid4()), plan_goal=goal)
    s.results = results
    return s


def _make_task_result(
    success: bool = True, output: str = "Done!", error: str | None = None
):
    from app.employees.base_employee import TaskResult

    return TaskResult(
        task_id=str(uuid.uuid4()),
        output=output,
        success=success,
        error=error,
        model_used="llama3:8b",
        tokens_used=10,
    )


def _make_manager(
    run_result=None,
    spawn_raises: Exception | None = None,
) -> MagicMock:
    """Return a mock EmployeeManager that yields a fake employee."""
    manager = MagicMock()
    manager._initialized = True

    if spawn_raises is not None:
        manager.start_employee = AsyncMock(side_effect=spawn_raises)
    else:
        employee = MagicMock()
        employee.config = MagicMock()
        employee.config.id = str(uuid.uuid4())
        if run_result is None:
            run_result = _make_task_result()
        employee.run = AsyncMock(return_value=run_result)
        employee.start = AsyncMock()
        manager.start_employee = AsyncMock(return_value=employee)

    manager.stop_employee = AsyncMock()
    return manager


# ─────────────────────────────────────────────────────────────────────────────
# ExecutionStatus
# ─────────────────────────────────────────────────────────────────────────────


def test_execution_status_values() -> None:
    names = {s.name for s in ExecutionStatus}
    for expected in ("PENDING", "RUNNING", "SUCCESS", "FAILED", "SKIPPED"):
        assert expected in names


# ─────────────────────────────────────────────────────────────────────────────
# ExecutionError
# ─────────────────────────────────────────────────────────────────────────────


def test_execution_error_to_dict() -> None:
    e = ExecutionError(
        code="CODE", message="msg", task_id="t-1", attempt=2, metadata={"x": 1}
    )
    d = e.to_dict()
    assert d["code"] == "CODE"
    assert d["message"] == "msg"
    assert d["task_id"] == "t-1"
    assert d["attempt"] == 2
    assert d["metadata"]["x"] == 1


def test_execution_error_defaults() -> None:
    e = ExecutionError(code="X", message="y", task_id="z")
    assert e.attempt == 1
    assert e.metadata == {}


# ─────────────────────────────────────────────────────────────────────────────
# ExecutionResult
# ─────────────────────────────────────────────────────────────────────────────


def _make_execution_result(status: ExecutionStatus) -> ExecutionResult:
    return ExecutionResult(
        task_id=str(uuid.uuid4()),
        dispatch_task_id=str(uuid.uuid4()),
        status=status,
        output="output" if status == ExecutionStatus.SUCCESS else "",
        employee_type="developer",
        employee_id=str(uuid.uuid4()) if status == ExecutionStatus.SUCCESS else None,
        task_title="Title",
        task_description="Description.",
    )


def test_execution_result_is_successful() -> None:
    r = _make_execution_result(ExecutionStatus.SUCCESS)
    assert r.is_successful is True
    assert r.is_failed is False
    assert r.is_skipped is False


def test_execution_result_is_failed() -> None:
    r = _make_execution_result(ExecutionStatus.FAILED)
    assert r.is_failed is True
    assert r.is_successful is False


def test_execution_result_is_skipped() -> None:
    r = _make_execution_result(ExecutionStatus.SKIPPED)
    assert r.is_skipped is True
    assert r.is_successful is False


def test_execution_result_to_dict_shape() -> None:
    r = _make_execution_result(ExecutionStatus.SUCCESS)
    d = r.to_dict()
    for key in (
        "task_id",
        "dispatch_task_id",
        "status",
        "output",
        "employee_type",
        "employee_id",
        "task_title",
        "task_description",
        "duration_ms",
        "retries",
        "error",
        "started_at",
        "completed_at",
        "metadata",
    ):
        assert key in d, f"Missing key: {key}"
    assert d["status"] == "SUCCESS"
    assert d["error"] is None


def test_execution_result_to_dict_with_error() -> None:
    r = _make_execution_result(ExecutionStatus.FAILED)
    r.error = ExecutionError(code="E", message="m", task_id="t")
    d = r.to_dict()
    assert d["error"]["code"] == "E"


# ─────────────────────────────────────────────────────────────────────────────
# ExecutionSummary
# ─────────────────────────────────────────────────────────────────────────────


def _make_exec_summary(results: list[ExecutionResult]) -> ExecutionSummary:
    s = ExecutionSummary(plan_id="p-1", plan_goal="goal")
    s.results = results
    return s


def test_exec_summary_counts() -> None:
    s = _make_exec_summary(
        [
            _make_execution_result(ExecutionStatus.SUCCESS),
            _make_execution_result(ExecutionStatus.FAILED),
            _make_execution_result(ExecutionStatus.SKIPPED),
        ]
    )
    assert s.total_tasks == 3
    assert s.successful_count == 1
    assert s.failed_count == 1
    assert s.skipped_count == 1


def test_exec_summary_is_fully_successful_true() -> None:
    s = _make_exec_summary(
        [
            _make_execution_result(ExecutionStatus.SUCCESS),
            _make_execution_result(ExecutionStatus.SUCCESS),
        ]
    )
    assert s.is_fully_successful is True


def test_exec_summary_is_fully_successful_false_on_failure() -> None:
    s = _make_exec_summary(
        [
            _make_execution_result(ExecutionStatus.SUCCESS),
            _make_execution_result(ExecutionStatus.FAILED),
        ]
    )
    assert s.is_fully_successful is False


def test_exec_summary_is_fully_successful_false_when_empty() -> None:
    s = _make_exec_summary([])
    assert s.is_fully_successful is False


def test_exec_summary_errors_aggregated() -> None:
    r = _make_execution_result(ExecutionStatus.FAILED)
    r.error = ExecutionError(code="E", message="m", task_id="t")
    s = _make_exec_summary([_make_execution_result(ExecutionStatus.SUCCESS), r])
    assert len(s.errors) == 1
    assert s.errors[0].code == "E"


def test_exec_summary_get_result_by_task_id() -> None:
    r = _make_execution_result(ExecutionStatus.SUCCESS)
    s = _make_exec_summary([r])
    found = s.get_result(r.task_id)
    assert found is r


def test_exec_summary_get_result_by_dispatch_task_id() -> None:
    r = _make_execution_result(ExecutionStatus.SUCCESS)
    s = _make_exec_summary([r])
    found = s.get_result(r.dispatch_task_id)
    assert found is r


def test_exec_summary_get_result_not_found() -> None:
    s = _make_exec_summary([])
    assert s.get_result("nonexistent") is None


def test_exec_summary_successful_results_filter() -> None:
    ok = _make_execution_result(ExecutionStatus.SUCCESS)
    fail = _make_execution_result(ExecutionStatus.FAILED)
    s = _make_exec_summary([ok, fail])
    assert s.successful_results() == [ok]
    assert s.failed_results() == [fail]


def test_exec_summary_total_duration() -> None:
    r1 = _make_execution_result(ExecutionStatus.SUCCESS)
    r1.duration_ms = 100.0
    r2 = _make_execution_result(ExecutionStatus.SUCCESS)
    r2.duration_ms = 200.0
    s = _make_exec_summary([r1, r2])
    assert s.total_duration_ms == 300.0


def test_exec_summary_to_dict_shape() -> None:
    s = _make_exec_summary([_make_execution_result(ExecutionStatus.SUCCESS)])
    d = s.to_dict()
    for key in (
        "plan_id",
        "plan_goal",
        "total_tasks",
        "successful_count",
        "failed_count",
        "skipped_count",
        "is_fully_successful",
        "total_duration_ms",
        "errors",
        "results",
        "started_at",
        "completed_at",
    ):
        assert key in d, f"Missing key: {key}"


# ─────────────────────────────────────────────────────────────────────────────
# TaskExecutor.execute_one() — core execution
# ─────────────────────────────────────────────────────────────────────────────


async def test_execute_one_success() -> None:
    mgr = _make_manager(
        run_result=_make_task_result(success=True, output="Great work!")
    )
    executor = TaskExecutor(employee_manager=mgr, max_retries=0, retry_delay=0.0)
    dr = _make_dispatch_result()
    result = await executor.execute_one(dr)
    assert result.status == ExecutionStatus.SUCCESS
    assert result.output == "Great work!"
    assert result.error is None
    assert result.retries == 0


async def test_execute_one_employee_reports_failure() -> None:
    """Employee.run() returned success=False — not an exception, but a logical failure."""
    mgr = _make_manager(run_result=_make_task_result(success=False, error="no runtime"))
    executor = TaskExecutor(employee_manager=mgr, max_retries=0, retry_delay=0.0)
    result = await executor.execute_one(_make_dispatch_result())
    assert result.status == ExecutionStatus.FAILED
    assert result.error is not None
    assert result.error.code == _ERR_EXECUTION_FAILED
    assert "no runtime" in result.error.message


async def test_execute_one_skipped_when_not_dispatched() -> None:
    executor = TaskExecutor(
        employee_manager=MagicMock(), max_retries=0, retry_delay=0.0
    )
    dr = _make_dispatch_result(status=DispatchStatus.FAILED)
    result = await executor.execute_one(dr)
    assert result.status == ExecutionStatus.SKIPPED
    assert result.error.code == _ERR_NOT_DISPATCHED


async def test_execute_one_skipped_for_skipped_dispatch() -> None:
    executor = TaskExecutor(
        employee_manager=MagicMock(), max_retries=0, retry_delay=0.0
    )
    dr = _make_dispatch_result(status=DispatchStatus.SKIPPED)
    result = await executor.execute_one(dr)
    assert result.status == ExecutionStatus.SKIPPED


async def test_execute_one_no_manager_fails() -> None:
    executor = TaskExecutor(employee_manager=None, max_retries=0, retry_delay=0.0)
    result = await executor.execute_one(_make_dispatch_result())
    assert result.status == ExecutionStatus.FAILED
    assert result.error.code == _ERR_NO_MANAGER


async def test_execute_one_spawn_raises_fails() -> None:
    mgr = _make_manager(spawn_raises=RuntimeError("no memory"))
    executor = TaskExecutor(employee_manager=mgr, max_retries=0, retry_delay=0.0)
    result = await executor.execute_one(_make_dispatch_result())
    assert result.status == ExecutionStatus.FAILED
    assert result.error.code == _ERR_SPAWN_FAILED
    assert "no memory" in result.error.message


async def test_execute_one_duration_ms_populated() -> None:
    mgr = _make_manager()
    executor = TaskExecutor(employee_manager=mgr, max_retries=0, retry_delay=0.0)
    result = await executor.execute_one(_make_dispatch_result())
    assert result.duration_ms >= 0.0


async def test_execute_one_employee_id_populated_on_success() -> None:
    mgr = _make_manager()
    executor = TaskExecutor(employee_manager=mgr, max_retries=0, retry_delay=0.0)
    result = await executor.execute_one(_make_dispatch_result())
    assert result.employee_id is not None


async def test_execute_one_stop_called_after_success() -> None:
    mgr = _make_manager()
    executor = TaskExecutor(employee_manager=mgr, max_retries=0, retry_delay=0.0)
    await executor.execute_one(_make_dispatch_result())
    mgr.stop_employee.assert_called_once()


async def test_execute_one_stop_called_after_failure() -> None:
    """stop_employee must be called even when the task fails."""
    mgr = _make_manager(run_result=_make_task_result(success=False, error="err"))
    executor = TaskExecutor(employee_manager=mgr, max_retries=0, retry_delay=0.0)
    await executor.execute_one(_make_dispatch_result())
    mgr.stop_employee.assert_called_once()


# ─────────────────────────────────────────────────────────────────────────────
# TaskExecutor — retry logic
# ─────────────────────────────────────────────────────────────────────────────


async def test_execute_one_retries_on_exception_then_succeeds() -> None:
    """First attempt raises, second attempt succeeds."""
    call_count = 0

    async def flaky_run(instruction: str, **kwargs: object):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise RuntimeError("transient error")
        return _make_task_result(success=True, output="recovered!")

    mgr = MagicMock()
    mgr._initialized = True
    employee = MagicMock()
    employee.config = MagicMock()
    employee.config.id = str(uuid.uuid4())
    employee.run = flaky_run
    employee.start = AsyncMock()
    mgr.start_employee = AsyncMock(return_value=employee)
    mgr.stop_employee = AsyncMock()

    executor = TaskExecutor(employee_manager=mgr, max_retries=1, retry_delay=0.0)
    result = await executor.execute_one(_make_dispatch_result())
    assert result.status == ExecutionStatus.SUCCESS
    assert result.output == "recovered!"
    assert result.retries == 1
    assert call_count == 2


async def test_execute_one_fails_after_max_retries_exhausted() -> None:
    mgr = MagicMock()
    mgr._initialized = True
    employee = MagicMock()
    employee.config = MagicMock()
    employee.config.id = str(uuid.uuid4())
    employee.run = AsyncMock(side_effect=RuntimeError("always fails"))
    employee.start = AsyncMock()
    mgr.start_employee = AsyncMock(return_value=employee)
    mgr.stop_employee = AsyncMock()

    executor = TaskExecutor(employee_manager=mgr, max_retries=2, retry_delay=0.0)
    result = await executor.execute_one(_make_dispatch_result())
    assert result.status == ExecutionStatus.FAILED
    assert result.error.code == _ERR_MAX_RETRIES
    assert result.retries == 2
    assert employee.run.call_count == 3  # initial + 2 retries


async def test_execute_one_zero_retries_fails_immediately() -> None:
    mgr = MagicMock()
    mgr._initialized = True
    employee = MagicMock()
    employee.config = MagicMock()
    employee.config.id = str(uuid.uuid4())
    employee.run = AsyncMock(side_effect=RuntimeError("instant fail"))
    employee.start = AsyncMock()
    mgr.start_employee = AsyncMock(return_value=employee)
    mgr.stop_employee = AsyncMock()

    executor = TaskExecutor(employee_manager=mgr, max_retries=0, retry_delay=0.0)
    result = await executor.execute_one(_make_dispatch_result())
    assert result.status == ExecutionStatus.FAILED
    assert employee.run.call_count == 1


# ─────────────────────────────────────────────────────────────────────────────
# TaskExecutor.execute() — full DispatchSummary
# ─────────────────────────────────────────────────────────────────────────────


async def test_execute_all_dispatched_success() -> None:
    mgr = _make_manager(run_result=_make_task_result(success=True, output="ok"))
    executor = TaskExecutor(employee_manager=mgr, max_retries=0, retry_delay=0.0)

    dr1 = _make_dispatch_result()
    dr2 = _make_dispatch_result(employee_type="researcher")
    summary = _make_dispatch_summary([dr1, dr2])

    result = await executor.execute(summary)
    assert result.is_fully_successful
    assert result.total_tasks == 2
    assert result.successful_count == 2
    assert result.failed_count == 0
    assert result.skipped_count == 0


async def test_execute_mixed_dispatched_and_skipped() -> None:
    mgr = _make_manager(run_result=_make_task_result(success=True))
    executor = TaskExecutor(employee_manager=mgr, max_retries=0, retry_delay=0.0)

    dr_ok = _make_dispatch_result(status=DispatchStatus.DISPATCHED)
    dr_skip = _make_dispatch_result(status=DispatchStatus.FAILED)
    summary = _make_dispatch_summary([dr_ok, dr_skip])

    result = await executor.execute(summary)
    assert result.total_tasks == 2
    assert result.successful_count == 1
    assert result.skipped_count == 1
    assert result.is_fully_successful is False


async def test_execute_plan_id_and_goal_propagated() -> None:
    mgr = _make_manager()
    executor = TaskExecutor(employee_manager=mgr, max_retries=0, retry_delay=0.0)
    plan_id = str(uuid.uuid4())
    summary = _make_dispatch_summary(
        [_make_dispatch_result()], plan_id=plan_id, goal="My test goal"
    )
    result = await executor.execute(summary)
    assert result.plan_id == plan_id
    assert result.plan_goal == "My test goal"


async def test_execute_completed_at_set() -> None:
    mgr = _make_manager()
    executor = TaskExecutor(employee_manager=mgr, max_retries=0, retry_delay=0.0)
    summary = _make_dispatch_summary([_make_dispatch_result()])
    result = await executor.execute(summary)
    assert result.completed_at is not None
    assert isinstance(result.completed_at, datetime)


async def test_execute_empty_summary() -> None:
    executor = TaskExecutor(
        employee_manager=MagicMock(), max_retries=0, retry_delay=0.0
    )
    summary = _make_dispatch_summary([])
    result = await executor.execute(summary)
    assert result.total_tasks == 0
    assert result.is_fully_successful is False


# ─────────────────────────────────────────────────────────────────────────────
# Counters
# ─────────────────────────────────────────────────────────────────────────────


async def test_counters_increment_on_success() -> None:
    mgr = _make_manager(run_result=_make_task_result(success=True))
    executor = TaskExecutor(employee_manager=mgr, max_retries=0, retry_delay=0.0)
    summary = _make_dispatch_summary([_make_dispatch_result()])
    await executor.execute(summary)
    assert executor._executed_tasks == 1
    assert executor._successful_tasks == 1
    assert executor._failed_tasks == 0


async def test_counters_increment_on_failure() -> None:
    mgr = _make_manager(run_result=_make_task_result(success=False, error="err"))
    executor = TaskExecutor(employee_manager=mgr, max_retries=0, retry_delay=0.0)
    summary = _make_dispatch_summary([_make_dispatch_result()])
    await executor.execute(summary)
    assert executor._executed_tasks == 1
    assert executor._successful_tasks == 0
    assert executor._failed_tasks == 1


async def test_counters_accumulate_across_calls() -> None:
    mgr = _make_manager(run_result=_make_task_result(success=True))
    executor = TaskExecutor(employee_manager=mgr, max_retries=0, retry_delay=0.0)
    s1 = _make_dispatch_summary([_make_dispatch_result()])
    s2 = _make_dispatch_summary([_make_dispatch_result(), _make_dispatch_result()])
    await executor.execute(s1)
    await executor.execute(s2)
    assert executor._executed_tasks == 3
    assert executor._successful_tasks == 3


async def test_skipped_dispatch_does_not_increment_executed() -> None:
    executor = TaskExecutor(
        employee_manager=MagicMock(), max_retries=0, retry_delay=0.0
    )
    summary = _make_dispatch_summary(
        [_make_dispatch_result(status=DispatchStatus.SKIPPED)]
    )
    await executor.execute(summary)
    assert executor._executed_tasks == 0


# ─────────────────────────────────────────────────────────────────────────────
# Health
# ─────────────────────────────────────────────────────────────────────────────


async def test_health_status() -> None:
    executor = TaskExecutor()
    h = await executor.health()
    assert h["status"] == "healthy"


async def test_health_keys_present() -> None:
    executor = TaskExecutor()
    h = await executor.health()
    for key in (
        "executed_tasks",
        "successful_tasks",
        "failed_tasks",
        "running_tasks",
        "average_execution_time_ms",
    ):
        assert key in h, f"Missing health key: {key}"


async def test_health_initial_counters_zero() -> None:
    executor = TaskExecutor()
    h = await executor.health()
    assert h["executed_tasks"] == 0
    assert h["successful_tasks"] == 0
    assert h["failed_tasks"] == 0
    assert h["running_tasks"] == 0
    assert h["average_execution_time_ms"] == 0.0


async def test_health_counters_after_execution() -> None:
    mgr = _make_manager(run_result=_make_task_result(success=True))
    executor = TaskExecutor(employee_manager=mgr, max_retries=0, retry_delay=0.0)
    summary = _make_dispatch_summary([_make_dispatch_result(), _make_dispatch_result()])
    await executor.execute(summary)
    h = await executor.health()
    assert h["executed_tasks"] == 2
    assert h["successful_tasks"] == 2
    assert h["failed_tasks"] == 0
    assert h["running_tasks"] == 0


async def test_health_average_time_computed() -> None:
    mgr = _make_manager(run_result=_make_task_result(success=True))
    executor = TaskExecutor(employee_manager=mgr, max_retries=0, retry_delay=0.0)
    summary = _make_dispatch_summary([_make_dispatch_result()])
    await executor.execute(summary)
    h = await executor.health()
    assert h["average_execution_time_ms"] >= 0.0


# ─────────────────────────────────────────────────────────────────────────────
# set_employee_manager()
# ─────────────────────────────────────────────────────────────────────────────


async def test_set_employee_manager_enables_execution() -> None:
    executor = TaskExecutor(employee_manager=None, max_retries=0, retry_delay=0.0)
    # Before injection: fails
    result_before = await executor.execute_one(_make_dispatch_result())
    assert result_before.status == ExecutionStatus.FAILED
    assert result_before.error.code == _ERR_NO_MANAGER

    # After injection: succeeds
    mgr = _make_manager(run_result=_make_task_result(success=True))
    executor.set_employee_manager(mgr)
    result_after = await executor.execute_one(_make_dispatch_result())
    assert result_after.status == ExecutionStatus.SUCCESS


# ─────────────────────────────────────────────────────────────────────────────
# Integration: Planner → Dispatcher → Executor
# ─────────────────────────────────────────────────────────────────────────────


async def test_full_pipeline_research_plan() -> None:
    """plan → dispatch → execute for a research goal (2 tasks)."""
    # Build a minimal registry with stub types
    from app.employees.base_employee import BaseEmployee, TaskContext, TaskResult
    from app.employees.dispatcher import TaskDispatcher
    from app.employees.employee_registry import EmployeeRegistry
    from app.employees.planner import TaskPlanner

    reg = EmployeeRegistry()
    for type_name in ("researcher", "ceo"):
        cls = type(
            f"{type_name.capitalize()}Stub",
            (BaseEmployee,),
            {
                "employee_type": type_name,
                "description": f"{type_name} stub",
                "capabilities": [],
            },
        )

        async def _exec(self: object, ctx: TaskContext) -> TaskResult:
            return TaskResult(
                task_id=ctx.task_id, output=f"{type_name} done", success=True
            )

        cls._execute = _exec  # type: ignore[attr-defined]
        reg.register_type(type_name, cls)

    planner = TaskPlanner(registered_types=set(reg.list_types()))
    dispatcher = TaskDispatcher(registry=reg)

    plan = planner.plan("Research the AI market")
    assert plan.is_valid

    dispatch_summary = dispatcher.dispatch(plan)
    assert dispatch_summary.is_fully_dispatched

    mgr = _make_manager(
        run_result=_make_task_result(success=True, output="research done")
    )
    executor = TaskExecutor(employee_manager=mgr, max_retries=0, retry_delay=0.0)
    exec_summary = await executor.execute(dispatch_summary)

    assert exec_summary.is_fully_successful
    assert exec_summary.total_tasks == 2
    assert exec_summary.successful_count == 2


async def test_pipeline_skipped_dispatch_produces_skipped_execution() -> None:
    """Tasks that failed dispatch become SKIPPED in the execution summary."""
    from app.employees.dispatcher import TaskDispatcher
    from app.employees.employee_registry import EmployeeRegistry
    from app.employees.planner import TaskPlanner

    reg = EmployeeRegistry()  # empty — all tasks will fail dispatch

    planner = TaskPlanner(registered_types=None)  # no type check
    dispatcher = TaskDispatcher(registry=reg)  # empty registry → all FAILED

    plan = planner.plan("Build a website")
    dispatch_summary = dispatcher.dispatch(plan)
    assert dispatch_summary.dispatched_count == 0

    executor = TaskExecutor(
        employee_manager=MagicMock(), max_retries=0, retry_delay=0.0
    )
    exec_summary = await executor.execute(dispatch_summary)

    assert exec_summary.is_fully_successful is False
    assert exec_summary.skipped_count == plan.total_tasks
    assert exec_summary.successful_count == 0
