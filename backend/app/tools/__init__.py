"""Tools package — dynamic tool registration and dispatch.

Sub-modules
-----------
base_tool.py    BaseTool ABC + ToolParameter / ToolInput / ToolResult / ToolExecutionResult.
tool_registry.py ToolRegistry — indexed by name, category, and tag.
tool_manager.py  ToolManager — execute pipeline with validation and permissions.
permissions.py   ToolPermission + PermissionDeniedError.
shell_tool.py    ShellTool — safe subprocess execution.
python_tool.py   PythonTool — isolated Python script execution.
file_tool.py     FileTool — safe workspace filesystem operations.
base.py          Sprint 2 BaseTool stub (preserved for compat).

Public API::

    from app.tools import BaseTool, ToolInput, ToolResult, ToolExecutionResult
    from app.tools import ToolRegistry, ToolManager
    from app.tools import ToolPermission, PermissionDeniedError
    from app.tools import ShellTool, PythonTool, FileTool
    from app.tools import register_default_tools
"""

from app.tools.base_tool import BaseTool, ToolExecutionResult, ToolInput, ToolParameter, ToolResult
from app.tools.file_tool import FileTool
from app.tools.permissions import PermissionDeniedError, ToolPermission
from app.tools.python_tool import PythonTool
from app.tools.shell_tool import ShellTool
from app.tools.tool_manager import ToolManager
from app.tools.tool_registry import ToolRegistry


def register_default_tools(manager: ToolManager) -> None:
    """Register ShellTool, PythonTool, and FileTool with *manager* synchronously.

    Uses the registry directly to avoid event-loop conflicts.
    Idempotent — calling this function a second time on a manager that
    already has the tools registered silently skips duplicates.

    Args:
        manager: The :class:`ToolManager` to register the tools into.
    """
    for tool in (ShellTool(), PythonTool(), FileTool()):
        try:
            manager._registry.add(tool)
        except ValueError:
            pass  # already registered — idempotent


__all__ = [
    "BaseTool",
    "ToolInput",
    "ToolParameter",
    "ToolResult",
    "ToolExecutionResult",
    "ToolPermission",
    "PermissionDeniedError",
    "ToolRegistry",
    "ToolManager",
    "ShellTool",
    "PythonTool",
    "FileTool",
    "register_default_tools",
]
