"""BaseTool — production-quality abstract tool interface.

Tools are discrete, named, async-callable capabilities that AI employees
invoke during task execution — analogous to OpenAI function calling or
LangChain tools.

This module supersedes the Sprint 2 stub (``app/tools/base.py``) with
a richer interface that includes:

- Typed parameter schema (JSON Schema compatible).
- Structured result with streaming support marker.
- ``validate()`` hook for pre-execution input validation.
- ``health()`` for per-tool liveness checks.
- Category and tag metadata for tool discovery.

Usage::

    from app.tools.base_tool import BaseTool, ToolInput, ToolResult

    class WebSearchTool(BaseTool):
        name = "web_search"
        description = "Search the web for current information."
        category = "research"
        tags = ["search", "internet"]

        async def run(self, input: ToolInput) -> ToolResult:
            query = input.params.get("query", "")
            # ... perform search ...
            return ToolResult.success(output="results here")

        async def health(self) -> dict:
            return {"status": "healthy", "tool": self.name}
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


# ── Value objects ─────────────────────────────────────────────────────────────


@dataclass
class ToolParameter:
    """Describes a single input parameter for a tool.

    Attributes:
        name:        Parameter name (snake_case).
        type:        JSON Schema type string (``"string"``, ``"integer"``, etc.).
        description: Human-readable parameter description.
        required:    Whether the parameter must be provided.
        default:     Default value if the parameter is omitted.
        enum:        Restrict to one of these values.
    """

    name: str
    type: str = "string"
    description: str = ""
    required: bool = True
    default: Any = None
    enum: list[Any] | None = None

    def to_json_schema(self) -> dict[str, Any]:
        """Serialise to a JSON Schema property dict."""
        schema: dict[str, Any] = {"type": self.type}
        if self.description:
            schema["description"] = self.description
        if self.enum:
            schema["enum"] = self.enum
        if self.default is not None:
            schema["default"] = self.default
        return schema


@dataclass
class ToolInput:
    """Validated input supplied to a tool invocation.

    Attributes:
        params:    Key-value dict of tool parameters.
        metadata:  Caller-supplied context (session_id, trace_id, etc.).
    """

    params: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def get(self, key: str, default: Any = None) -> Any:
        """Convenience accessor for ``params``."""
        return self.params.get(key, default)

    def require(self, key: str) -> Any:
        """Return a required parameter, raising if absent.

        Args:
            key: Parameter name.

        Returns:
            The parameter value.

        Raises:
            ValueError: If the key is not present in ``params``.
        """
        if key not in self.params:
            raise ValueError(f"Required tool parameter '{key}' is missing.")
        return self.params[key]


@dataclass
class ToolResult:
    """Structured result returned by a tool invocation.

    Attributes:
        output:    Primary text/data output.
        success:   Whether the tool completed without error.
        error:     Error message if ``success`` is ``False``.
        data:      Optional structured data (for non-text results).
        metadata:  Auxiliary output metadata.
    """

    output: str
    success: bool = True
    error: str | None = None
    data: Any = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def success_result(cls, output: str, data: Any = None, **metadata: Any) -> "ToolResult":
        """Create a successful result.

        Args:
            output:   Text output.
            data:     Optional structured data.
            **metadata: Additional metadata fields.
        """
        return cls(output=output, success=True, data=data, metadata=metadata)

    @classmethod
    def failure(cls, error: str, **metadata: Any) -> "ToolResult":
        """Create a failure result.

        Args:
            error:     Description of what went wrong.
            **metadata: Additional metadata fields.
        """
        return cls(output="", success=False, error=error, metadata=metadata)


# ── Abstract base ─────────────────────────────────────────────────────────────


class BaseTool(ABC):
    """Abstract base class for all AI employee tools.

    Class attributes
    ----------------
    name:        Unique identifier used to invoke the tool.
    description: Human-readable purpose shown to the AI model.
    category:    Logical grouping (``"research"``, ``"file"``, ``"api"``…).
    tags:        Free-form tags for discovery and filtering.
    parameters:  List of :class:`ToolParameter` defining the input schema.
    """

    name: str = ""
    description: str = ""
    category: str = "general"
    tags: list[str] = []
    parameters: list[ToolParameter] = []

    # ── Core API ──────────────────────────────────────────────────────────────

    @abstractmethod
    async def run(self, input: ToolInput) -> ToolResult:
        """Execute the tool with the given input.

        Args:
            input: Validated :class:`ToolInput` with params and metadata.

        Returns:
            A :class:`ToolResult` describing the outcome.
        """
        ...

    # ── Optional overrides ────────────────────────────────────────────────────

    async def validate(self, params: dict[str, Any]) -> dict[str, Any]:
        """Validate and coerce raw parameters before ``run()`` is called.

        The default implementation checks required parameters and applies
        defaults.  Override to add custom validation logic.

        Args:
            params: Raw parameter dict from the caller.

        Returns:
            Validated and possibly coerced parameters.

        Raises:
            ValueError: If a required parameter is missing.
        """
        result = dict(params)
        for p in self.parameters:
            if p.required and p.name not in result:
                if p.default is not None:
                    result[p.name] = p.default
                else:
                    raise ValueError(
                        f"Tool '{self.name}' requires parameter '{p.name}'."
                    )
        return result

    async def health(self) -> dict[str, Any]:
        """Return a health-check dict for this tool.

        Default implementation returns ``{"status": "healthy"}``; override
        for tools that depend on external services.

        Returns:
            Health status dictionary including at minimum
            ``{"status": "healthy"|"unhealthy", "tool": self.name}``.
        """
        return {"status": "healthy", "tool": self.name}

    # ── Schema ────────────────────────────────────────────────────────────────

    def to_schema(self) -> dict[str, Any]:
        """Serialise the tool definition as a JSON Schema compatible dict.

        The format mirrors OpenAI function-calling schema so it can be
        passed directly to compatible model APIs.

        Returns:
            ``{"name": ..., "description": ..., "parameters": {...}}``
        """
        properties: dict[str, Any] = {}
        required: list[str] = []
        for p in self.parameters:
            properties[p.name] = p.to_json_schema()
            if p.required:
                required.append(p.name)

        return {
            "name": self.name,
            "description": self.description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
            },
        }

    def __repr__(self) -> str:
        return (
            f"<{self.__class__.__name__} "
            f"name={self.name!r} "
            f"category={self.category!r}>"
        )
