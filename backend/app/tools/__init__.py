"""Tools package — callable tool definitions for AI employees (future).

Tools are discrete capabilities (web search, file read, API call) that
AI employees can invoke during task execution.  No tools are implemented
in Sprint 2; this package defines the interface only.

Public API::

    from app.tools import BaseTool, ToolResult

    class MyTool(BaseTool):
        name = "my_tool"
        description = "Does something useful."

        async def run(self, **kwargs) -> ToolResult:
            return ToolResult(output="result")
"""

from app.tools.base import BaseTool, ToolResult

__all__ = ["BaseTool", "ToolResult"]
