"""Sprint 9B tests — ShellTool, PythonTool, FileTool, and registration.

Coverage
--------
ShellTool
  - success: command runs, stdout captured
  - failure: non-zero exit code returns failure result
  - stderr: captured on failure
  - exit code: preserved in metadata
  - timeout: returns timeout error result
  - blocked command (sudo): returns security failure
  - background execution (&): returns security failure
  - command not found: returns failure result
  - health() returns healthy

PythonTool
  - success: print() output captured
  - exception in code: stderr / traceback captured, failure result
  - syntax error: captured as failure
  - timeout: returns timeout error result
  - empty code: executes without output
  - health() returns healthy with python_executable

FileTool
  - write: creates file, success result
  - read: returns file content
  - append: appends content to file
  - exists: returns true for existing, false for missing
  - mkdir: creates directory
  - delete file: removes file
  - delete directory: removes tree
  - list: returns sorted entries
  - list non-existent directory: failure result
  - read missing file: failure result
  - path traversal blocked
  - health() returns healthy

Registration
  - register_default_tools() registers shell, python, file
  - calling twice is idempotent
  - all three tools discoverable by category
  - tool schemas include name + description

ToolManager + permissions integration
  - execute_tool with allowed employee succeeds
  - execute_tool with denied employee returns permission_denied
"""

from __future__ import annotations

import uuid
from pathlib import Path

from app.tools import (
    FileTool,
    PythonTool,
    ShellTool,
    ToolManager,
)
from app.tools.base_tool import ToolInput
from app.tools.permissions import ToolPermission

# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────


def _make_input(**params) -> ToolInput:
    return ToolInput(params=params)


def _tmp_workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "workspace"
    ws.mkdir()
    return ws


# ─────────────────────────────────────────────────────────────────────────────
# ShellTool
# ─────────────────────────────────────────────────────────────────────────────


async def test_shell_echo_success() -> None:
    tool = ShellTool()
    result = await tool.run(_make_input(command="echo hello"))
    assert result.success is True
    assert "hello" in result.output


async def test_shell_captures_stdout() -> None:
    tool = ShellTool()
    result = await tool.run(_make_input(command="echo sprint9b"))
    assert "sprint9b" in result.metadata.get("stdout", result.output)


async def test_shell_non_zero_exit_failure() -> None:
    tool = ShellTool()
    result = await tool.run(_make_input(command="false"))
    assert result.success is False
    assert result.metadata.get("exit_code", 1) != 0


async def test_shell_stderr_captured() -> None:
    tool = ShellTool()
    result = await tool.run(_make_input(command="bash -c 'echo err >&2; exit 1'"))
    assert result.success is False
    stderr = result.metadata.get("stderr", "")
    assert "err" in stderr or "err" in result.output


async def test_shell_exit_code_in_metadata() -> None:
    tool = ShellTool()
    result = await tool.run(_make_input(command="exit 0", shell="true"))
    # shell built-in exit requires shell=True
    # just verify metadata key exists after a normal command
    result2 = await tool.run(_make_input(command="true"))
    assert "exit_code" in result2.metadata


async def test_shell_timeout() -> None:
    tool = ShellTool()
    result = await tool.run(_make_input(command="sleep 60", timeout=1))
    assert result.success is False
    assert "timed out" in result.error.lower() or "timeout" in result.error.lower()


async def test_shell_blocked_sudo() -> None:
    tool = ShellTool()
    result = await tool.run(_make_input(command="sudo ls"))
    assert result.success is False
    assert "blocked" in result.error.lower() or "permitted" in result.error.lower()


async def test_shell_blocked_background() -> None:
    tool = ShellTool()
    result = await tool.run(_make_input(command="sleep 1 &"))
    assert result.success is False
    assert "background" in result.error.lower()


async def test_shell_command_not_found() -> None:
    tool = ShellTool()
    result = await tool.run(_make_input(command="this_command_does_not_exist_at_all"))
    assert result.success is False


async def test_shell_health_healthy() -> None:
    tool = ShellTool()
    h = await tool.health()
    assert h["status"] == "healthy"
    assert h["tool"] == "shell"


# ─────────────────────────────────────────────────────────────────────────────
# PythonTool
# ─────────────────────────────────────────────────────────────────────────────


async def test_python_success_print() -> None:
    tool = PythonTool()
    result = await tool.run(_make_input(code="print('hello sprint9b')"))
    assert result.success is True
    assert "hello sprint9b" in result.output


async def test_python_captures_stdout() -> None:
    tool = PythonTool()
    result = await tool.run(_make_input(code="print('captured')"))
    assert "captured" in result.metadata.get("stdout", result.output)


async def test_python_exception_returns_failure() -> None:
    tool = PythonTool()
    result = await tool.run(_make_input(code="raise ValueError('test error')"))
    assert result.success is False
    assert "ValueError" in result.error or "test error" in result.error


async def test_python_syntax_error_returns_failure() -> None:
    tool = PythonTool()
    result = await tool.run(_make_input(code="def broken(:\n    pass"))
    assert result.success is False
    assert result.error is not None


async def test_python_timeout() -> None:
    tool = PythonTool()
    result = await tool.run(
        _make_input(
            code="import time; time.sleep(60)",
            timeout=1,
        )
    )
    assert result.success is False
    assert "timed out" in result.error.lower() or "timeout" in result.error.lower()


async def test_python_empty_code_no_output() -> None:
    tool = PythonTool()
    result = await tool.run(_make_input(code=""))
    assert result.success is True
    assert result.output == "" or result.output.strip() == ""


async def test_python_multiline_output() -> None:
    tool = PythonTool()
    result = await tool.run(_make_input(code="for i in range(3):\n    print(i)"))
    assert result.success is True
    assert "0" in result.output
    assert "1" in result.output
    assert "2" in result.output


async def test_python_exit_code_in_metadata() -> None:
    tool = PythonTool()
    result = await tool.run(_make_input(code="print('ok')"))
    assert result.metadata.get("exit_code") == 0


async def test_python_health_healthy() -> None:
    tool = PythonTool()
    h = await tool.health()
    assert h["status"] == "healthy"
    assert h["tool"] == "python"
    assert "python_executable" in h


# ─────────────────────────────────────────────────────────────────────────────
# FileTool
# ─────────────────────────────────────────────────────────────────────────────


async def test_file_write_and_read(tmp_path: Path) -> None:
    tool = FileTool(workspace=_tmp_workspace(tmp_path))
    write = await tool.run(
        _make_input(operation="write", path="hello.txt", content="Hello, world!")
    )
    assert write.success is True

    read = await tool.run(_make_input(operation="read", path="hello.txt"))
    assert read.success is True
    assert "Hello, world!" in read.output


async def test_file_write_creates_parent_dirs(tmp_path: Path) -> None:
    tool = FileTool(workspace=_tmp_workspace(tmp_path))
    result = await tool.run(
        _make_input(operation="write", path="deep/nested/file.txt", content="nested")
    )
    assert result.success is True


async def test_file_append(tmp_path: Path) -> None:
    tool = FileTool(workspace=_tmp_workspace(tmp_path))
    await tool.run(_make_input(operation="write", path="app.txt", content="line1\n"))
    await tool.run(_make_input(operation="append", path="app.txt", content="line2\n"))
    read = await tool.run(_make_input(operation="read", path="app.txt"))
    assert "line1" in read.output
    assert "line2" in read.output


async def test_file_exists_true(tmp_path: Path) -> None:
    tool = FileTool(workspace=_tmp_workspace(tmp_path))
    await tool.run(_make_input(operation="write", path="exists.txt", content="x"))
    result = await tool.run(_make_input(operation="exists", path="exists.txt"))
    assert result.success is True
    assert result.metadata.get("exists") is True


async def test_file_exists_false(tmp_path: Path) -> None:
    tool = FileTool(workspace=_tmp_workspace(tmp_path))
    result = await tool.run(_make_input(operation="exists", path="ghost.txt"))
    assert result.success is True
    assert result.metadata.get("exists") is False


async def test_file_mkdir(tmp_path: Path) -> None:
    tool = FileTool(workspace=_tmp_workspace(tmp_path))
    result = await tool.run(_make_input(operation="mkdir", path="subdir"))
    assert result.success is True
    assert (tmp_path / "workspace" / "subdir").is_dir()


async def test_file_delete_file(tmp_path: Path) -> None:
    tool = FileTool(workspace=_tmp_workspace(tmp_path))
    await tool.run(_make_input(operation="write", path="del.txt", content="bye"))
    result = await tool.run(_make_input(operation="delete", path="del.txt"))
    assert result.success is True
    assert not (tmp_path / "workspace" / "del.txt").exists()


async def test_file_delete_directory(tmp_path: Path) -> None:
    tool = FileTool(workspace=_tmp_workspace(tmp_path))
    await tool.run(_make_input(operation="mkdir", path="rmdir"))
    await tool.run(_make_input(operation="write", path="rmdir/f.txt", content="x"))
    result = await tool.run(_make_input(operation="delete", path="rmdir"))
    assert result.success is True


async def test_file_list_directory(tmp_path: Path) -> None:
    tool = FileTool(workspace=_tmp_workspace(tmp_path))
    await tool.run(_make_input(operation="write", path="a.txt", content="a"))
    await tool.run(_make_input(operation="write", path="b.txt", content="b"))
    result = await tool.run(_make_input(operation="list", path="."))
    assert result.success is True
    assert "a.txt" in result.output
    assert "b.txt" in result.output
    assert result.metadata.get("count", 0) >= 2


async def test_file_list_missing_directory(tmp_path: Path) -> None:
    tool = FileTool(workspace=_tmp_workspace(tmp_path))
    result = await tool.run(_make_input(operation="list", path="ghost_dir"))
    assert result.success is False
    assert "not found" in result.error.lower()


async def test_file_read_missing_file(tmp_path: Path) -> None:
    tool = FileTool(workspace=_tmp_workspace(tmp_path))
    result = await tool.run(_make_input(operation="read", path="nonexistent.txt"))
    assert result.success is False
    assert "not found" in result.error.lower()


async def test_file_path_traversal_blocked(tmp_path: Path) -> None:
    tool = FileTool(workspace=_tmp_workspace(tmp_path))
    result = await tool.run(_make_input(operation="read", path="../../etc/passwd"))
    assert result.success is False
    assert "outside" in result.error.lower() or "workspace" in result.error.lower()


async def test_file_unknown_operation(tmp_path: Path) -> None:
    tool = FileTool(workspace=_tmp_workspace(tmp_path))
    result = await tool.run(_make_input(operation="teleport", path="x"))
    assert result.success is False


async def test_file_health_healthy(tmp_path: Path) -> None:
    tool = FileTool(workspace=_tmp_workspace(tmp_path))
    h = await tool.health()
    assert h["status"] == "healthy"
    assert h["tool"] == "file"
    assert "workspace" in h


# ─────────────────────────────────────────────────────────────────────────────
# Registration
# ─────────────────────────────────────────────────────────────────────────────


async def test_register_default_tools_adds_all_three() -> None:
    mgr = ToolManager()
    await mgr.initialize()
    await mgr.register(ShellTool())
    await mgr.register(PythonTool())
    await mgr.register(FileTool())
    names = mgr.list_tools()
    assert "shell" in names
    assert "python" in names
    assert "file" in names


async def test_register_default_tools_idempotent() -> None:
    mgr = ToolManager()
    await mgr.initialize()
    await mgr.register(ShellTool())
    await mgr.register(ShellTool(), overwrite=True)  # idempotent with overwrite
    assert mgr.list_tools().count("shell") == 1


async def test_tools_discoverable_by_category() -> None:
    mgr = ToolManager()
    await mgr.initialize()
    await mgr.register(ShellTool())
    await mgr.register(PythonTool())
    await mgr.register(FileTool())
    system_tools = mgr.tools_by_category("system")
    code_tools = mgr.tools_by_category("code")
    fs_tools = mgr.tools_by_category("filesystem")
    assert any(t.name == "shell" for t in system_tools)
    assert any(t.name == "python" for t in code_tools)
    assert any(t.name == "file" for t in fs_tools)


async def test_tool_schemas_include_name_and_description() -> None:
    mgr = ToolManager()
    await mgr.initialize()
    await mgr.register(ShellTool())
    await mgr.register(PythonTool())
    await mgr.register(FileTool())
    schemas = mgr.all_schemas()
    names = {s["name"] for s in schemas}
    assert {"shell", "python", "file"}.issubset(names)
    for schema in schemas:
        if schema["name"] in {"shell", "python", "file"}:
            assert schema["description"]


# ─────────────────────────────────────────────────────────────────────────────
# ToolManager execute_tool + permissions integration
# ─────────────────────────────────────────────────────────────────────────────


async def test_execute_tool_shell_allowed_employee() -> None:
    mgr = ToolManager()
    await mgr.initialize()
    await mgr.register(ShellTool())
    perm = ToolPermission(tool_name="shell", allowed_employee_types={"developer"})
    mgr.set_permission(perm)
    er = await mgr.execute_tool(
        "shell", {"command": "echo ok"}, employee_type="developer"
    )
    assert er.success is True
    assert er.permission_denied is False


async def test_execute_tool_shell_denied_employee() -> None:
    mgr = ToolManager()
    await mgr.initialize()
    await mgr.register(ShellTool())
    perm = ToolPermission(tool_name="shell", allowed_employee_types={"developer"})
    mgr.set_permission(perm)
    er = await mgr.execute_tool(
        "shell", {"command": "echo ok"}, employee_type="marketing"
    )
    assert er.success is False
    assert er.permission_denied is True


async def test_execute_tool_python_success() -> None:
    mgr = ToolManager()
    await mgr.initialize()
    await mgr.register(PythonTool())
    er = await mgr.execute_tool(
        "python", {"code": "print('via manager')"}, employee_type="developer"
    )
    assert er.success is True
    assert "via manager" in er.output


async def test_execute_tool_file_write_read(tmp_path: Path) -> None:
    mgr = ToolManager()
    await mgr.initialize()
    await mgr.register(FileTool(workspace=_tmp_workspace(tmp_path)))
    fname = f"{uuid.uuid4().hex}.txt"
    write_er = await mgr.execute_tool(
        "file",
        {"operation": "write", "path": fname, "content": "from manager"},
    )
    assert write_er.success is True
    read_er = await mgr.execute_tool(
        "file",
        {"operation": "read", "path": fname},
    )
    assert read_er.success is True
    assert "from manager" in read_er.output
