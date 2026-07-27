"""ToolCapability — structured metadata model for tool selection.

Each tool exposes a :class:`ToolCapability` instance that describes what it
can do, what inputs it accepts, how fast it is, and which employee types may
use it.  The :class:`ToolSelector` and :class:`ToolRanking` engines consume
this metadata to produce ranked tool recommendations without executing tools.

Classes
-------
InputType          — supported input categories.
OutputType         — supported output categories.
EstimatedCost      — relative resource cost enum.
EstimatedSpeed     — relative latency enum.
ToolCapability     — full metadata model for one tool.

Usage::

    cap = ToolCapability(
        name="shell",
        description="Execute shell commands.",
        capabilities=["command_execution", "system_interaction"],
        supported_inputs=[InputType.TEXT, InputType.PARAMETERS],
        supported_outputs=[OutputType.TEXT, OutputType.STRUCTURED],
        keywords=["shell", "bash", "command", "execute", "run"],
        priority=5,
        estimated_cost=EstimatedCost.LOW,
        estimated_speed=EstimatedSpeed.FAST,
        permission_requirements={"developer", "researcher"},
        confidence_weight=1.0,
    )
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


# ── Enums ─────────────────────────────────────────────────────────────────────


class InputType(str, Enum):
    """Categories of input a tool can accept."""

    TEXT = "text"                    # Natural-language instruction or query
    PARAMETERS = "parameters"        # Structured key-value parameters
    CODE = "code"                    # Source code string
    FILE_PATH = "file_path"          # Filesystem path
    URL = "url"                      # HTTP/HTTPS URL
    BINARY = "binary"                # Raw binary data
    ANY = "any"                      # Accepts any input type


class OutputType(str, Enum):
    """Categories of output a tool can produce."""

    TEXT = "text"                    # Plain text or markdown
    STRUCTURED = "structured"        # JSON / dict payload
    CODE = "code"                    # Source code output
    FILE = "file"                    # Produces or modifies a file
    BOOLEAN = "boolean"              # True/False flag
    STREAM = "stream"                # Progressive/streaming output
    ANY = "any"                      # Can produce any output type


class EstimatedCost(str, Enum):
    """Relative resource cost of invoking a tool.

    Used to prefer cheaper tools when multiple candidates score equally.
    """

    NEGLIGIBLE = "negligible"   # In-memory only, no I/O
    LOW = "low"                 # Light I/O (file read, small computation)
    MEDIUM = "medium"           # Network call or moderate computation
    HIGH = "high"               # Heavy computation or external API
    UNKNOWN = "unknown"


class EstimatedSpeed(str, Enum):
    """Relative latency of a tool invocation.

    Used as a secondary sort key when ranking candidates.
    """

    INSTANT = "instant"     # < 10 ms (pure in-memory)
    FAST = "fast"           # 10 ms – 500 ms (local subprocess / file I/O)
    MODERATE = "moderate"   # 500 ms – 5 s (light network)
    SLOW = "slow"           # 5 s – 30 s (heavier network / LLM call)
    UNKNOWN = "unknown"


# ── Numeric mappings used by ToolRanking ──────────────────────────────────────

_COST_SCORE: dict[EstimatedCost, float] = {
    EstimatedCost.NEGLIGIBLE: 1.0,
    EstimatedCost.LOW:        0.8,
    EstimatedCost.MEDIUM:     0.5,
    EstimatedCost.HIGH:       0.2,
    EstimatedCost.UNKNOWN:    0.5,
}

_SPEED_SCORE: dict[EstimatedSpeed, float] = {
    EstimatedSpeed.INSTANT:  1.0,
    EstimatedSpeed.FAST:     0.8,
    EstimatedSpeed.MODERATE: 0.5,
    EstimatedSpeed.SLOW:     0.2,
    EstimatedSpeed.UNKNOWN:  0.5,
}


def cost_score(cost: EstimatedCost) -> float:
    """Return a 0–1 numeric score for a cost level (higher = cheaper)."""
    return _COST_SCORE.get(cost, 0.5)


def speed_score(speed: EstimatedSpeed) -> float:
    """Return a 0–1 numeric score for a speed level (higher = faster)."""
    return _SPEED_SCORE.get(speed, 0.5)


# ── ToolCapability ────────────────────────────────────────────────────────────


@dataclass
class ToolCapability:
    """Structured metadata that describes a tool's selection characteristics.

    This model is consumed by :class:`~app.tools.tool_selector.ToolSelector`
    and :class:`~app.tools.tool_ranking.ToolRanking` to score and rank tools
    without executing them.

    Attributes:
        name:                   Unique tool identifier — must match
                                :attr:`BaseTool.name`.
        description:            Human-readable purpose (used for keyword
                                extraction and display).
        capabilities:           Machine-readable capability tags, e.g.
                                ``["command_execution", "file_read"]``.
                                Used for direct capability matching.
        supported_inputs:       Input types the tool accepts.
        supported_outputs:      Output types the tool produces.
        keywords:               Lower-cased terms that should trigger this
                                tool when present in a task description.
        priority:               Base selection priority (1–10; higher wins
                                on tie-break).  Default is 5.
        estimated_cost:         Relative resource cost.
        estimated_speed:        Relative latency.
        permission_requirements: Employee types that are *required* to have
                                 access (informational — actual enforcement
                                 is via :class:`ToolPermission`).
        confidence_weight:      Multiplier applied to the raw score before
                                final ranking (0.0–2.0).  Default is 1.0.
        metadata:               Arbitrary extra fields for future extension.
    """

    name: str
    description: str
    capabilities: list[str] = field(default_factory=list)
    supported_inputs: list[InputType] = field(default_factory=list)
    supported_outputs: list[OutputType] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    priority: int = 5
    estimated_cost: EstimatedCost = EstimatedCost.UNKNOWN
    estimated_speed: EstimatedSpeed = EstimatedSpeed.UNKNOWN
    permission_requirements: set[str] = field(default_factory=set)
    confidence_weight: float = 1.0
    metadata: dict[str, Any] = field(default_factory=dict)

    # ── Helpers ───────────────────────────────────────────────────────────────

    def matches_keyword(self, term: str) -> bool:
        """Return ``True`` if *term* appears in this capability's keyword list.

        Comparison is case-insensitive.

        Args:
            term: A single lowercase search term extracted from a task.

        Returns:
            ``True`` if ``term`` is in ``self.keywords``.
        """
        return term.lower() in {k.lower() for k in self.keywords}

    def matches_any_keyword(self, terms: list[str]) -> bool:
        """Return ``True`` if any term in *terms* matches a keyword.

        Args:
            terms: List of lowercase search terms.

        Returns:
            ``True`` if at least one term matches.
        """
        lower_keywords = {k.lower() for k in self.keywords}
        return any(t.lower() in lower_keywords for t in terms)

    def has_capability(self, capability: str) -> bool:
        """Return ``True`` if *capability* is in the declared capability list.

        Case-insensitive comparison.

        Args:
            capability: Capability tag to look up.

        Returns:
            ``True`` if the tag is declared.
        """
        return capability.lower() in {c.lower() for c in self.capabilities}

    def supports_input(self, input_type: InputType) -> bool:
        """Return ``True`` if this tool accepts *input_type*.

        Also returns ``True`` when the tool declares :attr:`InputType.ANY`.

        Args:
            input_type: The input type to check.

        Returns:
            ``True`` if supported.
        """
        if InputType.ANY in self.supported_inputs:
            return True
        return input_type in self.supported_inputs

    def supports_output(self, output_type: OutputType) -> bool:
        """Return ``True`` if this tool produces *output_type*.

        Also returns ``True`` when the tool declares :attr:`OutputType.ANY`.

        Args:
            output_type: The output type to check.

        Returns:
            ``True`` if supported.
        """
        if OutputType.ANY in self.supported_outputs:
            return True
        return output_type in self.supported_outputs

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "name": self.name,
            "description": self.description,
            "capabilities": list(self.capabilities),
            "supported_inputs": [i.value for i in self.supported_inputs],
            "supported_outputs": [o.value for o in self.supported_outputs],
            "keywords": list(self.keywords),
            "priority": self.priority,
            "estimated_cost": self.estimated_cost.value,
            "estimated_speed": self.estimated_speed.value,
            "permission_requirements": sorted(self.permission_requirements),
            "confidence_weight": self.confidence_weight,
            "metadata": self.metadata,
        }

    def __repr__(self) -> str:
        return (
            f"<ToolCapability name={self.name!r} "
            f"priority={self.priority} "
            f"capabilities={self.capabilities}>"
        )
