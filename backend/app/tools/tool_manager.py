"""ToolManager — dynamic tool registration and dispatch.

The ToolManager owns the global ToolRegistry and provides the
execution pipeline for tool calls:

1. Resolve the tool by name.
2. Validate the provided parameters.
3. Construct a :class:`ToolInput`.
4. Call ``tool.run(input)``.
5. Return the :class:`ToolResult`.

Usage::

    tm = ToolManager()
    await tm.initialize()
    await tm.register(WebSearchTool())

    result = await tm.execute("web_search", {"query": "LLM benchmarks"})
"""

from __future__ import annotations

from typing import Any

from app.core.logging import get_logger
from app.tools.base_tool import BaseTool, ToolInput, ToolResult
from app.tools.tool_registry import ToolRegistry

logger = get_logger(__name__)


class ToolManager:
    """Manages tool registration and dispatches tool invocations.

    The ToolManager wraps a :class:`ToolRegistry` and adds the execution
    pipeline with logging, validation, and error handling.
    """

    def __init__(self) -> None:
        self._registry = ToolRegistry(name="global")
        self._initialized = False

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def initialize(self) -> None:
        """Prepare the manager for tool registration and execution."""
        self._initialized = True
        logger.info("tool manager initialized")

    async def shutdown(self) -> None:
        """Perform any teardown required by registered tools."""
        logger.info("tool manager shutting down", count=len(self._registry))
        self._initialized = False

    # ── Registration ──────────────────────────────────────────────────────────

    async def register(self, tool: BaseTool, *, overwrite: bool = False) -> None:
        """Register a tool with the global registry.

        Args:
            tool:      A :class:`BaseTool` implementation.
            overwrite: Replace an existing tool with the same name.
        """
        self._registry.add(tool, overwrite=overwrite)

    async def unregister(self, name: str) -> None:
        """Remove a tool from the registry.

        Args:
            name: The tool's unique name.
        """
        self._registry.remove(name)

    # ── Execution ─────────────────────────────────────────────────────────────

    async def execute(
        self,
        tool_name: str,
        params: dict[str, Any] | None = None,
        *,
        metadata: dict[str, Any] | None = None,
    ) -> ToolResult:
        """Execute a registered tool by name.

        Full pipeline:
        1. Resolve tool from registry.
        2. Validate / coerce parameters via ``tool.validate()``.
        3. Construct a :class:`ToolInput`.
        4. Call ``tool.run(input)``.
        5. Log and return the result.

        Args:
            tool_name: Unique name of the tool to invoke.
            params:    Input parameters (raw dict).
            metadata:  Optional caller metadata (session_id, trace_id, …).

        Returns:
            :class:`ToolResult` from the tool.
        """
        params = params or {}
        metadata = metadata or {}

        try:
            tool = self._registry.get(tool_name)
        except KeyError:
            logger.warning("tool not found", tool=tool_name)
            return ToolResult.failure(
                f"Tool '{tool_name}' is not registered.",
                tool=tool_name,
            )

        try:
            validated_params = await tool.validate(params)
        except ValueError as exc:
            logger.warning(
                "tool parameter validation failed",
                tool=tool_name,
                error=str(exc),
            )
            return ToolResult.failure(str(exc), tool=tool_name)

        tool_input = ToolInput(params=validated_params, metadata=metadata)

        logger.info("executing tool", tool=tool_name, params=list(validated_params))
        try:
            result = await tool.run(tool_input)
        except Exception as exc:
            logger.error(
                "tool execution error",
                tool=tool_name,
                error=str(exc),
                exc_info=True,
            )
            return ToolResult.failure(
                f"Tool '{tool_name}' raised an unexpected error: {exc}",
                tool=tool_name,
            )

        logger.info(
            "tool execution completed",
            tool=tool_name,
            success=result.success,
        )
        return result

    # ── Introspection ─────────────────────────────────────────────────────────

    def list_tools(self) -> list[str]:
        """Return sorted names of all registered tools."""
        return self._registry.list_names()

    def get_tool(self, name: str) -> BaseTool:
        """Return a registered tool by name.

        Args:
            name: Tool name.

        Returns:
            :class:`BaseTool` instance.

        Raises:
            KeyError: If not found.
        """
        return self._registry.get(name)

    def tools_by_category(self, category: str) -> list[BaseTool]:
        """Return all tools in a category."""
        return self._registry.by_category(category)

    def tools_by_tag(self, tag: str) -> list[BaseTool]:
        """Return all tools with a specific tag."""
        return self._registry.by_tag(tag)

    def all_schemas(self) -> list[dict[str, Any]]:
        """Return JSON Schema dicts for all registered tools.

        Useful for building the tools list passed to an AI model.

        Returns:
            List of tool schema dicts.
        """
        return [t.to_schema() for t in self._registry.all_tools()]

    async def health(self) -> dict[str, Any]:
        """Aggregate health reports from all registered tools.

        Returns:
            ``{tool_name: health_dict, ...}``
        """
        result: dict[str, Any] = {}
        for tool in self._registry.all_tools():
            try:
                result[tool.name] = await tool.health()
            except Exception as exc:
                result[tool.name] = {"status": "unhealthy", "error": str(exc)}
        return result

    def __repr__(self) -> str:
        return f"<ToolManager tools={self._registry.list_names()}>"
