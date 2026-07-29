"""ToolRegistry — declarative tool registration with metadata indexing.

The ToolRegistry stores :class:`BaseTool` instances keyed by name and
provides category-based and tag-based lookup so the ToolManager can
efficiently find the right tool for a given task.

Design
------
- Tools are stored by name (unique per registry).
- Secondary indices: by category and by tag.
- Immutable after ``freeze()`` is called (optional safety guard).

Usage::

    registry = ToolRegistry()
    registry.add(WebSearchTool())
    registry.add(FileReadTool())

    search_tools = registry.by_category("research")   # [WebSearchTool]
    tagged = registry.by_tag("internet")               # [WebSearchTool]
    tool = registry.get("web_search")
"""

from __future__ import annotations

from collections import defaultdict

from app.core.logging import get_logger
from app.tools.base_tool import BaseTool

logger = get_logger(__name__)


class ToolRegistry:
    """Stores and indexes registered tools.

    Args:
        name: Optional label for this registry (useful when multiple
              registries coexist, e.g. per-employee).
    """

    def __init__(self, name: str = "default") -> None:
        self._name = name
        self._tools: dict[str, BaseTool] = {}
        self._by_category: dict[str, list[str]] = defaultdict(list)
        self._by_tag: dict[str, list[str]] = defaultdict(list)
        self._frozen = False

    # ── Registration ──────────────────────────────────────────────────────────

    def add(self, tool: BaseTool, *, overwrite: bool = False) -> None:
        """Register a tool.

        Args:
            tool:      A :class:`BaseTool` instance.
            overwrite: Replace an existing tool with the same name.

        Raises:
            RuntimeError: If the registry has been frozen.
            ValueError:   If ``tool.name`` is taken and ``overwrite=False``.
            ValueError:   If ``tool.name`` is empty.
        """
        if self._frozen:
            raise RuntimeError(
                f"ToolRegistry '{self._name}' is frozen and cannot accept new tools."
            )
        if not tool.name:
            raise ValueError("Tool must have a non-empty 'name' attribute.")
        if tool.name in self._tools and not overwrite:
            raise ValueError(
                f"Tool '{tool.name}' is already registered in registry '{self._name}'. "
                "Pass overwrite=True to replace it."
            )

        # Remove old index entries if overwriting
        if tool.name in self._tools:
            self._deindex(tool.name)

        self._tools[tool.name] = tool
        self._index(tool)
        logger.info(
            "tool registered",
            tool=tool.name,
            category=tool.category,
            registry=self._name,
        )

    def remove(self, name: str) -> None:
        """Remove a tool from the registry.

        Args:
            name: The tool's unique name.

        Raises:
            KeyError: If the tool is not registered.
        """
        if name not in self._tools:
            raise KeyError(
                f"Tool '{name}' is not registered in registry '{self._name}'."
            )
        self._deindex(name)
        del self._tools[name]
        logger.info("tool removed", tool=name, registry=self._name)

    def freeze(self) -> None:
        """Prevent further modifications to this registry.

        Useful for production deployments where tools should not change
        at runtime.
        """
        self._frozen = True
        logger.info("tool registry frozen", registry=self._name, count=len(self._tools))

    # ── Retrieval ─────────────────────────────────────────────────────────────

    def get(self, name: str) -> BaseTool:
        """Return a tool by exact name.

        Args:
            name: The tool's unique name.

        Returns:
            The :class:`BaseTool` instance.

        Raises:
            KeyError: If not found.
        """
        if name not in self._tools:
            available = list(self._tools)
            raise KeyError(
                f"Tool '{name}' not found in registry '{self._name}'. "
                f"Available: {available}"
            )
        return self._tools[name]

    def get_or_none(self, name: str) -> BaseTool | None:
        """Return a tool by name, or ``None`` if not found."""
        return self._tools.get(name)

    def by_category(self, category: str) -> list[BaseTool]:
        """Return all tools in a category.

        Args:
            category: Category label to filter on.

        Returns:
            List of matching :class:`BaseTool` instances.
        """
        names = self._by_category.get(category, [])
        return [self._tools[n] for n in names if n in self._tools]

    def by_tag(self, tag: str) -> list[BaseTool]:
        """Return all tools tagged with a given string.

        Args:
            tag: Tag string to filter on.

        Returns:
            List of matching :class:`BaseTool` instances.
        """
        names = self._by_tag.get(tag, [])
        return [self._tools[n] for n in names if n in self._tools]

    # ── Introspection ─────────────────────────────────────────────────────────

    def list_names(self) -> list[str]:
        """Return sorted list of all registered tool names."""
        return sorted(self._tools)

    def list_categories(self) -> list[str]:
        """Return sorted list of all categories in use."""
        return sorted(self._by_category)

    def all_tools(self) -> list[BaseTool]:
        """Return all registered tools."""
        return list(self._tools.values())

    def capabilities(self) -> list[ToolCapability]:
        """Return a :class:`~app.tools.tool_capability.ToolCapability` for every
        registered tool.

        Tools that define a ``capability`` class attribute return it directly.
        All others receive an auto-generated capability derived from their
        ``name``, ``description``, ``category``, and ``tags``.

        Returns:
            List of :class:`ToolCapability` instances, one per registered tool.
        """
        from app.tools.tool_capability import (
            EstimatedCost,
            EstimatedSpeed,
            InputType,
            OutputType,
            ToolCapability,
        )

        result: list[ToolCapability] = []
        for tool in self._tools.values():
            # Prefer an explicitly declared capability attribute
            cap = getattr(tool, "capability", None)
            if isinstance(cap, ToolCapability):
                result.append(cap)
            else:
                # Auto-generate from BaseTool metadata
                result.append(
                    ToolCapability(
                        name=tool.name,
                        description=tool.description,
                        capabilities=[tool.category],
                        supported_inputs=[InputType.PARAMETERS],
                        supported_outputs=[OutputType.TEXT],
                        keywords=sorted({tool.name, tool.category} | set(tool.tags)),
                        priority=5,
                        estimated_cost=EstimatedCost.UNKNOWN,
                        estimated_speed=EstimatedSpeed.UNKNOWN,
                    )
                )
        return result

    def capability_for(self, name: str) -> ToolCapability:
        """Return the :class:`~app.tools.tool_capability.ToolCapability` for a
        specific tool.

        Args:
            name: Unique tool name.

        Returns:
            :class:`ToolCapability` for the named tool.

        Raises:
            KeyError: If the tool is not registered.
        """
        # Ensure tool exists (raises KeyError if not)
        _ = self.get(name)
        caps = {c.name: c for c in self.capabilities()}
        return caps[name]

    def __len__(self) -> int:
        return len(self._tools)

    def __contains__(self, name: str) -> bool:
        return name in self._tools

    def __repr__(self) -> str:
        return (
            f"<ToolRegistry name={self._name!r} "
            f"count={len(self._tools)} "
            f"frozen={self._frozen}>"
        )

    # ── Private helpers ───────────────────────────────────────────────────────

    def _index(self, tool: BaseTool) -> None:
        """Add tool to secondary indices."""
        self._by_category[tool.category].append(tool.name)
        for tag in tool.tags:
            self._by_tag[tag].append(tool.name)

    def _deindex(self, name: str) -> None:
        """Remove tool from secondary indices."""
        tool = self._tools[name]
        cat_list = self._by_category.get(tool.category, [])
        if name in cat_list:
            cat_list.remove(name)
        for tag in tool.tags:
            tag_list = self._by_tag.get(tag, [])
            if name in tag_list:
                tag_list.remove(name)
