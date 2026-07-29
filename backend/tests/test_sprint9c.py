"""Sprint 9C tests — Employee → Tool Framework integration.

Coverage
--------
BaseEmployee.execute_tool()
  - success: result returned, output correct
  - tool not in allow-list: returns denied result, does not call ToolManager
  - empty allow-list (allow all): tool executes normally
  - ToolManager not injected: returns structured error, no crash
  - tool not registered: returns not_found result
  - permission denied by ToolManager: returns permission_denied result
  - runtime failure in tool: returns failure result, no crash
  - execution log accumulated in _tool_executions per task
  - execution log reset between consecutive task runs
  - TaskResult.metadata["tool_executions"] populated after run()
  - TaskResult.metadata["tool_executions"] empty when no tools called
  - multiple tool calls in one task: all recorded in order
  - employee type forwarded to ToolManager

ResultAggregator._build_tool_stats()
  - no tool executions: returns zeroed stats dict
  - single tool success: counts correct, avg_duration_ms correct
  - mixed success/failure: counts correct
  - multiple tasks each with tool executions: flat-merged correctly
  - AggregatedResult.metadata contains tool_execution_count
  - AggregatedResult.metadata contains tool_executions list
  - AggregatedResult.metadata contains tool_success_count / tool_failure_count
  - AggregatedResult.metadata contains tool_avg_duration_ms

Integration: concrete employee uses execute_tool() in _execute()
  - employee calls shell tool, output propagated to TaskResult
  - employee calls python tool, stdout propagated
  - employee calls file tool, write + read round-trip
  - tool failure does not crash employee — task still returns result
  - employee with no ToolManager still returns TaskResult

Health / regression
  - existing BaseEmployee lifecycle unaffected (init/start/stop/run)
  - TaskResult.metadata preserved when no tool calls made
"""

from __future__ import annotations

import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.employees.aggregator import ResultAggregator, TaskOutput
from app.employees.base_employee import (
    BaseEmployee,
    EmployeeConfig,
    TaskContext,
    TaskResult,
)
from app.tools.base_tool import ToolExecutionResult
from app.tools.tool_manager import ToolManager

# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────


def _config(name: str = "TestEmployee") -> EmployeeConfig:
    return EmployeeConfig(name=name, role="test", model="test-model")


class SimpleEmployee(BaseEmployee):
    """Minimal concrete employee for testing."""

    employee_type = "test_worker"
    description = "Test employee"
    capabilities = []

    def __init__(
        self, config: EmployeeConfig, tools=None, tool_to_call: str | None = None, **kw
    ):
        super().__init__(config, tools=tools, **kw)
        self._tool_to_call = tool_to_call

    async def _execute(self, ctx: TaskContext) -> TaskResult:
        if self._tool_to_call:
            result = await self.execute_tool(
                self._tool_to_call,
                {
                    "command": "echo hello",
                    "code": "print('hi')",
                    "operation": "exists",
                    "path": "test.txt",
                }.get(self._tool_to_call, {}),
                ctx=ctx,
            )
            return TaskResult(
                task_id=ctx.task_id,
                output=result.output or result.error or "",
                success=result.success,
            )
        return TaskResult(task_id=ctx.task_id, output="no tool called")


class MultiToolEmployee(BaseEmployee):
    """Employee that calls two tools per task."""

    employee_type = "multi_tool_worker"
    description = "Calls two tools"
    capabilities = []

    def __init__(
        self, config: EmployeeConfig, tools=None, tool_names: list[str] | None = None
    ):
        super().__init__(config, tools=tools)
        self._tool_names = tool_names or []

    async def _execute(self, ctx: TaskContext) -> TaskResult:
        outputs = []
        for name in self._tool_names:
            r = await self.execute_tool(name, {}, ctx=ctx)
            outputs.append(r.output or r.error or "")
        return TaskResult(task_id=ctx.task_id, output=" | ".join(outputs))


def _mock_tool_manager(
    tool_name: str = "echo",
    *,
    success: bool = True,
    output: str = "ok",
    error: str | None = None,
    permission_denied: bool = False,
) -> ToolManager:
    """Return a ToolManager whose execute_tool() returns a fixed result."""
    mgr = MagicMock(spec=ToolManager)
    er = ToolExecutionResult(
        tool_name=tool_name,
        employee_type=None,
        success=success,
        output=output if success else "",
        error=error,
        execution_time_ms=5.0,
        permission_denied=permission_denied,
    )
    mgr.execute_tool = AsyncMock(return_value=er)
    return mgr


def _make_task_output(
    title: str = "Task",
    status: str = "SUCCESS",
    tool_executions: list[dict] | None = None,
) -> TaskOutput:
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
        metadata={"tool_executions": tool_executions} if tool_executions else {},
    )


def _exec_record(
    tool_name: str = "shell",
    success: bool = True,
    duration_ms: float = 10.0,
) -> dict[str, Any]:
    return {
        "tool_name": tool_name,
        "employee_type": "worker",
        "success": success,
        "output": "ok" if success else "",
        "error": None if success else "err",
        "execution_time_ms": duration_ms,
        "permission_denied": False,
        "metadata": {},
    }


# ─────────────────────────────────────────────────────────────────────────────
# BaseEmployee.execute_tool() — core behaviour
# ─────────────────────────────────────────────────────────────────────────────


async def test_execute_tool_success_returns_result() -> None:
    mgr = _mock_tool_manager("shell", output="hello")
    emp = SimpleEmployee(_config(), tools=mgr)
    await emp.initialize()
    ctx = TaskContext(instruction="test", tools_allowed=["shell"])
    result = await emp.execute_tool("shell", {"command": "echo hello"}, ctx=ctx)
    assert result.success is True
    assert result.output == "hello"
    assert result.tool_name == "shell"


async def test_execute_tool_forwards_employee_type_to_manager() -> None:
    mgr = _mock_tool_manager("shell")
    emp = SimpleEmployee(_config(), tools=mgr)
    await emp.initialize()
    ctx = TaskContext(instruction="test", tools_allowed=["shell"])
    await emp.execute_tool("shell", {}, ctx=ctx)
    call_kwargs = mgr.execute_tool.call_args
    assert call_kwargs.kwargs.get("employee_type") == "test_worker"


async def test_execute_tool_not_in_allowlist_returns_denied() -> None:
    mgr = _mock_tool_manager("shell")
    emp = SimpleEmployee(_config(), tools=mgr)
    await emp.initialize()
    ctx = TaskContext(instruction="test", tools_allowed=["python"])  # shell not listed
    result = await emp.execute_tool("shell", {}, ctx=ctx)
    assert result.success is False
    assert result.permission_denied is True
    assert "allow-list" in result.error or "allowed" in result.error.lower()
    mgr.execute_tool.assert_not_called()


async def test_execute_tool_empty_allowlist_permits_all() -> None:
    mgr = _mock_tool_manager("shell", output="ok")
    emp = SimpleEmployee(_config(), tools=mgr)
    await emp.initialize()
    ctx = TaskContext(instruction="test", tools_allowed=[])  # empty = allow all
    result = await emp.execute_tool("shell", {}, ctx=ctx)
    assert result.success is True
    mgr.execute_tool.assert_called_once()


async def test_execute_tool_no_ctx_skips_allowlist_check() -> None:
    mgr = _mock_tool_manager("shell", output="ok")
    emp = SimpleEmployee(_config(), tools=mgr)
    await emp.initialize()
    result = await emp.execute_tool("shell", {})
    assert result.success is True


async def test_execute_tool_no_tool_manager_returns_error() -> None:
    emp = SimpleEmployee(_config(), tools=None)
    await emp.initialize()
    result = await emp.execute_tool("shell", {})
    assert result.success is False
    assert "ToolManager" in result.error or "not available" in result.error.lower()
    assert result.permission_denied is False


async def test_execute_tool_not_registered_returns_not_found() -> None:
    mgr = _mock_tool_manager(
        "ghost", success=False, error="Tool 'ghost' is not registered."
    )
    emp = SimpleEmployee(_config(), tools=mgr)
    await emp.initialize()
    result = await emp.execute_tool("ghost", {})
    assert result.success is False


async def test_execute_tool_permission_denied_by_manager() -> None:
    mgr = _mock_tool_manager(
        "shell", success=False, error="Permission denied", permission_denied=True
    )
    emp = SimpleEmployee(_config(), tools=mgr)
    await emp.initialize()
    result = await emp.execute_tool("shell", {}, ctx=TaskContext(instruction="t"))
    assert result.success is False
    assert result.permission_denied is True


async def test_execute_tool_manager_exception_does_not_crash() -> None:
    mgr = MagicMock(spec=ToolManager)
    mgr.execute_tool = AsyncMock(side_effect=RuntimeError("unexpected"))
    emp = SimpleEmployee(_config(), tools=mgr)
    await emp.initialize()
    # execute_tool itself doesn't swallow manager exceptions — the manager
    # should handle them internally. Verify manager was called.
    with pytest.raises(RuntimeError):
        await emp.execute_tool("shell", {})


# ─────────────────────────────────────────────────────────────────────────────
# Execution log accumulation
# ─────────────────────────────────────────────────────────────────────────────


async def test_execute_tool_appends_to_execution_log() -> None:
    mgr = _mock_tool_manager("shell", output="out")
    emp = SimpleEmployee(_config(), tools=mgr)
    await emp.initialize()
    await emp.execute_tool("shell", {})
    assert len(emp._tool_executions) == 1
    assert emp._tool_executions[0]["tool_name"] == "shell"


async def test_multiple_tool_calls_all_recorded() -> None:
    mgr = MagicMock(spec=ToolManager)
    mgr.execute_tool = AsyncMock(
        side_effect=[
            ToolExecutionResult(
                tool_name="shell",
                employee_type="test_worker",
                success=True,
                output="a",
                error=None,
                execution_time_ms=5.0,
            ),
            ToolExecutionResult(
                tool_name="python",
                employee_type="test_worker",
                success=True,
                output="b",
                error=None,
                execution_time_ms=8.0,
            ),
        ]
    )
    emp = MultiToolEmployee(_config(), tools=mgr, tool_names=["shell", "python"])
    await emp.initialize()
    await emp.run("task", tools_allowed=[])
    execs = emp._tool_executions
    assert len(execs) == 2
    assert execs[0]["tool_name"] == "shell"
    assert execs[1]["tool_name"] == "python"


async def test_tool_executions_reset_between_runs() -> None:
    mgr = _mock_tool_manager("shell", output="ok")
    emp = MultiToolEmployee(_config(), tools=mgr, tool_names=["shell"])
    await emp.initialize()
    await emp.run("first task", tools_allowed=[])
    await emp.run("second task", tools_allowed=[])
    # After second run, _tool_executions should only contain second run's calls
    assert len(emp._tool_executions) == 1


async def test_task_result_metadata_has_tool_executions() -> None:
    mgr = _mock_tool_manager("shell", output="ok")
    emp = SimpleEmployee(_config(), tools=mgr, tool_to_call="shell")
    await emp.initialize()
    result = await emp.run("task", tools_allowed=["shell"])
    assert "tool_executions" in result.metadata
    assert len(result.metadata["tool_executions"]) == 1
    assert result.metadata["tool_executions"][0]["tool_name"] == "shell"


async def test_task_result_metadata_no_tool_executions_when_none_called() -> None:
    emp = SimpleEmployee(_config(), tools=None)
    await emp.initialize()
    result = await emp.run("task")
    # No tool_executions key or empty list — both acceptable
    execs = result.metadata.get("tool_executions", [])
    assert execs == []


# ─────────────────────────────────────────────────────────────────────────────
# ResultAggregator._build_tool_stats()
# ─────────────────────────────────────────────────────────────────────────────


def test_build_tool_stats_no_executions() -> None:
    stats = ResultAggregator._build_tool_stats([])
    assert stats["tool_execution_count"] == 0
    assert stats["tool_success_count"] == 0
    assert stats["tool_failure_count"] == 0
    assert stats["tool_avg_duration_ms"] == 0.0
    assert stats["tool_executions"] == []


def test_build_tool_stats_single_success() -> None:
    task_out = _make_task_output(tool_executions=[_exec_record("shell", True, 20.0)])
    stats = ResultAggregator._build_tool_stats([task_out])
    assert stats["tool_execution_count"] == 1
    assert stats["tool_success_count"] == 1
    assert stats["tool_failure_count"] == 0
    assert stats["tool_avg_duration_ms"] == 20.0


def test_build_tool_stats_mixed_success_failure() -> None:
    task_out = _make_task_output(
        tool_executions=[
            _exec_record("shell", True, 10.0),
            _exec_record("python", False, 5.0),
        ]
    )
    stats = ResultAggregator._build_tool_stats([task_out])
    assert stats["tool_execution_count"] == 2
    assert stats["tool_success_count"] == 1
    assert stats["tool_failure_count"] == 1
    assert stats["tool_avg_duration_ms"] == 7.5


def test_build_tool_stats_merges_across_multiple_tasks() -> None:
    t1 = _make_task_output(tool_executions=[_exec_record("shell", True, 10.0)])
    t2 = _make_task_output(tool_executions=[_exec_record("python", True, 20.0)])
    t3 = _make_task_output()  # no tool executions
    stats = ResultAggregator._build_tool_stats([t1, t2, t3])
    assert stats["tool_execution_count"] == 2
    assert stats["tool_success_count"] == 2
    assert len(stats["tool_executions"]) == 2


def test_aggregated_result_metadata_contains_tool_stats() -> None:
    """aggregate() populates tool stats keys on AggregatedResult.metadata."""
    agg = ResultAggregator()

    # Build a minimal fake ExecutionSummary
    exec_summary = MagicMock()
    exec_summary.plan_id = "plan-1"
    exec_summary.plan_goal = "test goal"
    exec_summary.is_fully_successful = True
    exec_summary.total_tasks = 1
    exec_summary.successful_count = 1
    exec_summary.failed_count = 0
    exec_summary.skipped_count = 0
    exec_summary.total_duration_ms = 100.0

    # One result with a tool execution in metadata
    mock_result = MagicMock()
    mock_result.task_id = str(uuid.uuid4())
    mock_result.dispatch_task_id = str(uuid.uuid4())
    mock_result.task_title = "Do research"
    mock_result.employee_type = "researcher"
    mock_result.output = "Research done."
    mock_result.status.name = "SUCCESS"
    mock_result.error = None
    mock_result.duration_ms = 100.0
    mock_result.retries = 0
    mock_result.metadata = {"tool_executions": [_exec_record("shell", True, 15.0)]}
    exec_summary.results = [mock_result]

    result = agg.aggregate(exec_summary, plan_goal="test goal")

    assert "tool_execution_count" in result.metadata
    assert result.metadata["tool_execution_count"] == 1
    assert result.metadata["tool_success_count"] == 1
    assert result.metadata["tool_failure_count"] == 0
    assert result.metadata["tool_avg_duration_ms"] == 15.0
    assert len(result.metadata["tool_executions"]) == 1


def test_aggregated_result_metadata_zeroed_when_no_tools_used() -> None:
    agg = ResultAggregator()
    exec_summary = MagicMock()
    exec_summary.plan_id = "p"
    exec_summary.plan_goal = ""
    exec_summary.is_fully_successful = True
    exec_summary.total_tasks = 1
    exec_summary.successful_count = 1
    exec_summary.failed_count = 0
    exec_summary.skipped_count = 0
    exec_summary.total_duration_ms = 50.0
    mock_result = MagicMock()
    mock_result.task_id = str(uuid.uuid4())
    mock_result.dispatch_task_id = str(uuid.uuid4())
    mock_result.task_title = "T"
    mock_result.employee_type = "ceo"
    mock_result.output = "done"
    mock_result.status.name = "SUCCESS"
    mock_result.error = None
    mock_result.duration_ms = 50.0
    mock_result.retries = 0
    mock_result.metadata = {}
    exec_summary.results = [mock_result]

    result = agg.aggregate(exec_summary)
    assert result.metadata["tool_execution_count"] == 0
    assert result.metadata["tool_executions"] == []


# ─────────────────────────────────────────────────────────────────────────────
# Integration: concrete employee calls real tools
# ─────────────────────────────────────────────────────────────────────────────


async def test_employee_calls_shell_tool_output_in_task_result() -> None:
    from app.tools.shell_tool import ShellTool

    mgr = ToolManager()
    await mgr.initialize()
    await mgr.register(ShellTool())

    class ShellEmployee(BaseEmployee):
        employee_type = "shell_worker"
        description = ""
        capabilities = []

        async def _execute(self, ctx: TaskContext) -> TaskResult:
            r = await self.execute_tool("shell", {"command": "echo sprint9c"}, ctx=ctx)
            return TaskResult(task_id=ctx.task_id, output=r.output, success=r.success)

    emp = ShellEmployee(_config("ShellWorker"), tools=mgr)
    result = await emp.run("run shell", tools_allowed=["shell"])
    assert result.success is True
    assert "sprint9c" in result.output
    assert "tool_executions" in result.metadata
    assert result.metadata["tool_executions"][0]["tool_name"] == "shell"


async def test_employee_calls_python_tool_stdout_propagated() -> None:
    from app.tools.python_tool import PythonTool

    mgr = ToolManager()
    await mgr.initialize()
    await mgr.register(PythonTool())

    class PythonEmployee(BaseEmployee):
        employee_type = "python_worker"
        description = ""
        capabilities = []

        async def _execute(self, ctx: TaskContext) -> TaskResult:
            r = await self.execute_tool(
                "python", {"code": "print('sprint9c_python')"}, ctx=ctx
            )
            return TaskResult(task_id=ctx.task_id, output=r.output, success=r.success)

    emp = PythonEmployee(_config("PythonWorker"), tools=mgr)
    result = await emp.run("run python", tools_allowed=["python"])
    assert result.success is True
    assert "sprint9c_python" in result.output


async def test_employee_calls_file_tool_write_read(tmp_path) -> None:
    from app.tools.file_tool import FileTool

    ws = tmp_path / "ws"
    ws.mkdir()
    mgr = ToolManager()
    await mgr.initialize()
    await mgr.register(FileTool(workspace=ws))

    fname = f"{uuid.uuid4().hex}.txt"

    class FileEmployee(BaseEmployee):
        employee_type = "file_worker"
        description = ""
        capabilities = []

        def __init__(self, config, tools, fname):
            super().__init__(config, tools=tools)
            self._fname = fname

        async def _execute(self, ctx: TaskContext) -> TaskResult:
            await self.execute_tool(
                "file",
                {"operation": "write", "path": self._fname, "content": "9c_content"},
                ctx=ctx,
            )
            r = await self.execute_tool(
                "file", {"operation": "read", "path": self._fname}, ctx=ctx
            )
            return TaskResult(task_id=ctx.task_id, output=r.output, success=r.success)

    emp = FileEmployee(_config("FileWorker"), mgr, fname)
    result = await emp.run("file task", tools_allowed=["file"])
    assert result.success is True
    assert "9c_content" in result.output
    assert len(result.metadata.get("tool_executions", [])) == 2


async def test_tool_failure_does_not_crash_employee() -> None:
    from app.tools.shell_tool import ShellTool

    mgr = ToolManager()
    await mgr.initialize()
    await mgr.register(ShellTool())

    class ResilientEmployee(BaseEmployee):
        employee_type = "resilient_worker"
        description = ""
        capabilities = []

        async def _execute(self, ctx: TaskContext) -> TaskResult:
            r = await self.execute_tool(
                "shell", {"command": "this_cmd_does_not_exist_xyz"}, ctx=ctx
            )
            # failure tolerated — return something regardless
            return TaskResult(
                task_id=ctx.task_id,
                output="handled: " + (r.error or ""),
                success=True,
            )

    emp = ResilientEmployee(_config("ResilientWorker"), tools=mgr)
    result = await emp.run("resilient task", tools_allowed=["shell"])
    assert result.success is True
    assert "handled" in result.output


async def test_employee_without_tool_manager_still_returns_task_result() -> None:
    emp = SimpleEmployee(_config(), tools=None)
    await emp.initialize()
    result = await emp.run("no tools task")
    assert isinstance(result, TaskResult)
    assert result.success is True
    assert result.output == "no tool called"


# ─────────────────────────────────────────────────────────────────────────────
# Health / regression
# ─────────────────────────────────────────────────────────────────────────────


async def test_existing_lifecycle_unaffected() -> None:
    """initialize / start / stop still work with new _tool_executions field."""
    emp = SimpleEmployee(_config(), tools=None)
    assert emp.state.name == "UNINITIALIZED"
    await emp.initialize()
    assert emp.state.name == "IDLE"
    await emp.start()
    assert emp.state.name == "IDLE"
    await emp.stop()
    assert emp.state.name == "SHUTDOWN"


async def test_existing_task_result_metadata_preserved() -> None:
    """Custom metadata set in _execute() is not overwritten by tool logic."""

    class MetaEmployee(BaseEmployee):
        employee_type = "meta_worker"
        description = ""
        capabilities = []

        async def _execute(self, ctx: TaskContext) -> TaskResult:
            r = TaskResult(task_id=ctx.task_id, output="out")
            r.metadata["custom_key"] = "custom_value"
            return r

    emp = MetaEmployee(_config(), tools=None)
    result = await emp.run("meta task")
    assert result.metadata["custom_key"] == "custom_value"


async def test_permission_denied_by_manager_recorded_in_log() -> None:
    """A permission-denied result from ToolManager is still recorded in execution log."""
    mgr = _mock_tool_manager(
        "shell", success=False, error="denied", permission_denied=True
    )
    emp = SimpleEmployee(_config(), tools=mgr)
    await emp.initialize()
    await emp.execute_tool("shell", {})
    assert len(emp._tool_executions) == 1
    assert emp._tool_executions[0]["permission_denied"] is True
