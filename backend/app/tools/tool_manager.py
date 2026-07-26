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

import time
from typing import Any

from app.core.logging import get_logger
from app.tools.base_tool import BaseTool, ToolExecutionResult, ToolInput, ToolResult
from app.tools.permissions import PermissionDeniedError, ToolPermission
from app.tools.tool_registry import ToolRegistry

logger = get_logger(__name__)


class ToolManager:
    """Manages tool registration and dispatches tool invocations.

    The ToolManager wraps a :class:`ToolRegistry` and adds the execution
    pipeline with logging, validation, and error handling.
    """

    def __init__(self) -> None:
        self._registry = ToolRegistry(name="global")
        self._permissions: dict[str, ToolPermission] = {}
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

    # ── Permission management ─────────────────────────────────────────────────

    def set_permission(self, permission: ToolPermission) -> None:
        """Register or replace the permission rule for a tool.

        Args:
            permission: A :class:`~app.tools.permissions.ToolPermission`
                        governing who may invoke ``permission.tool_name``.
        """
        self._permissions[permission.tool_name] = permission
        logger.info(
            "tool permission set",
            tool=permission.tool_name,
            allowed=sorted(permission.allowed_employee_types),
            denied=sorted(permission.denied_employee_types),
        )

    def get_permission(self, tool_name: str) -> ToolPermission | None:
        """Return the permission rule for a tool, or ``None`` if unrestricted.

        Args:
            tool_name: The tool to look up.

        Returns:
            :class:`~app.tools.permissions.ToolPermission` or ``None``.
        """
        return self._permissions.get(tool_name)

    def remove_permission(self, tool_name: str) -> None:
        """Remove any permission rule for a tool, making it unrestricted.

        Args:
            tool_name: The tool whose permission rule should be deleted.
        """
        self._permissions.pop(tool_name, None)
        logger.debug("tool permission removed", tool=tool_name)

    def check_permission(self, tool_name: str, employee_type: str) -> None:
        """Validate that ``employee_type`` may invoke ``tool_name``.

        If no permission rule exists for the tool, access is allowed.

        Args:
            tool_name:     The tool being requested.
            employee_type: The requesting employee type.

        Raises:
            PermissionDeniedError: If the employee type is not permitted.
        """
        perm = self._permissions.get(tool_name)
        if perm is not None:
            perm.check(employee_type)

    # ── Structured execution with permissions and timing ──────────────────────

    async def execute_tool(
        self,
        tool_name: str,
        params: dict[str, Any] | None = None,
        *,
        employee_type: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ToolExecutionResult:
        """Execute a tool with permission validation and structured timing.

        Full pipeline:
        1. Record start time.
        2. Resolve tool from registry — return ``not_found`` result if absent.
        3. Check permissions for ``employee_type`` if a rule exists.
        4. Validate / coerce parameters via ``tool.validate()``.
        5. Call ``tool.run(input)``.
        6. Wrap in :class:`~app.tools.base_tool.ToolExecutionResult` with
           timing, attribution, and merged metadata.
        7. Log the outcome.

        Unlike the existing :meth:`execute` method, this method:
        - Accepts an ``employee_type`` for permission validation.
        - Returns :class:`~app.tools.base_tool.ToolExecutionResult` instead
          of :class:`~app.tools.base_tool.ToolResult`.
        - Always captures wall-clock execution time.
        - Distinguishes permission denials from runtime errors.

        Args:
            tool_name:     Unique name of the tool to invoke.
            params:        Raw input parameters.
            employee_type: Employee type requesting the tool (``None`` = no
                           permission check performed).
            metadata:      Optional caller metadata forwarded to the tool.

        Returns:
            :class:`~app.tools.base_tool.ToolExecutionResult` describing
            the outcome in full detail.
        """
        params = params or {}
        metadata = metadata or {}
        t0 = time.monotonic()

        # ── Step 1: Resolve tool ──────────────────────────────────────────────
        tool = self._registry.get_or_none(tool_name)
        if tool is None:
            elapsed = (time.monotonic() - t0) * 1000
            logger.warning(
                "execute_tool: tool not found",
                tool=tool_name,
                employee_type=employee_type,
            )
            return ToolExecutionResult.not_found(
                tool_name=tool_name,
                employee_type=employee_type,
                execution_time_ms=elapsed,
            )

        # ── Step 2: Permission check ──────────────────────────────────────────
        if employee_type is not None:
            perm = self._permissions.get(tool_name)
            if perm is not None:
                try:
                    perm.check(employee_type)
                except PermissionDeniedError as exc:
                    elapsed = (time.monotonic() - t0) * 1000
                    logger.warning(
                        "execute_tool: permission denied",
                        tool=tool_name,
                        employee_type=employee_type,
                        reason=exc.reason,
                    )
                    return ToolExecutionResult.denied(
                        tool_name=tool_name,
                        employee_type=employee_type,
                        reason=exc.reason,
                        execution_time_ms=elapsed,
                    )

        # ── Step 3: Validate parameters ───────────────────────────────────────
        try:
            validated_params = await tool.validate(params)
        except ValueError as exc:
            elapsed = (time.monotonic() - t0) * 1000
            logger.warning(
                "execute_tool: validation failed",
                tool=tool_name,
                employee_type=employee_type,
                error=str(exc),
            )
            raw_fail = ToolResult.failure(str(exc), tool=tool_name)
            return ToolExecutionResult.from_tool_result(
                raw_fail,
                tool_name=tool_name,
                employee_type=employee_type,
                execution_time_ms=elapsed,
                extra_metadata=metadata,
            )

        # ── Step 4: Execute ───────────────────────────────────────────────────
        tool_input = ToolInput(params=validated_params, metadata=metadata)
        logger.info(
            "execute_tool: starting",
            tool=tool_name,
            employee_type=employee_type,
            params=list(validated_params),
        )
        try:
            raw_result = await tool.run(tool_input)
        except Exception as exc:
            elapsed = (time.monotonic() - t0) * 1000
            logger.error(
                "execute_tool: runtime error",
                tool=tool_name,
                employee_type=employee_type,
                error=str(exc),
                exc_info=True,
            )
            raw_fail = ToolResult.failure(
                f"Tool '{tool_name}' raised an unexpected error: {exc}",
                tool=tool_name,
            )
            return ToolExecutionResult.from_tool_result(
                raw_fail,
                tool_name=tool_name,
                employee_type=employee_type,
                execution_time_ms=elapsed,
                extra_metadata=metadata,
            )

        # ── Step 5: Wrap and return ───────────────────────────────────────────
        elapsed = (time.monotonic() - t0) * 1000
        exec_result = ToolExecutionResult.from_tool_result(
            raw_result,
            tool_name=tool_name,
            employee_type=employee_type,
            execution_time_ms=elapsed,
            extra_metadata=metadata,
        )
        logger.info(
            "execute_tool: completed",
            tool=tool_name,
            employee_type=employee_type,
            success=exec_result.success,
            execution_time_ms=round(elapsed, 1),
        )
        return exec_result

    def __repr__(self) -> str:
        return f"<ToolManager tools={self._registry.list_names()}>"
