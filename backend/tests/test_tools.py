"""Unit tests for Sprint 9A — Tool Framework.

Coverage
--------
ToolPermission
  - open access (empty allow + deny lists)
  - allow list: permitted type passes, non-listed type is denied
  - deny list: denied type raises even when allow list is empty
  - deny list: denied type raises even when it is also in allow list
  - is_allowed() returns True / False without raising
  - allow() / deny() mutation helpers
  - to_dict() shape

PermissionDeniedError
  - attributes: tool_name, employee_type, reason
  - default reason auto-generated when not supplied

ToolResult
  - success_result() factory
  - failure() factory
  - fields preserved

ToolExecutionResult
  - from_tool_result() maps all fields correctly
  - from_tool_result() merges extra_metadata over tool result metadata
  - denied() sets permission_denied=True, success=False
  - not_found() sets correct error message, success=False
  - to_dict() contains all required keys
  - __repr__ smoke-test

ToolRegistry
  - add() registers a tool and it appears in list_names()
  - add() raises ValueError on duplicate without overwrite=True
  - add() succeeds with overwrite=True
  - add() raises ValueError for tool with empty name
  - remove() deletes tool
  - remove() raises KeyError for unknown name
  - get() returns correct tool
  - get() raises KeyError for unknown name
  - get_or_none() returns None for unknown name
  - by_category() filters correctly
  - by_tag() filters correctly
  - __len__ / __contains__
  - freeze() prevents further registration
  - list_categories() and list_names() are sorted

ToolManager
  - execute() success path (existing method, regression)
  - execute() tool-not-found returns failure ToolResult
  - execute() validation error returns failure ToolResult
  - execute() runtime exception returns failure ToolResult
  - execute_tool() success returns ToolExecutionResult with correct fields
  - execute_tool() tool-not-found returns not_found result
  - execute_tool() permission denied returns denied result
  - execute_tool() validation error returns failure result
  - execute_tool() runtime exception returns failure result
  - execute_tool() no employee_type skips permission check
  - execute_tool() no permission rule set allows all employees
  - execute_tool() execution_time_ms is non-negative
  - set_permission() / get_permission() / remove_permission()
  - check_permission() passes when allowed, raises when denied
  - health() aggregates tool health dicts
  - list_tools() returns sorted names
"""

from __future__ import annotations

import pytest

from app.tools.base_tool import (
    BaseTool,
    ToolExecutionResult,
    ToolInput,
    ToolResult,
)
from app.tools.permissions import PermissionDeniedError, ToolPermission
from app.tools.tool_manager import ToolManager
from app.tools.tool_registry import ToolRegistry

# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────


class EchoTool(BaseTool):
    """Test tool that echoes the 'message' param."""

    name = "echo"
    description = "Echo the input message."
    category = "test"
    tags = ["echo", "test"]

    async def run(self, input: ToolInput) -> ToolResult:
        msg = input.get("message", "")
        return ToolResult.success_result(output=f"echo: {msg}")

    async def health(self) -> dict:
        return {"status": "healthy", "tool": self.name}


class BrokenTool(BaseTool):
    """Test tool that always raises at runtime."""

    name = "broken"
    description = "Always raises."
    category = "test"
    tags = []

    async def run(self, input: ToolInput) -> ToolResult:
        raise RuntimeError("intentional failure")


class FailTool(BaseTool):
    """Test tool that returns success=False."""

    name = "fail_tool"
    description = "Returns a failure result."
    category = "test"
    tags = []

    async def run(self, input: ToolInput) -> ToolResult:
        return ToolResult.failure("logical failure", tool="fail_tool")


class RequiredParamTool(BaseTool):
    """Test tool requiring the 'required_key' parameter."""

    name = "required_param"
    description = "Requires 'required_key'."
    category = "test"
    tags = []

    from app.tools.base_tool import ToolParameter

    parameters = [ToolParameter(name="required_key", required=True)]

    async def run(self, input: ToolInput) -> ToolResult:
        val = input.require("required_key")
        return ToolResult.success_result(output=val)


def _make_manager(*tools: BaseTool) -> ToolManager:
    """Return an initialized ToolManager with the given tools registered."""
    mgr = ToolManager()
    for tool in tools:
        mgr._registry.add(tool)
    return mgr


# ─────────────────────────────────────────────────────────────────────────────
# ToolPermission
# ─────────────────────────────────────────────────────────────────────────────


def test_permission_open_access_allows_any_employee() -> None:
    perm = ToolPermission(tool_name="echo")
    perm.check("researcher")  # no exception
    perm.check("developer")


def test_permission_allow_list_permits_listed_type() -> None:
    perm = ToolPermission(tool_name="echo", allowed_employee_types={"researcher"})
    perm.check("researcher")  # no exception


def test_permission_allow_list_denies_unlisted_type() -> None:
    perm = ToolPermission(tool_name="echo", allowed_employee_types={"researcher"})
    with pytest.raises(PermissionDeniedError) as exc_info:
        perm.check("developer")
    assert exc_info.value.tool_name == "echo"
    assert exc_info.value.employee_type == "developer"


def test_permission_deny_list_blocks_type_regardless_of_allow() -> None:
    perm = ToolPermission(
        tool_name="echo",
        allowed_employee_types={"researcher", "developer"},
        denied_employee_types={"developer"},
    )
    with pytest.raises(PermissionDeniedError):
        perm.check("developer")


def test_permission_deny_list_blocks_when_no_allow_list() -> None:
    perm = ToolPermission(tool_name="echo", denied_employee_types={"ceo"})
    with pytest.raises(PermissionDeniedError):
        perm.check("ceo")
    perm.check("researcher")  # not denied, no allow list → allowed


def test_permission_is_allowed_returns_true_for_permitted() -> None:
    perm = ToolPermission(tool_name="echo", allowed_employee_types={"researcher"})
    assert perm.is_allowed("researcher") is True


def test_permission_is_allowed_returns_false_for_denied() -> None:
    perm = ToolPermission(tool_name="echo", allowed_employee_types={"researcher"})
    assert perm.is_allowed("marketing") is False


def test_permission_allow_mutation_adds_types() -> None:
    perm = ToolPermission(tool_name="echo", allowed_employee_types={"researcher"})
    perm.allow("developer", "designer")
    assert "developer" in perm.allowed_employee_types
    assert "designer" in perm.allowed_employee_types


def test_permission_deny_mutation_adds_types() -> None:
    perm = ToolPermission(tool_name="echo")
    perm.deny("ceo")
    assert "ceo" in perm.denied_employee_types


def test_permission_to_dict_shape() -> None:
    perm = ToolPermission(
        tool_name="echo",
        allowed_employee_types={"researcher"},
        denied_employee_types={"ceo"},
        metadata={"reason": "test"},
    )
    d = perm.to_dict()
    assert d["tool_name"] == "echo"
    assert "researcher" in d["allowed_employee_types"]
    assert "ceo" in d["denied_employee_types"]
    assert d["metadata"]["reason"] == "test"


# ─────────────────────────────────────────────────────────────────────────────
# PermissionDeniedError
# ─────────────────────────────────────────────────────────────────────────────


def test_permission_denied_error_attributes() -> None:
    err = PermissionDeniedError(tool_name="echo", employee_type="ceo", reason="blocked")
    assert err.tool_name == "echo"
    assert err.employee_type == "ceo"
    assert err.reason == "blocked"
    assert str(err) == "blocked"


def test_permission_denied_error_default_reason() -> None:
    err = PermissionDeniedError(tool_name="echo", employee_type="ceo")
    assert "ceo" in err.reason
    assert "echo" in err.reason


# ─────────────────────────────────────────────────────────────────────────────
# ToolResult
# ─────────────────────────────────────────────────────────────────────────────


def test_tool_result_success_result_factory() -> None:
    r = ToolResult.success_result(output="hello", data={"key": 1})
    assert r.success is True
    assert r.output == "hello"
    assert r.data == {"key": 1}
    assert r.error is None


def test_tool_result_failure_factory() -> None:
    r = ToolResult.failure("something went wrong")
    assert r.success is False
    assert r.output == ""
    assert r.error == "something went wrong"


# ─────────────────────────────────────────────────────────────────────────────
# ToolExecutionResult
# ─────────────────────────────────────────────────────────────────────────────


def test_tool_execution_result_from_tool_result_success() -> None:
    raw = ToolResult.success_result(output="done", data="x", extra_field="y")
    er = ToolExecutionResult.from_tool_result(
        raw,
        tool_name="echo",
        employee_type="researcher",
        execution_time_ms=42.5,
    )
    assert er.tool_name == "echo"
    assert er.employee_type == "researcher"
    assert er.success is True
    assert er.output == "done"
    assert er.error is None
    assert er.execution_time_ms == 42.5
    assert er.permission_denied is False


def test_tool_execution_result_from_tool_result_failure() -> None:
    raw = ToolResult.failure("oops")
    er = ToolExecutionResult.from_tool_result(
        raw,
        tool_name="broken",
        employee_type="developer",
        execution_time_ms=5.0,
    )
    assert er.success is False
    assert er.error == "oops"
    assert er.permission_denied is False


def test_tool_execution_result_from_tool_result_merges_extra_metadata() -> None:
    raw = ToolResult.success_result(output="ok", base_key="base_val")
    er = ToolExecutionResult.from_tool_result(
        raw,
        tool_name="echo",
        employee_type=None,
        execution_time_ms=1.0,
        extra_metadata={"caller": "test"},
    )
    assert er.metadata.get("caller") == "test"
    assert er.metadata.get("base_key") == "base_val"


def test_tool_execution_result_denied_factory() -> None:
    er = ToolExecutionResult.denied(
        tool_name="echo",
        employee_type="ceo",
        reason="ceo not allowed",
    )
    assert er.success is False
    assert er.permission_denied is True
    assert er.error == "ceo not allowed"
    assert er.output == ""
    assert er.tool_name == "echo"
    assert er.employee_type == "ceo"


def test_tool_execution_result_not_found_factory() -> None:
    er = ToolExecutionResult.not_found(
        tool_name="ghost",
        employee_type="researcher",
    )
    assert er.success is False
    assert er.permission_denied is False
    assert "ghost" in er.error
    assert er.tool_name == "ghost"


def test_tool_execution_result_to_dict_shape() -> None:
    er = ToolExecutionResult.denied(tool_name="echo", employee_type="ceo", reason="no")
    d = er.to_dict()
    for key in (
        "tool_name",
        "employee_type",
        "success",
        "output",
        "error",
        "execution_time_ms",
        "permission_denied",
        "metadata",
    ):
        assert key in d, f"Missing key: {key}"


def test_tool_execution_result_repr_smoke() -> None:
    er = ToolExecutionResult.not_found(tool_name="x", employee_type=None)
    assert "x" in repr(er)


# ─────────────────────────────────────────────────────────────────────────────
# ToolRegistry
# ─────────────────────────────────────────────────────────────────────────────


def test_registry_add_and_list() -> None:
    reg = ToolRegistry()
    reg.add(EchoTool())
    assert "echo" in reg.list_names()


def test_registry_add_duplicate_raises() -> None:
    reg = ToolRegistry()
    reg.add(EchoTool())
    with pytest.raises(ValueError, match="already registered"):
        reg.add(EchoTool())


def test_registry_add_duplicate_overwrite_succeeds() -> None:
    reg = ToolRegistry()
    reg.add(EchoTool())
    reg.add(EchoTool(), overwrite=True)
    assert len(reg) == 1


def test_registry_add_empty_name_raises() -> None:
    class NoNameTool(BaseTool):
        name = ""
        description = ""

        async def run(self, input: ToolInput) -> ToolResult:
            return ToolResult.success_result(output="")

    reg = ToolRegistry()
    with pytest.raises(ValueError, match="non-empty"):
        reg.add(NoNameTool())


def test_registry_remove_existing() -> None:
    reg = ToolRegistry()
    reg.add(EchoTool())
    reg.remove("echo")
    assert "echo" not in reg


def test_registry_remove_unknown_raises() -> None:
    reg = ToolRegistry()
    with pytest.raises(KeyError):
        reg.remove("ghost")


def test_registry_get_returns_tool() -> None:
    reg = ToolRegistry()
    tool = EchoTool()
    reg.add(tool)
    assert reg.get("echo") is tool


def test_registry_get_unknown_raises() -> None:
    reg = ToolRegistry()
    with pytest.raises(KeyError):
        reg.get("ghost")


def test_registry_get_or_none_returns_none() -> None:
    reg = ToolRegistry()
    assert reg.get_or_none("ghost") is None


def test_registry_by_category() -> None:
    reg = ToolRegistry()
    reg.add(EchoTool())
    reg.add(BrokenTool())
    results = reg.by_category("test")
    names = [t.name for t in results]
    assert "echo" in names
    assert "broken" in names


def test_registry_by_tag() -> None:
    reg = ToolRegistry()
    reg.add(EchoTool())
    reg.add(BrokenTool())
    results = reg.by_tag("echo")
    assert len(results) == 1
    assert results[0].name == "echo"


def test_registry_len_and_contains() -> None:
    reg = ToolRegistry()
    assert len(reg) == 0
    reg.add(EchoTool())
    assert len(reg) == 1
    assert "echo" in reg
    assert "ghost" not in reg


def test_registry_freeze_prevents_add() -> None:
    reg = ToolRegistry()
    reg.freeze()
    with pytest.raises(RuntimeError, match="frozen"):
        reg.add(EchoTool())


def test_registry_list_names_sorted() -> None:
    reg = ToolRegistry()
    reg.add(EchoTool())
    reg.add(BrokenTool())
    names = reg.list_names()
    assert names == sorted(names)


def test_registry_list_categories_sorted() -> None:
    reg = ToolRegistry()
    reg.add(EchoTool())
    cats = reg.list_categories()
    assert cats == sorted(cats)


# ─────────────────────────────────────────────────────────────────────────────
# ToolManager — existing execute() regression
# ─────────────────────────────────────────────────────────────────────────────


async def test_manager_execute_success() -> None:
    mgr = _make_manager(EchoTool())
    result = await mgr.execute("echo", {"message": "hi"})
    assert result.success is True
    assert "hi" in result.output


async def test_manager_execute_tool_not_found() -> None:
    mgr = _make_manager()
    result = await mgr.execute("ghost")
    assert result.success is False
    assert "ghost" in result.error


async def test_manager_execute_validation_error() -> None:
    mgr = _make_manager(RequiredParamTool())
    result = await mgr.execute("required_param", {})
    assert result.success is False
    assert "required_key" in result.error


async def test_manager_execute_runtime_exception() -> None:
    mgr = _make_manager(BrokenTool())
    result = await mgr.execute("broken")
    assert result.success is False
    assert "broken" in result.error.lower() or "unexpected" in result.error.lower()


# ─────────────────────────────────────────────────────────────────────────────
# ToolManager — execute_tool()
# ─────────────────────────────────────────────────────────────────────────────


async def test_execute_tool_success_returns_execution_result() -> None:
    mgr = _make_manager(EchoTool())
    er = await mgr.execute_tool(
        "echo", {"message": "hello"}, employee_type="researcher"
    )
    assert isinstance(er, ToolExecutionResult)
    assert er.success is True
    assert "hello" in er.output
    assert er.tool_name == "echo"
    assert er.employee_type == "researcher"
    assert er.execution_time_ms >= 0.0
    assert er.permission_denied is False


async def test_execute_tool_not_found_returns_not_found_result() -> None:
    mgr = _make_manager()
    er = await mgr.execute_tool("ghost", employee_type="researcher")
    assert er.success is False
    assert er.permission_denied is False
    assert "ghost" in er.error
    assert er.tool_name == "ghost"


async def test_execute_tool_permission_denied_returns_denied_result() -> None:
    mgr = _make_manager(EchoTool())
    perm = ToolPermission(tool_name="echo", allowed_employee_types={"researcher"})
    mgr.set_permission(perm)
    er = await mgr.execute_tool("echo", employee_type="ceo")
    assert er.success is False
    assert er.permission_denied is True
    assert er.employee_type == "ceo"


async def test_execute_tool_permission_allowed_passes() -> None:
    mgr = _make_manager(EchoTool())
    perm = ToolPermission(tool_name="echo", allowed_employee_types={"researcher"})
    mgr.set_permission(perm)
    er = await mgr.execute_tool("echo", {"message": "ok"}, employee_type="researcher")
    assert er.success is True


async def test_execute_tool_no_employee_type_skips_permission_check() -> None:
    mgr = _make_manager(EchoTool())
    perm = ToolPermission(tool_name="echo", allowed_employee_types={"researcher"})
    mgr.set_permission(perm)
    # employee_type=None — permission check is skipped entirely
    er = await mgr.execute_tool("echo", {"message": "bypass"}, employee_type=None)
    assert er.success is True


async def test_execute_tool_no_permission_rule_allows_all() -> None:
    mgr = _make_manager(EchoTool())
    # No permission set for "echo" — every employee type is allowed
    er = await mgr.execute_tool("echo", {"message": "open"}, employee_type="ceo")
    assert er.success is True


async def test_execute_tool_validation_error_returns_failure() -> None:
    mgr = _make_manager(RequiredParamTool())
    er = await mgr.execute_tool("required_param", {}, employee_type="developer")
    assert er.success is False
    assert "required_key" in er.error
    assert er.permission_denied is False


async def test_execute_tool_runtime_exception_returns_failure() -> None:
    mgr = _make_manager(BrokenTool())
    er = await mgr.execute_tool("broken", employee_type="developer")
    assert er.success is False
    assert er.permission_denied is False


async def test_execute_tool_execution_time_ms_non_negative() -> None:
    mgr = _make_manager(EchoTool())
    er = await mgr.execute_tool("echo", {"message": "time"})
    assert er.execution_time_ms >= 0.0


async def test_execute_tool_logical_failure_not_permission_denied() -> None:
    mgr = _make_manager(FailTool())
    er = await mgr.execute_tool("fail_tool", employee_type="researcher")
    assert er.success is False
    assert er.permission_denied is False


async def test_execute_tool_metadata_forwarded() -> None:
    mgr = _make_manager(EchoTool())
    er = await mgr.execute_tool(
        "echo",
        {"message": "meta"},
        metadata={"trace_id": "abc123"},
    )
    assert er.metadata.get("trace_id") == "abc123"


# ─────────────────────────────────────────────────────────────────────────────
# ToolManager — permission management
# ─────────────────────────────────────────────────────────────────────────────


def test_manager_set_and_get_permission() -> None:
    mgr = ToolManager()
    perm = ToolPermission(tool_name="echo", allowed_employee_types={"researcher"})
    mgr.set_permission(perm)
    retrieved = mgr.get_permission("echo")
    assert retrieved is perm


def test_manager_get_permission_returns_none_when_unset() -> None:
    mgr = ToolManager()
    assert mgr.get_permission("echo") is None


def test_manager_remove_permission() -> None:
    mgr = ToolManager()
    perm = ToolPermission(tool_name="echo", allowed_employee_types={"researcher"})
    mgr.set_permission(perm)
    mgr.remove_permission("echo")
    assert mgr.get_permission("echo") is None


def test_manager_remove_permission_nonexistent_is_noop() -> None:
    mgr = ToolManager()
    mgr.remove_permission("ghost")  # should not raise


def test_manager_check_permission_passes_for_allowed() -> None:
    mgr = ToolManager()
    perm = ToolPermission(tool_name="echo", allowed_employee_types={"researcher"})
    mgr.set_permission(perm)
    mgr.check_permission("echo", "researcher")  # no exception


def test_manager_check_permission_raises_for_denied() -> None:
    mgr = ToolManager()
    perm = ToolPermission(tool_name="echo", allowed_employee_types={"researcher"})
    mgr.set_permission(perm)
    with pytest.raises(PermissionDeniedError):
        mgr.check_permission("echo", "ceo")


def test_manager_check_permission_no_rule_passes() -> None:
    mgr = ToolManager()
    mgr.check_permission("echo", "any_type")  # no rule — no exception


# ─────────────────────────────────────────────────────────────────────────────
# ToolManager — health and introspection
# ─────────────────────────────────────────────────────────────────────────────


async def test_manager_health_aggregates_tool_health() -> None:
    mgr = _make_manager(EchoTool())
    h = await mgr.health()
    assert "echo" in h
    assert h["echo"]["status"] == "healthy"


def test_manager_list_tools_sorted() -> None:
    mgr = _make_manager(EchoTool(), BrokenTool())
    names = mgr.list_tools()
    assert names == sorted(names)
    assert "echo" in names
    assert "broken" in names
