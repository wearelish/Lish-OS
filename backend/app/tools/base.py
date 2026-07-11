"""Base tool interface for AI employee callable tools (stub).

Tools are discrete, named, async-callable capabilities that AI employees
can invoke during task execution — similar to OpenAI function calling or
LangChain tools.

This module defines the interface that all tools must implement.
Concrete tools are registered in feature-specific sub-modules.

Usage::

    from app.tools.base import BaseTool, ToolResult

    class WebSearchTool(BaseTool):
        name = "web_search"
        description = "Search the web for current information."

        async def run(self, query: str, **kwargs) -> ToolResult:
            ...
            return ToolResult(output="search results here")
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolResult:
    """Structured result returned by a tool invocation.

    Attributes:
        output:  The primary text/data output of the tool.
        success: Whether the tool completed without error.
        error:   Error message if ``success`` is ``False``.
        metadata: Optional dictionary of auxiliary data.
    """

    output: str
    success: bool = True
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class BaseTool(ABC):
    """Abstract base class for all AI employee tools.

    Subclass and implement ``run()`` to create a concrete tool.

    Class attributes:
        name:        Unique identifier string used to invoke this tool.
        description: Human-readable description exposed to the AI model.
    """

    name: str = ""
    description: str = ""

    @abstractmethod
    async def run(self, **kwargs: Any) -> ToolResult:
        """Execute the tool with the provided keyword arguments.

        Args:
            **kwargs: Tool-specific input parameters.

        Returns:
            A :class:`ToolResult` describing the outcome.
        """
        ...

    def __repr__(self) -> str:
        return f"<Tool name={self.name!r}>"
