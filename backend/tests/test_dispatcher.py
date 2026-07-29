"""Unit tests for Sprint 6 Phase 3 — Task Dispatcher.

Coverage
--------
DispatchStatus / DispatchError / DispatchResult / DispatchSummary
  - All enum values present
  - DispatchError to_dict() shape
  - DispatchResult properties (is_dispatched, is_failed)
  - DispatchResult to_dict() shape
  - DispatchSummary derived counts (total, dispatched, failed, skipped)
  - DispatchSummary.is_fully_dispatched logic
  - DispatchSummary.errors aggregation
  - DispatchSummary.get_result() lookup
  - DispatchSummary.dispatched_results / failed_results filtering
  - DispatchSummary.to_dict() shape

TaskDispatcher — dispatch_task()
  - DISPATCHED for valid task with registered employee
  - FAILED when title is empty
  - FAILED when description is empty
  - FAILED when assigned_employee is empty
  - FAILED when employee type is not registered
  - FAILED when registry is None
  - employee_class_name populated on success
  - dependencies copied into result
  - metadata copied into result
  - error code constants correct

TaskDispatcher — dispatch(plan)
  - all tasks DISPATCHED for valid plan with all types registered
  - SKIPPED for all tasks when plan.is_valid is False
  - partial failure when one employee type is missing
  - dispatched_plans / dispatched_tasks / failed_dispatches counters increment
  - multiple plans accumulate counters correctly
  - summary.plan_id and plan_goal match the input plan

TaskDispatcher — health()
  - returns status == "healthy"
  - counters reflected in health output
  - registered_employee_types matches registry

TaskDispatcher — integration with TaskPlanner
  - plan("Build a website") → dispatch → fully dispatched
  - plan("unknown goal")    → dispatch → CEO-only plan fully dispatched

set_registry() / registry injection
  - set_registry() updates the registry
  - dispatch after set_registry uses new types
"""

from __future__ import annotations

import uuid

from app.employees.dispatcher import (
    _ERR_EMPTY_DESCRIPTION,
    _ERR_EMPTY_EMPLOYEE,
    _ERR_EMPTY_TITLE,
    _ERR_INVALID_PLAN,
    _ERR_UNKNOWN_EMPLOYEE,
    DispatchError,
    DispatchResult,
    DispatchStatus,
    DispatchSummary,
    TaskDispatcher,
)
from app.employees.employee_registry import EmployeeRegistry
from app.employees.planner import TaskPlanner
from app.employees.task import EmployeeTask, ExecutionPlan

# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────


def _make_registry(*type_names: str) -> EmployeeRegistry:
    """Return an EmployeeRegistry with minimal stub classes for given type names."""
    from app.employees.base_employee import (
        BaseEmployee,
        TaskContext,
        TaskResult,
    )

    reg = EmployeeRegistry()
    for name in type_names:
        # Build a concrete stub class for each type name
        cls = type(
            f"{name.capitalize()}Stub",
            (BaseEmployee,),
            {
                "employee_type": name,
                "description": f"{name} stub",
                "capabilities": [],
                "_execute": lambda self, ctx: TaskResult(
                    task_id=ctx.task_id, output="stub"
                ),
            },
        )
        # _execute must be a coroutine

        async def _exec(self: object, ctx: TaskContext) -> TaskResult:
            return TaskResult(task_id=ctx.task_id, output="stub")

        cls._execute = _exec  # type: ignore[attr-defined]
        reg.register_type(name, cls)
    return reg


def _make_task(
    employee: str = "developer",
    title: str = "Build something",
    description: str = "Build the thing.",
    deps: list[str] | None = None,
) -> EmployeeTask:
    return EmployeeTask(
        title=title,
        description=description,
        assigned_employee=employee,
        dependencies=deps or [],
    )


def _make_plan(tasks: list[EmployeeTask], valid: bool = True) -> ExecutionPlan:
    plan = ExecutionPlan(goal="Test goal", tasks=tasks)
    plan.is_valid = valid
    if not valid:
        plan.errors = ["Test plan is invalid."]
    return plan


# ─────────────────────────────────────────────────────────────────────────────
# DispatchStatus enum
# ─────────────────────────────────────────────────────────────────────────────


def test_dispatch_status_values() -> None:
    names = {s.name for s in DispatchStatus}
    assert "DISPATCHED" in names
    assert "FAILED" in names
    assert "SKIPPED" in names


# ─────────────────────────────────────────────────────────────────────────────
# DispatchError
# ─────────────────────────────────────────────────────────────────────────────


def test_dispatch_error_to_dict() -> None:
    err = DispatchError(
        code="TEST_CODE",
        message="Something went wrong",
        task_id="t-1",
        metadata={"extra": "data"},
    )
    d = err.to_dict()
    assert d["code"] == "TEST_CODE"
    assert d["message"] == "Something went wrong"
    assert d["task_id"] == "t-1"
    assert d["metadata"]["extra"] == "data"


def test_dispatch_error_default_metadata() -> None:
    err = DispatchError(code="X", message="y", task_id="z")
    assert err.metadata == {}


# ─────────────────────────────────────────────────────────────────────────────
# DispatchResult
# ─────────────────────────────────────────────────────────────────────────────


def _make_dispatch_result(
    status: DispatchStatus = DispatchStatus.DISPATCHED,
) -> DispatchResult:
    return DispatchResult(
        task_id="t-1",
        status=status,
        employee_type="developer" if status == DispatchStatus.DISPATCHED else None,
        employee_class_name="DeveloperEmployee"
        if status == DispatchStatus.DISPATCHED
        else None,
        task_title="Do something",
        task_description="Description here.",
    )


def test_dispatch_result_is_dispatched() -> None:
    r = _make_dispatch_result(DispatchStatus.DISPATCHED)
    assert r.is_dispatched is True
    assert r.is_failed is False


def test_dispatch_result_is_failed() -> None:
    r = _make_dispatch_result(DispatchStatus.FAILED)
    assert r.is_failed is True
    assert r.is_dispatched is False


def test_dispatch_result_is_skipped() -> None:
    r = _make_dispatch_result(DispatchStatus.SKIPPED)
    assert r.is_dispatched is False
    assert r.is_failed is False


def test_dispatch_result_to_dict_shape() -> None:
    r = _make_dispatch_result()
    d = r.to_dict()
    for key in (
        "task_id",
        "status",
        "employee_type",
        "employee_class_name",
        "task_title",
        "task_description",
        "dependencies",
        "error",
        "dispatched_at",
        "metadata",
    ):
        assert key in d, f"Missing key: {key}"
    assert d["status"] == "DISPATCHED"
    assert d["error"] is None
    assert isinstance(d["dependencies"], list)


def test_dispatch_result_to_dict_with_error() -> None:
    r = _make_dispatch_result(DispatchStatus.FAILED)
    r.error = DispatchError(code="E", message="m", task_id="t-1")
    d = r.to_dict()
    assert d["error"] is not None
    assert d["error"]["code"] == "E"


def test_dispatch_result_dependencies_copied() -> None:
    dep_id = str(uuid.uuid4())
    r = DispatchResult(
        task_id="t",
        status=DispatchStatus.DISPATCHED,
        employee_type="ceo",
        employee_class_name="CEO",
        task_title="T",
        task_description="D",
        dependencies=[dep_id],
    )
    assert dep_id in r.dependencies


# ─────────────────────────────────────────────────────────────────────────────
# DispatchSummary
# ─────────────────────────────────────────────────────────────────────────────


def _make_summary(results: list[DispatchResult]) -> DispatchSummary:
    s = DispatchSummary(plan_id="p-1", plan_goal="Test goal")
    s.results = results
    return s


def test_summary_counts() -> None:
    s = _make_summary(
        [
            _make_dispatch_result(DispatchStatus.DISPATCHED),
            _make_dispatch_result(DispatchStatus.FAILED),
            _make_dispatch_result(DispatchStatus.SKIPPED),
        ]
    )
    assert s.total_tasks == 3
    assert s.dispatched_count == 1
    assert s.failed_count == 1
    assert s.skipped_count == 1


def test_summary_is_fully_dispatched_true() -> None:
    s = _make_summary(
        [
            _make_dispatch_result(DispatchStatus.DISPATCHED),
            _make_dispatch_result(DispatchStatus.DISPATCHED),
        ]
    )
    assert s.is_fully_dispatched is True


def test_summary_is_fully_dispatched_false_on_failure() -> None:
    s = _make_summary(
        [
            _make_dispatch_result(DispatchStatus.DISPATCHED),
            _make_dispatch_result(DispatchStatus.FAILED),
        ]
    )
    assert s.is_fully_dispatched is False


def test_summary_is_fully_dispatched_false_when_empty() -> None:
    s = _make_summary([])
    assert s.is_fully_dispatched is False


def test_summary_errors_aggregation() -> None:
    r_failed = _make_dispatch_result(DispatchStatus.FAILED)
    r_failed.error = DispatchError(code="E", message="m", task_id="t-1")
    s = _make_summary([_make_dispatch_result(DispatchStatus.DISPATCHED), r_failed])
    assert len(s.errors) == 1
    assert s.errors[0].code == "E"


def test_summary_get_result_found() -> None:
    r = _make_dispatch_result()
    s = _make_summary([r])
    assert s.get_result("t-1") is r


def test_summary_get_result_not_found() -> None:
    s = _make_summary([])
    assert s.get_result("nonexistent") is None


def test_summary_dispatched_results_filter() -> None:
    d = _make_dispatch_result(DispatchStatus.DISPATCHED)
    f = _make_dispatch_result(DispatchStatus.FAILED)
    s = _make_summary([d, f])
    assert s.dispatched_results() == [d]
    assert s.failed_results() == [f]


def test_summary_to_dict_shape() -> None:
    s = _make_summary([_make_dispatch_result()])
    d = s.to_dict()
    for key in (
        "plan_id",
        "plan_goal",
        "total_tasks",
        "dispatched_count",
        "failed_count",
        "skipped_count",
        "is_fully_dispatched",
        "errors",
        "results",
        "dispatched_at",
    ):
        assert key in d, f"Missing key: {key}"
    assert d["total_tasks"] == 1
    assert d["is_fully_dispatched"] is True


# ─────────────────────────────────────────────────────────────────────────────
# TaskDispatcher — dispatch_task()
# ─────────────────────────────────────────────────────────────────────────────


def test_dispatch_task_success() -> None:
    reg = _make_registry("developer")
    d = TaskDispatcher(registry=reg)
    task = _make_task(employee="developer")
    result = d.dispatch_task(task)
    assert result.status == DispatchStatus.DISPATCHED
    assert result.employee_type == "developer"
    assert result.error is None


def test_dispatch_task_class_name_populated() -> None:
    reg = _make_registry("researcher")
    d = TaskDispatcher(registry=reg)
    task = _make_task(employee="researcher")
    result = d.dispatch_task(task)
    assert result.employee_class_name == "ResearcherStub"


def test_dispatch_task_empty_title_fails() -> None:
    reg = _make_registry("developer")
    d = TaskDispatcher(registry=reg)
    task = _make_task(employee="developer", title="   ")
    result = d.dispatch_task(task)
    assert result.status == DispatchStatus.FAILED
    assert result.error is not None
    assert result.error.code == _ERR_EMPTY_TITLE


def test_dispatch_task_empty_description_fails() -> None:
    reg = _make_registry("developer")
    d = TaskDispatcher(registry=reg)
    task = _make_task(employee="developer", description="  ")
    result = d.dispatch_task(task)
    assert result.status == DispatchStatus.FAILED
    assert result.error.code == _ERR_EMPTY_DESCRIPTION


def test_dispatch_task_empty_employee_fails() -> None:
    reg = _make_registry("developer")
    d = TaskDispatcher(registry=reg)
    task = _make_task(employee="")
    result = d.dispatch_task(task)
    assert result.status == DispatchStatus.FAILED
    assert result.error.code == _ERR_EMPTY_EMPLOYEE


def test_dispatch_task_unregistered_employee_fails() -> None:
    reg = _make_registry("developer")
    d = TaskDispatcher(registry=reg)
    task = _make_task(employee="nonexistent")
    result = d.dispatch_task(task)
    assert result.status == DispatchStatus.FAILED
    assert result.error.code == _ERR_UNKNOWN_EMPLOYEE
    assert "developer" in str(result.error.metadata.get("available_types", []))


def test_dispatch_task_no_registry_fails() -> None:
    d = TaskDispatcher(registry=None)
    task = _make_task(employee="developer")
    result = d.dispatch_task(task)
    assert result.status == DispatchStatus.FAILED
    assert result.error.code == _ERR_UNKNOWN_EMPLOYEE


def test_dispatch_task_dependencies_copied() -> None:
    reg = _make_registry("developer")
    d = TaskDispatcher(registry=reg)
    dep_id = str(uuid.uuid4())
    task = _make_task(employee="developer", deps=[dep_id])
    result = d.dispatch_task(task)
    assert dep_id in result.dependencies


def test_dispatch_task_metadata_copied() -> None:
    reg = _make_registry("ceo")
    d = TaskDispatcher(registry=reg)
    task = _make_task(employee="ceo")
    task.metadata["custom_key"] = "custom_value"
    result = d.dispatch_task(task)
    assert result.metadata.get("custom_key") == "custom_value"


def test_dispatch_task_task_title_and_description_in_result() -> None:
    reg = _make_registry("designer")
    d = TaskDispatcher(registry=reg)
    task = _make_task(
        employee="designer", title="Design UI", description="Design the interface."
    )
    result = d.dispatch_task(task)
    assert result.task_title == "Design UI"
    assert result.task_description == "Design the interface."


# ─────────────────────────────────────────────────────────────────────────────
# TaskDispatcher — dispatch(plan)
# ─────────────────────────────────────────────────────────────────────────────


def test_dispatch_plan_all_success() -> None:
    reg = _make_registry("researcher", "developer", "ceo")
    d = TaskDispatcher(registry=reg)
    tasks = [
        _make_task("researcher"),
        _make_task("developer"),
        _make_task("ceo"),
    ]
    plan = _make_plan(tasks)
    summary = d.dispatch(plan)
    assert summary.is_fully_dispatched
    assert summary.total_tasks == 3
    assert summary.dispatched_count == 3
    assert summary.failed_count == 0


def test_dispatch_plan_invalid_plan_skips_all() -> None:
    reg = _make_registry("developer")
    d = TaskDispatcher(registry=reg)
    tasks = [_make_task("developer"), _make_task("developer")]
    plan = _make_plan(tasks, valid=False)
    summary = d.dispatch(plan)
    assert summary.is_fully_dispatched is False
    assert summary.skipped_count == 2
    assert summary.dispatched_count == 0
    for result in summary.results:
        assert result.status == DispatchStatus.SKIPPED
        assert result.error is not None
        assert result.error.code == _ERR_INVALID_PLAN


def test_dispatch_plan_partial_failure() -> None:
    reg = _make_registry("developer")  # "designer" is missing
    d = TaskDispatcher(registry=reg)
    tasks = [_make_task("developer"), _make_task("designer")]
    plan = _make_plan(tasks)
    summary = d.dispatch(plan)
    assert summary.is_fully_dispatched is False
    assert summary.dispatched_count == 1
    assert summary.failed_count == 1


def test_dispatch_plan_summary_ids_match_plan() -> None:
    reg = _make_registry("ceo")
    d = TaskDispatcher(registry=reg)
    task = _make_task("ceo")
    plan = _make_plan([task])
    summary = d.dispatch(plan)
    assert summary.plan_id == plan.id
    assert summary.plan_goal == plan.goal


def test_dispatch_plan_result_task_ids_match() -> None:
    reg = _make_registry("ceo", "developer")
    d = TaskDispatcher(registry=reg)
    t1 = _make_task("ceo")
    t2 = _make_task("developer")
    plan = _make_plan([t1, t2])
    summary = d.dispatch(plan)
    result_ids = {r.task_id for r in summary.results}
    assert t1.id in result_ids
    assert t2.id in result_ids


# ─────────────────────────────────────────────────────────────────────────────
# Counters
# ─────────────────────────────────────────────────────────────────────────────


def test_counters_increment_on_success() -> None:
    reg = _make_registry("ceo")
    d = TaskDispatcher(registry=reg)
    assert d._dispatched_plans == 0
    assert d._dispatched_tasks == 0
    plan = _make_plan([_make_task("ceo")])
    d.dispatch(plan)
    assert d._dispatched_plans == 1
    assert d._dispatched_tasks == 1
    assert d._failed_dispatches == 0


def test_counters_increment_on_failure() -> None:
    reg = _make_registry("ceo")
    d = TaskDispatcher(registry=reg)
    task = _make_task("nonexistent")
    plan = _make_plan([task])
    d.dispatch(plan)
    assert d._dispatched_plans == 1
    assert d._dispatched_tasks == 0
    assert d._failed_dispatches == 1


def test_counters_accumulate_across_plans() -> None:
    reg = _make_registry("ceo", "developer")
    d = TaskDispatcher(registry=reg)
    d.dispatch(_make_plan([_make_task("ceo")]))
    d.dispatch(_make_plan([_make_task("developer"), _make_task("ceo")]))
    assert d._dispatched_plans == 2
    assert d._dispatched_tasks == 3
    assert d._failed_dispatches == 0


def test_counters_invalid_plan_increments_failed() -> None:
    reg = _make_registry("ceo")
    d = TaskDispatcher(registry=reg)
    plan = _make_plan([_make_task("ceo"), _make_task("ceo")], valid=False)
    d.dispatch(plan)
    assert d._dispatched_plans == 1
    assert d._dispatched_tasks == 0
    assert d._failed_dispatches == 2  # one per skipped task


# ─────────────────────────────────────────────────────────────────────────────
# Health
# ─────────────────────────────────────────────────────────────────────────────


async def test_health_status() -> None:
    d = TaskDispatcher()
    h = await d.health()
    assert h["status"] == "healthy"


async def test_health_counters_reflected() -> None:
    reg = _make_registry("ceo")
    d = TaskDispatcher(registry=reg)
    d.dispatch(_make_plan([_make_task("ceo")]))
    h = await d.health()
    assert h["dispatched_plans"] == 1
    assert h["dispatched_tasks"] == 1
    assert h["failed_dispatches"] == 0


async def test_health_registered_employee_types() -> None:
    reg = _make_registry("ceo", "developer", "designer")
    d = TaskDispatcher(registry=reg)
    h = await d.health()
    types = h["registered_employee_types"]
    assert "ceo" in types
    assert "developer" in types
    assert "designer" in types


async def test_health_empty_when_no_registry() -> None:
    d = TaskDispatcher(registry=None)
    h = await d.health()
    assert h["registered_employee_types"] == []


# ─────────────────────────────────────────────────────────────────────────────
# set_registry()
# ─────────────────────────────────────────────────────────────────────────────


def test_set_registry_updates_dispatcher() -> None:
    d = TaskDispatcher(registry=None)
    task = _make_task("developer")
    # Before: fails (no registry)
    result_before = d.dispatch_task(task)
    assert result_before.status == DispatchStatus.FAILED

    # After: inject registry
    reg = _make_registry("developer")
    d.set_registry(reg)
    task2 = _make_task("developer")
    result_after = d.dispatch_task(task2)
    assert result_after.status == DispatchStatus.DISPATCHED


def test_set_registry_new_types_available() -> None:
    reg1 = _make_registry("ceo")
    d = TaskDispatcher(registry=reg1)

    # Before update: "researcher" not available
    result = d.dispatch_task(_make_task("researcher"))
    assert result.status == DispatchStatus.FAILED

    # After update: both types available
    reg2 = _make_registry("ceo", "researcher")
    d.set_registry(reg2)
    result2 = d.dispatch_task(_make_task("researcher"))
    assert result2.status == DispatchStatus.DISPATCHED


# ─────────────────────────────────────────────────────────────────────────────
# Integration with TaskPlanner
# ─────────────────────────────────────────────────────────────────────────────


def test_planner_to_dispatcher_website_plan() -> None:
    """Full pipeline: plan a website → dispatch → fully dispatched."""
    reg = _make_registry("researcher", "designer", "developer", "marketing", "ceo")
    planner = TaskPlanner(registered_types=set(reg.list_types()))
    dispatcher = TaskDispatcher(registry=reg)

    plan = planner.plan("Build a website")
    assert plan.is_valid

    summary = dispatcher.dispatch(plan)
    assert summary.is_fully_dispatched, f"Dispatch errors: {summary.errors}"
    assert summary.total_tasks == 5
    assert summary.dispatched_count == 5

    # Results are in plan order
    employees = [r.employee_type for r in summary.dispatched_results()]
    assert employees == ["researcher", "designer", "developer", "marketing", "ceo"]


def test_planner_to_dispatcher_unknown_goal() -> None:
    """CEO-only plan for an unknown goal dispatches correctly."""
    reg = _make_registry("ceo")
    planner = TaskPlanner(registered_types=set(reg.list_types()))
    dispatcher = TaskDispatcher(registry=reg)

    plan = planner.plan("Something completely unknown")
    summary = dispatcher.dispatch(plan)
    assert summary.is_fully_dispatched
    assert summary.total_tasks == 1
    assert summary.results[0].employee_type == "ceo"


def test_planner_to_dispatcher_api_plan() -> None:
    reg = _make_registry("researcher", "developer", "ceo")
    planner = TaskPlanner(registered_types=set(reg.list_types()))
    dispatcher = TaskDispatcher(registry=reg)
    plan = planner.plan("Create a REST API")
    summary = dispatcher.dispatch(plan)
    assert summary.is_fully_dispatched
    employees = [r.employee_type for r in summary.dispatched_results()]
    assert employees == ["researcher", "developer", "ceo"]


def test_planner_to_dispatcher_missing_type_causes_failure() -> None:
    """If a required type is not in the registry, dispatch fails for that task."""
    # Only register ceo and researcher — designer/developer/marketing missing
    reg = _make_registry("ceo", "researcher")
    planner = TaskPlanner(registered_types=None)  # no validation at plan time
    dispatcher = TaskDispatcher(registry=reg)

    plan = planner.plan("Build a website")  # needs 5 types
    summary = dispatcher.dispatch(plan)
    assert not summary.is_fully_dispatched
    assert summary.failed_count > 0


def test_dispatch_result_order_matches_plan_task_order() -> None:
    """DispatchResult order must mirror the ExecutionPlan.tasks order."""
    reg = _make_registry("researcher", "developer", "ceo")
    dispatcher = TaskDispatcher(registry=reg)
    planner = TaskPlanner(registered_types=set(reg.list_types()))
    plan = planner.plan("Create an API")
    summary = dispatcher.dispatch(plan)
    for i, (task, result) in enumerate(zip(plan.tasks, summary.results)):
        assert task.id == result.task_id, f"Mismatch at index {i}"


def test_dispatch_summary_errors_list_for_failed_plan() -> None:
    """errors property returns all DispatchError objects for a failed plan."""
    reg = _make_registry("ceo")  # missing developer
    dispatcher = TaskDispatcher(registry=reg)
    tasks = [_make_task("ceo"), _make_task("developer")]
    plan = _make_plan(tasks)
    summary = dispatcher.dispatch(plan)
    assert len(summary.errors) == 1
    assert summary.errors[0].code == _ERR_UNKNOWN_EMPLOYEE
