"""Tools package — dynamic tool registration and dispatch.

Sub-modules
-----------
base_tool.py        BaseTool ABC + ToolParameter / ToolInput / ToolResult / ToolExecutionResult.
tool_registry.py    ToolRegistry — indexed by name, category, and tag.
tool_manager.py     ToolManager — execute pipeline with validation and permissions.
permissions.py      ToolPermission + PermissionDeniedError.
tool_capability.py  ToolCapability model — selection metadata for each tool.
tool_ranking.py     ToolRanking — deterministic score-based ranking engine.
tool_selector.py    ToolSelector — permission-filtered ranked tool selection.
shell_tool.py       ShellTool — safe subprocess execution.
python_tool.py      PythonTool — isolated Python script execution.
file_tool.py        FileTool — safe workspace filesystem operations.
base.py             Sprint 2 BaseTool stub (preserved for compat).

PHASE 2 Addition:
code_generation/    Code generation tools for real file creation and modification.
"""

from app.tools.base_tool import (
    BaseTool,
    ToolExecutionResult,
    ToolInput,
    ToolParameter,
    ToolResult,
)
from app.tools.file_tool import FileTool
from app.tools.permissions import PermissionDeniedError, ToolPermission
from app.tools.python_tool import PythonTool
from app.tools.shell_tool import ShellTool
from app.tools.tool_capability import (
    EstimatedCost,
    EstimatedSpeed,
    InputType,
    OutputType,
    ToolCapability,
)
from app.tools.tool_manager import ToolManager
from app.tools.tool_ranking import RankedCandidate, ToolRanking
from app.tools.tool_registry import ToolRegistry
from app.tools.tool_selector import ToolSelector

# PHASE 2: Import code generation tools
from app.employees.code_generation.code_tools import (
    CreatePythonFileTool,
    CreateTypeScriptFileTool, 
    ModifyFileTool,
    ReadFileTool,
    ListDirectoryTool,
)


def register_default_tools(manager: ToolManager) -> None:
    """Register default tools including PHASE 2 code generation tools with *manager*.

    Uses the registry directly to avoid event-loop conflicts.
    Idempotent — calling this function a second time on a manager that
    already has the tools registered silently skips duplicates.

    Args:
        manager: The :class:`ToolManager` to register the tools into.
    """
    # Original tools
    original_tools = [ShellTool(), PythonTool(), FileTool()]
    
    # PHASE 2: Code generation tools
    code_gen_tools = [
        CreatePythonFileTool(),
        CreateTypeScriptFileTool(),
        ModifyFileTool(),
        ReadFileTool(),
        ListDirectoryTool(),
    ]
    
    all_tools = original_tools + code_gen_tools
    
    for tool in all_tools:
        try:
            manager._registry.add(tool)
        except ValueError:
            pass  # already registered — idempotent


__all__ = [
    # Base
    "BaseTool",
    "ToolInput",
    "ToolParameter",
    "ToolResult",
    "ToolExecutionResult",
    # Permissions
    "ToolPermission",
    "PermissionDeniedError",
    # Registry / Manager
    "ToolRegistry",
    "ToolManager",
    # Capability / Selection
    "ToolCapability",
    "InputType",
    "OutputType",
    "EstimatedCost",
    "EstimatedSpeed",
    "RankedCandidate",
    "ToolRanking",
    "ToolSelector",
    # Concrete tools
    "ShellTool",
    "PythonTool",
    "FileTool",
    # Helpers
    "register_default_tools",
]
