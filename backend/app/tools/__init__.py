"""Tools package — dynamic tool registration and dispatch.

Sub-modules
-----------
base_tool.py    BaseTool ABC + ToolParameter / ToolInput / ToolResult.
tool_registry.py ToolRegistry — indexed by name, category, and tag.
tool_manager.py  ToolManager — execute pipeline with validation.
base.py          Sprint 2 BaseTool stub (preserved for compat).

Public API::

    from app.tools import BaseTool, ToolInput, ToolResult
    from app.tools import ToolRegistry, ToolManager
"""

from app.tools.base_tool import BaseTool, ToolInput, ToolParameter, ToolResult
from app.tools.tool_manager import ToolManager
from app.tools.tool_registry import ToolRegistry

__all__ = [
    "BaseTool",
    "ToolInput",
    "ToolParameter",
    "ToolResult",
    "ToolRegistry",
    "ToolManager",
]
