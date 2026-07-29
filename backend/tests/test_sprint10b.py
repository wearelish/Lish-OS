"""Sprint 10B tests — Workflow Planning and Execution."""

from __future__ import annotations

import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock

from app.employees.aggregator import ResultAggregator, TaskOutput
from app.tools.base_tool import ToolExecutionResult
from app.tools.tool_capability import EstimatedCost, EstimatedSpeed, ToolCapability
from app.tools.tool_ranking import RankedCandidate, ToolRanking
from app.workflows import (
    RetryPolicy,
    StepStatus,
    WorkflowBuilder,
    WorkflowExecutor,
    WorkflowPlan,
    WorkflowResult,
    WorkflowStep,
)

# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────


def _cap(name: str, priority: int = 5, cost: str = "low") -> ToolCapability:
    return ToolCapability(
        name=name,
        description=f"{name} tool",
        capabilities=[name],
        keywords=[name, "task"],
        priority=priority,
        estimated_cost=EstimatedCost(cost),
        estimated_speed=EstimatedSpeed.FAST,
    )


def _candidate(name: str, score: float = 0.5, priority: int = 5) -> RankedCandidate:
    return RankedCandidate(
        tool_name=name,
        capability=_cap(name, priority=priority),
        score=score,
        confidence=score,
        matched_keywords=[name],
        matched_capabilities=[],
        reason=f"Matched {name}",
    )


def _mock_manager(
    tool_name: str = "shell",
    success: bool = True,
    output: str = "ok",
    error: str | None = None,
) -> MagicMock:
    mgr = MagicMock()
    er = ToolExecutionResult(
        tool_name=tool_name,
        employee_type=None,
        success=success,
        output=output if success else "",
        error=error,
        execution_time_ms=5.0,
    )
    mgr.execute_tool = AsyncMock(return_value=er)
    return mgr


def _make_task_output(title: str = "T", status: str = "SUCCESS") -> TaskOutput:
    return TaskOutput(
        task_id=str(uuid.uuid4()),
        dispatch_id=str(uuid.uuid4()),
        task_title=title,
        employee_type="worker",
        output="done",
        status=status,
        error=None,
        duration_ms=50.0,
        retries=0,
    )


# ─────────────────────────────────────────────────────────────────────────────
# RetryPolicy
# ─────────────────────────────────────────────────────────────────────────────


def test_retry_policy_defaults() -> None:
    p = RetryPolicy()
    assert p.max_attempts == 1
    assert p.retry_on_failure is True
    assert p.effective_max_attempts == 1


def test_retry_policy_retry_on_failure_false_clamps_to_one() -> None:
    p = RetryPolicy(max_attempts=5, retry_on_failure=False)
    assert p.effective_max_attempts == 1


def test_retry_policy_to_dict() -> None:
    p = RetryPolicy(max_attempts=3, retry_delay_s=2.0, retry_on_failure=True)
    d = p.to_dict()
    assert d["max_attempts"] == 3
    assert d["retry_delay_s"] == 2.0
    assert d["retry_on_failure"] is True


# ─────────────────────────────────────────────────────────────────────────────
# WorkflowStep
# ─────────────────────────────────────────────────────────────────────────────


def test_step_initial_state() -> None:
    s = WorkflowStep(tool_name="shell", reason="test")
    assert s.status == StepStatus.PENDING
    assert s.attempts == 0
    assert not s.is_done
    assert not s.is_successful


def test_step_mark_running_increments_attempts() -> None:
    s = WorkflowStep(tool_name="shell", reason="r")
    s.mark_running()
    assert s.status == StepStatus.RUNNING
    assert s.attempts == 1
    assert s.started_at is not None


def test_step_mark_completed() -> None:
    s = WorkflowStep(tool_name="shell", reason="r")
    s.mark_running()
    s.mark_completed("output", 42.0)
    assert s.status == StepStatus.COMPLETED
    assert s.is_successful
    assert s.output == "output"
    assert s.duration_ms == 42.0
    assert s.completed_at is not None


def test_step_mark_failed() -> None:
    s = WorkflowStep(tool_name="shell", reason="r")
    s.mark_running()
    s.mark_failed("boom", 10.0)
    assert s.status == StepStatus.FAILED
    assert s.error == "boom"
    assert not s.is_successful


def test_step_mark_skipped() -> None:
    s = WorkflowStep(tool_name="shell", reason="r")
    s.mark_skipped("dep failed")
    assert s.status == StepStatus.SKIPPED
    assert s.is_done


def test_step_mark_cancelled() -> None:
    s = WorkflowStep(tool_name="shell", reason="r")
    s.mark_cancelled()
    assert s.status == StepStatus.CANCELLED
    assert s.is_done


def test_step_can_retry_true() -> None:
    s = WorkflowStep(
        tool_name="shell",
        reason="r",
        retry_policy=RetryPolicy(max_attempts=3, retry_on_failure=True),
    )
    s.mark_running()
    s.mark_failed("err", 1.0)
    assert s.can_retry is True


def test_step_can_retry_false_max_exhausted() -> None:
    s = WorkflowStep(
        tool_name="shell",
        reason="r",
        retry_policy=RetryPolicy(max_attempts=1, retry_on_failure=True),
    )
    s.mark_running()
    s.mark_failed("err", 1.0)
    assert s.can_retry is False


def test_step_to_dict_shape() -> None:
    s = WorkflowStep(tool_name="shell", reason="r", parameters={"cmd": "ls"})
    d = s.to_dict()
    for key in (
        "step_id",
        "tool_name",
        "reason",
        "parameters",
        "dependencies",
        "retry_policy",
        "status",
        "attempts",
        "output",
        "error",
        "duration_ms",
        "metadata",
    ):
        assert key in d, f"Missing: {key}"
    assert d["status"] == "PENDING"


# ─────────────────────────────────────────────────────────────────────────────
# WorkflowPlan
# ─────────────────────────────────────────────────────────────────────────────


def _make_plan(*tool_names: str) -> WorkflowPlan:
    steps = []
    prev: str | None = None
    for name in tool_names:
        s = WorkflowStep(
            tool_name=name, reason=name, dependencies=[prev] if prev else []
        )
        steps.append(s)
        prev = s.step_id
    return WorkflowPlan(task="test task", steps=steps)


def test_plan_total_steps() -> None:
    p = _make_plan("shell", "python")
    assert p.total_steps == 2


def test_plan_completed_count() -> None:
    p = _make_plan("shell", "python")
    p.steps[0].mark_running()
    p.steps[0].mark_completed("ok", 1.0)
    assert p.completed_steps == 1


def test_plan_failed_count() -> None:
    p = _make_plan("shell")
    p.steps[0].mark_running()
    p.steps[0].mark_failed("err", 1.0)
    assert p.failed_steps == 1


def test_plan_is_complete_false_when_pending() -> None:
    p = _make_plan("shell")
    assert not p.is_complete


def test_plan_is_complete_true_when_all_done() -> None:
    p = _make_plan("shell")
    p.steps[0].mark_running()
    p.steps[0].mark_completed("ok", 1.0)
    assert p.is_complete


def test_plan_is_successful_false_when_failed() -> None:
    p = _make_plan("shell")
    p.steps[0].mark_running()
    p.steps[0].mark_failed("err", 1.0)
    assert not p.is_successful


def test_plan_ready_steps_no_deps() -> None:
    p = _make_plan("shell", "python")
    # No completed IDs — only first step (no deps) is ready
    ready = p.ready_steps()
    assert len(ready) == 1
    assert ready[0].tool_name == "shell"


def test_plan_ready_steps_after_first_completes() -> None:
    p = _make_plan("shell", "python")
    p.steps[0].mark_running()
    p.steps[0].mark_completed("ok", 1.0)
    ready = p.ready_steps({p.steps[0].step_id})
    assert any(s.tool_name == "python" for s in ready)


def test_plan_get_step() -> None:
    p = _make_plan("shell")
    sid = p.steps[0].step_id
    assert p.get_step(sid) is p.steps[0]
    assert p.get_step("nope") is None


def test_plan_dependency_graph() -> None:
    p = _make_plan("shell", "python")
    graph = p.dependency_graph()
    assert p.steps[0].step_id in graph
    assert p.steps[1].step_id in graph
    assert p.steps[0].step_id in graph[p.steps[1].step_id]


def test_plan_tool_usage_summary() -> None:
    p = _make_plan("shell", "shell", "python")
    usage = p.tool_usage_summary()
    assert usage["shell"] == 2
    assert usage["python"] == 1


def test_plan_total_duration_ms() -> None:
    p = _make_plan("shell", "python")
    p.steps[0].duration_ms = 10.0
    p.steps[1].duration_ms = 20.0
    assert p.total_duration_ms == 30.0


def test_plan_to_dict_shape() -> None:
    p = _make_plan("shell")
    d = p.to_dict()
    for key in (
        "plan_id",
        "task",
        "total_steps",
        "completed_steps",
        "failed_steps",
        "is_complete",
        "is_successful",
        "total_duration_ms",
        "tool_usage",
        "dependency_graph",
        "metadata",
        "created_at",
        "steps",
    ):
        assert key in d, f"Missing: {key}"


# ─────────────────────────────────────────────────────────────────────────────
# WorkflowBuilder
# ─────────────────────────────────────────────────────────────────────────────


def test_builder_empty_candidates_returns_empty_plan() -> None:
    b = WorkflowBuilder()
    plan = b.build("task", [])
    assert plan.total_steps == 0


def test_builder_single_candidate_single_step() -> None:
    b = WorkflowBuilder()
    plan = b.build("task", [_candidate("shell")])
    assert plan.total_steps == 1
    assert plan.steps[0].tool_name == "shell"
    assert plan.steps[0].dependencies == []


def test_builder_linear_mode_creates_chain() -> None:
    b = WorkflowBuilder(parallel_waves=False)
    plan = b.build("task", [_candidate("shell"), _candidate("python")])
    assert plan.total_steps == 2
    # second step depends on first
    assert plan.steps[0].step_id in plan.steps[1].dependencies


def test_builder_wave_mode_same_priority_no_intra_deps() -> None:
    b = WorkflowBuilder(parallel_waves=True)
    # Both candidates have same priority → same wave → no deps between them
    plan = b.build(
        "task", [_candidate("shell", priority=5), _candidate("python", priority=5)]
    )
    assert plan.total_steps == 2
    # Neither step should depend on the other
    s0, s1 = plan.steps[0], plan.steps[1]
    assert s1.step_id not in s0.dependencies
    assert s0.step_id not in s1.dependencies


def test_builder_wave_mode_different_priorities_creates_waves() -> None:
    b = WorkflowBuilder(parallel_waves=True)
    plan = b.build(
        "task", [_candidate("shell", priority=8), _candidate("python", priority=3)]
    )
    assert plan.total_steps == 2
    # High-priority step first; low-priority depends on it
    high = next(s for s in plan.steps if s.tool_name == "shell")
    low = next(s for s in plan.steps if s.tool_name == "python")
    assert high.step_id in low.dependencies


def test_builder_step_metadata_contains_score() -> None:
    b = WorkflowBuilder()
    plan = b.build("task", [_candidate("shell", score=0.75)])
    assert "score" in plan.steps[0].metadata
    assert plan.steps[0].metadata["score"] == 0.75


def test_builder_step_params_forwarded() -> None:
    b = WorkflowBuilder()
    plan = b.build(
        "task", [_candidate("shell")], step_params={"shell": {"command": "ls"}}
    )
    assert plan.steps[0].parameters["command"] == "ls"


def test_builder_custom_retry_policy_applied() -> None:
    b = WorkflowBuilder()
    policy = RetryPolicy(max_attempts=3)
    plan = b.build("task", [_candidate("shell")], step_policies={"shell": policy})
    assert plan.steps[0].retry_policy.max_attempts == 3


def test_builder_default_retry_policy_applied() -> None:
    b = WorkflowBuilder(default_retry_policy=RetryPolicy(max_attempts=2))
    plan = b.build("task", [_candidate("shell")])
    assert plan.steps[0].retry_policy.max_attempts == 2


def test_builder_plan_task_stored() -> None:
    b = WorkflowBuilder()
    plan = b.build("my important task", [_candidate("shell")])
    assert plan.task == "my important task"


def test_builder_deterministic_same_inputs_same_plan() -> None:
    b = WorkflowBuilder(parallel_waves=False)
    cands = [_candidate("b", score=0.6), _candidate("a", score=0.6)]
    p1 = [s.tool_name for s in b.build("task", cands).steps]
    p2 = [s.tool_name for s in b.build("task", cands).steps]
    assert p1 == p2


def test_builder_multi_step_reason_stored() -> None:
    b = WorkflowBuilder()
    c = _candidate("shell")
    c.reason = "Matched keywords: shell."
    plan = b.build("task", [c])
    assert "shell" in plan.steps[0].reason


# ─────────────────────────────────────────────────────────────────────────────
# WorkflowExecutor
# ─────────────────────────────────────────────────────────────────────────────


async def test_executor_single_step_success() -> None:
    mgr = _mock_manager("shell", output="done")
    ex = WorkflowExecutor(tool_manager=mgr)
    plan = WorkflowPlan(task="t", steps=[WorkflowStep(tool_name="shell", reason="r")])
    result = await ex.execute(plan)
    assert result.is_successful
    assert result.completed_steps == 1
    assert result.failed_steps == 0


async def test_executor_single_step_tool_failure() -> None:
    mgr = _mock_manager("shell", success=False, error="cmd failed")
    ex = WorkflowExecutor(tool_manager=mgr)
    plan = WorkflowPlan(task="t", steps=[WorkflowStep(tool_name="shell", reason="r")])
    result = await ex.execute(plan)
    assert not result.is_successful
    assert result.failed_steps == 1
    assert "cmd failed" in (result.error_summary or "")


async def test_executor_multi_step_success() -> None:
    mgr = MagicMock()
    mgr.execute_tool = AsyncMock(
        side_effect=[
            ToolExecutionResult("shell", None, True, "ok1", None, 5.0),
            ToolExecutionResult("python", None, True, "ok2", None, 5.0),
        ]
    )
    b = WorkflowBuilder(parallel_waves=False)
    plan = b.build("t", [_candidate("shell"), _candidate("python")])
    result = await WorkflowExecutor(tool_manager=mgr).execute(plan)
    assert result.is_successful
    assert result.completed_steps == 2


async def test_executor_dependency_ordering() -> None:
    call_order: list[str] = []

    async def fake_exec(name: str, *a: Any, **kw: Any):
        call_order.append(name)
        return ToolExecutionResult(name, None, True, "ok", None, 1.0)

    mgr = MagicMock()
    mgr.execute_tool = AsyncMock(side_effect=fake_exec)
    b = WorkflowBuilder(parallel_waves=False)
    plan = b.build("t", [_candidate("shell"), _candidate("python")])
    await WorkflowExecutor(tool_manager=mgr).execute(plan)
    assert call_order == ["shell", "python"]


async def test_executor_dep_failure_skips_dependent_on_skip_flag() -> None:
    mgr = MagicMock()
    mgr.execute_tool = AsyncMock(
        return_value=ToolExecutionResult("shell", None, False, "", "fail", 1.0)
    )
    s1 = WorkflowStep(tool_name="shell", reason="r1")
    s2 = WorkflowStep(
        tool_name="python",
        reason="r2",
        dependencies=[s1.step_id],
        skip_on_dep_failure=True,
    )
    plan = WorkflowPlan(task="t", steps=[s1, s2])
    result = await WorkflowExecutor(tool_manager=mgr).execute(plan)
    assert result.failed_steps == 1
    assert result.skipped_steps == 1


async def test_executor_dep_failure_fails_dependent_by_default() -> None:
    mgr = MagicMock()
    mgr.execute_tool = AsyncMock(
        return_value=ToolExecutionResult("shell", None, False, "", "fail", 1.0)
    )
    s1 = WorkflowStep(tool_name="shell", reason="r1")
    s2 = WorkflowStep(
        tool_name="python",
        reason="r2",
        dependencies=[s1.step_id],
        skip_on_dep_failure=False,
    )
    plan = WorkflowPlan(task="t", steps=[s1, s2])
    result = await WorkflowExecutor(tool_manager=mgr).execute(plan)
    assert result.failed_steps == 2
    assert result.skipped_steps == 0


async def test_executor_retry_succeeds_on_second_attempt() -> None:
    call_count = 0

    async def flaky(name, *a, **kw):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return ToolExecutionResult(name, None, False, "", "transient", 1.0)
        return ToolExecutionResult(name, None, True, "recovered", None, 1.0)

    mgr = MagicMock()
    mgr.execute_tool = AsyncMock(side_effect=flaky)
    policy = RetryPolicy(max_attempts=2, retry_delay_s=0.0)
    step = WorkflowStep(tool_name="shell", reason="r", retry_policy=policy)
    plan = WorkflowPlan(task="t", steps=[step])
    result = await WorkflowExecutor(tool_manager=mgr).execute(plan)
    assert result.is_successful
    assert call_count == 2


async def test_executor_retry_exhausted_marks_failed() -> None:
    mgr = MagicMock()
    mgr.execute_tool = AsyncMock(
        return_value=ToolExecutionResult("shell", None, False, "", "always fails", 1.0)
    )
    policy = RetryPolicy(max_attempts=2, retry_delay_s=0.0)
    step = WorkflowStep(tool_name="shell", reason="r", retry_policy=policy)
    plan = WorkflowPlan(task="t", steps=[step])
    result = await WorkflowExecutor(tool_manager=mgr).execute(plan)
    assert not result.is_successful
    assert result.failed_steps == 1
    assert mgr.execute_tool.call_count == 2


async def test_executor_no_manager_fails_all_steps() -> None:
    ex = WorkflowExecutor(tool_manager=None)
    plan = WorkflowPlan(task="t", steps=[WorkflowStep(tool_name="shell", reason="r")])
    result = await ex.execute(plan)
    assert result.failed_steps == 1
    assert "ToolManager" in (result.error_summary or "")


async def test_executor_condition_skip() -> None:
    mgr = _mock_manager()
    step = WorkflowStep(tool_name="shell", reason="r", condition="run_shell")
    plan = WorkflowPlan(task="t", steps=[step])
    result = await WorkflowExecutor(tool_manager=mgr).execute(
        plan, context={"run_shell": False}
    )
    assert result.skipped_steps == 1


async def test_executor_condition_met_runs_step() -> None:
    mgr = _mock_manager(output="ok")
    step = WorkflowStep(tool_name="shell", reason="r", condition="run_shell")
    plan = WorkflowPlan(task="t", steps=[step])
    result = await WorkflowExecutor(tool_manager=mgr).execute(
        plan, context={"run_shell": True}
    )
    assert result.completed_steps == 1


async def test_executor_result_to_dict_shape() -> None:
    mgr = _mock_manager(output="ok")
    plan = WorkflowPlan(task="t", steps=[WorkflowStep(tool_name="shell", reason="r")])
    result = await WorkflowExecutor(tool_manager=mgr).execute(plan)
    d = result.to_dict()
    for key in (
        "plan_id",
        "task",
        "is_successful",
        "total_steps",
        "completed_steps",
        "failed_steps",
        "skipped_steps",
        "total_duration_ms",
        "tool_usage",
        "error_summary",
        "metadata",
        "executed_at",
        "steps",
    ):
        assert key in d, f"Missing: {key}"


async def test_executor_health() -> None:
    ex = WorkflowExecutor(tool_manager=_mock_manager())
    h = await ex.health()
    assert h["status"] == "healthy"
    assert "total_executed" in h
    assert h["tool_manager_available"] is True


async def test_executor_employee_type_forwarded() -> None:
    mgr = _mock_manager()
    step = WorkflowStep(tool_name="shell", reason="r")
    plan = WorkflowPlan(task="t", steps=[step])
    await WorkflowExecutor(tool_manager=mgr, employee_type="developer").execute(plan)
    _, kwargs = mgr.execute_tool.call_args
    assert kwargs.get("employee_type") == "developer"


# ─────────────────────────────────────────────────────────────────────────────
# Aggregator workflow extension
# ─────────────────────────────────────────────────────────────────────────────


def _make_workflow_result(
    success: bool = True,
    n_completed: int = 1,
    n_failed: int = 0,
) -> WorkflowResult:
    steps: list[WorkflowStep] = []
    for i in range(n_completed):
        s = WorkflowStep(tool_name="shell", reason="r")
        s.mark_running()
        s.mark_completed("ok", 10.0)
        steps.append(s)
    for i in range(n_failed):
        s = WorkflowStep(tool_name="python", reason="r")
        s.mark_running()
        s.mark_failed("err", 5.0)
        steps.append(s)
    plan = WorkflowPlan(task="t", steps=steps)
    return WorkflowResult(
        plan_id=str(uuid.uuid4()),
        task="t",
        is_successful=success and n_failed == 0,
        total_steps=len(steps),
        completed_steps=n_completed,
        failed_steps=n_failed,
        skipped_steps=0,
        total_duration_ms=50.0,
        steps=steps,
        tool_usage={"shell": n_completed, "python": n_failed}
        if n_failed
        else {"shell": n_completed},
        error_summary="python: err" if n_failed else None,
    )


def _make_mock_exec_summary(n: int = 1) -> MagicMock:
    m = MagicMock()
    m.plan_id = str(uuid.uuid4())
    m.plan_goal = ""
    m.is_fully_successful = True
    m.total_tasks = n
    m.successful_count = n
    m.failed_count = 0
    m.skipped_count = 0
    m.total_duration_ms = 50.0
    r = MagicMock()
    r.task_id = str(uuid.uuid4())
    r.dispatch_task_id = str(uuid.uuid4())
    r.task_title = "T"
    r.employee_type = "worker"
    r.output = "done"
    r.status.name = "SUCCESS"
    r.error = None
    r.duration_ms = 50.0
    r.retries = 0
    r.metadata = {}
    m.results = [r] * n
    return m


def test_aggregator_aggregate_with_workflow_success() -> None:
    agg = ResultAggregator()
    es = _make_mock_exec_summary(1)
    wr = _make_workflow_result(success=True, n_completed=2)
    result = agg.aggregate_with_workflow(es, wr, plan_goal="test")
    assert "workflow" in result.metadata
    wf = result.metadata["workflow"]
    assert wf["is_successful"] is True
    assert wf["total_steps"] == 2
    assert wf["completed_steps"] == 2
    assert wf["failed_steps"] == 0


def test_aggregator_aggregate_with_workflow_failure() -> None:
    agg = ResultAggregator()
    es = _make_mock_exec_summary(1)
    wr = _make_workflow_result(success=False, n_completed=1, n_failed=1)
    result = agg.aggregate_with_workflow(es, wr)
    wf = result.metadata["workflow"]
    assert wf["is_successful"] is False
    assert wf["failed_steps"] == 1
    assert wf["error_summary"] is not None


def test_aggregator_workflow_metadata_per_step() -> None:
    agg = ResultAggregator()
    es = _make_mock_exec_summary()
    wr = _make_workflow_result(n_completed=1)
    result = agg.aggregate_with_workflow(es, wr)
    per_step = result.metadata["workflow"]["per_step"]
    assert len(per_step) == 1
    assert "tool_name" in per_step[0]
    assert "status" in per_step[0]
    assert "duration_ms" in per_step[0]


def test_aggregator_base_format_preserved() -> None:
    """aggregate_with_workflow must not break the base AggregatedResult shape."""
    agg = ResultAggregator()
    es = _make_mock_exec_summary()
    wr = _make_workflow_result()
    result = agg.aggregate_with_workflow(es, wr, plan_goal="goal")
    assert result.goal == "goal"
    assert isinstance(result.narrative, str)
    assert result.total_tasks == 1
    assert result.successful_count == 1


def test_aggregator_tool_usage_in_workflow_metadata() -> None:
    agg = ResultAggregator()
    es = _make_mock_exec_summary()
    wr = _make_workflow_result(n_completed=2)
    result = agg.aggregate_with_workflow(es, wr)
    assert "tool_usage" in result.metadata["workflow"]


# ─────────────────────────────────────────────────────────────────────────────
# Integration: Builder → Executor
# ─────────────────────────────────────────────────────────────────────────────


async def test_integration_build_and_execute_success() -> None:
    from app.tools.shell_tool import ShellTool
    from app.tools.tool_manager import ToolManager

    mgr = ToolManager()
    await mgr.initialize()
    await mgr.register(ShellTool())

    ranking = ToolRanking()
    from app.tools.tool_capability import EstimatedSpeed

    cap = ToolCapability(
        name="shell",
        description="shell",
        capabilities=["command_execution"],
        keywords=["echo", "shell", "run"],
        priority=7,
        estimated_speed=EstimatedSpeed.FAST,
        estimated_cost=EstimatedCost.LOW,
    )
    candidates = ranking.rank("echo hello", [cap])
    assert candidates

    builder = WorkflowBuilder(parallel_waves=False)
    plan = builder.build(
        "echo hello",
        candidates,
        step_params={"shell": {"command": "echo sprint10b"}},
    )
    assert plan.total_steps == 1

    executor = WorkflowExecutor(tool_manager=mgr)
    result = await executor.execute(plan)
    assert result.is_successful
    assert "sprint10b" in result.steps[0].output


async def test_integration_failed_step_error_summary() -> None:
    mgr = _mock_manager("shell", success=False, error="no command")
    step = WorkflowStep(
        tool_name="shell", reason="r", retry_policy=RetryPolicy(max_attempts=1)
    )
    plan = WorkflowPlan(task="t", steps=[step])
    result = await WorkflowExecutor(tool_manager=mgr).execute(plan)
    assert result.error_summary is not None
    assert "no command" in result.error_summary


# ─────────────────────────────────────────────────────────────────────────────
# Regression: existing components unaffected
# ─────────────────────────────────────────────────────────────────────────────


def test_regression_aggregator_aggregate_unchanged() -> None:
    agg = ResultAggregator()
    es = _make_mock_exec_summary()
    result = agg.aggregate(es, plan_goal="goal")
    assert result.goal == "goal"
    assert "workflow" not in result.metadata


def test_regression_workflow_plan_import() -> None:
    from app.workflows import (
        RetryPolicy,
        StepStatus,
        WorkflowBuilder,
        WorkflowExecutor,
        WorkflowPlan,
        WorkflowResult,
        WorkflowStep,
    )

    assert WorkflowPlan
    assert WorkflowStep
    assert WorkflowBuilder
    assert WorkflowExecutor
    assert WorkflowResult
    assert RetryPolicy
    assert StepStatus
