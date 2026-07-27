"""GoalInterpreter — classifies and analyses a software engineering goal.

The GoalInterpreter is the first stage of the Autonomous Engineering Pipeline.
It receives a raw natural-language goal string and produces a structured
:class:`GoalInterpretation` that downstream components use for planning,
agent selection, and time estimation.

Classification is keyword-based (deterministic, no LLM dependency) so it
works even when no runtime is available.

Supported categories
--------------------
BUG            — defect reports, crash fixes, error corrections
FEATURE        — new capabilities, enhancements, integrations
REFACTOR       — code quality, restructuring, cleanup
TESTING        — new tests, coverage, test infrastructure
DOCUMENTATION  — docs, comments, READMEs, changelogs
PERFORMANCE    — speed, memory, latency, profiling
SECURITY       — auth, vulnerabilities, secrets, CVEs
MAINTENANCE    — dependencies, upgrades, CI/CD, housekeeping

Complexity tiers
----------------
TRIVIAL   → 1 agent,  ~15 min
LOW       → 2 agents, ~30 min
MEDIUM    → 3 agents, ~60 min
HIGH      → 4 agents, ~120 min
CRITICAL  → 5 agents, ~240 min
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)


# ── Enums ─────────────────────────────────────────────────────────────────────


class GoalCategory(StrEnum):
    """Classification of a software engineering goal."""

    BUG = "BUG"
    FEATURE = "FEATURE"
    REFACTOR = "REFACTOR"
    TESTING = "TESTING"
    DOCUMENTATION = "DOCUMENTATION"
    PERFORMANCE = "PERFORMANCE"
    SECURITY = "SECURITY"
    MAINTENANCE = "MAINTENANCE"


class ComplexityLevel(StrEnum):
    """Estimated complexity / effort tier."""

    TRIVIAL = "TRIVIAL"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


# ── Keyword maps ──────────────────────────────────────────────────────────────

# Each entry: (category, frozenset of lowercase keywords).
# Evaluated in priority order — first match wins.
_CATEGORY_KEYWORDS: list[tuple[GoalCategory, frozenset[str]]] = [
    (
        GoalCategory.SECURITY,
        frozenset(
            {
                "security",
                "vulnerability",
                "cve",
                "exploit",
                "injection",
                "sql injection",
                "xss",
                "csrf",
                "auth",
                "authentication",
                "authorization",
                "permission",
                "secret",
                "token",
                "sanitize",
                "sanitise",
                "encrypt",
                "encryption",
                "hash",
                "bcrypt",
                "jwt",
                "oauth",
                "penetration",
                "pentest",
                "audit security",
            }
        ),
    ),
    (
        GoalCategory.BUG,
        frozenset(
            {
                "bug",
                "fix",
                "crash",
                "error",
                "exception",
                "traceback",
                "broken",
                "incorrect",
                "wrong",
                "issue",
                "problem",
                "defect",
                "regression",
                "null pointer",
                "type error",
                "attribute error",
                "key error",
                "index error",
                "import error",
                "assertion error",
                "not working",
                "fails",
                "failure",
                "patch",
            }
        ),
    ),
    (
        GoalCategory.TESTING,
        frozenset(
            {
                "test",
                "tests",
                "testing",
                "unit test",
                "integration test",
                "end-to-end",
                "e2e",
                "tdd",
                "test coverage",
                "coverage",
                "pytest",
                "jest",
                "mock",
                "fixture",
                "assert",
                "spec",
                "test suite",
                "test case",
                "bdd",
                "acceptance test",
            }
        ),
    ),
    (
        GoalCategory.PERFORMANCE,
        frozenset(
            {
                "performance",
                "slow",
                "speed",
                "latency",
                "throughput",
                "optimize",
                "optimise",
                "profil",
                "benchmark",
                "memory",
                "cpu",
                "cache",
                "index",
                "query optimiz",
                "bottleneck",
                "n+1",
                "database performance",
                "response time",
                "load time",
            }
        ),
    ),
    (
        GoalCategory.DOCUMENTATION,
        frozenset(
            {
                "document",
                "documentation",
                "docstring",
                "readme",
                "docs",
                "comment",
                "changelog",
                "jsdoc",
                "sphinx",
                "openapi",
                "swagger",
                "wiki",
                "guide",
                "tutorial",
                "annotate",
                "type hint",
                "type annotation",
                "api doc",
            }
        ),
    ),
    (
        GoalCategory.REFACTOR,
        frozenset(
            {
                "refactor",
                "refactoring",
                "restructure",
                "reorganize",
                "reorganise",
                "clean",
                "cleanup",
                "clean up",
                "simplify",
                "extract",
                "rename",
                "move",
                "decouple",
                "modularize",
                "dry",
                "solid",
                "design pattern",
                "technical debt",
                "code smell",
                "remove duplication",
            }
        ),
    ),
    (
        GoalCategory.MAINTENANCE,
        frozenset(
            {
                "upgrade",
                "update",
                "dependency",
                "dependencies",
                "version",
                "library",
                "package",
                "npm",
                "pip",
                "pypi",
                "deprecat",
                "migrate",
                "migration",
                "ci",
                "cd",
                "pipeline",
                "github actions",
                "docker",
                "dockerfile",
                "kubernetes",
                "housekeeping",
                "cleanup",
                "maintenance",
            }
        ),
    ),
    (
        GoalCategory.FEATURE,
        frozenset(
            {
                "implement",
                "add",
                "create",
                "build",
                "develop",
                "new",
                "feature",
                "capability",
                "integration",
                "support",
                "enable",
                "introduce",
                "extend",
                "enhance",
                "improve",
            }
        ),
    ),
]

# Complexity signals — each matched signal adds weight.
# (pattern/keyword, weight)
_COMPLEXITY_SIGNALS: list[tuple[str, int]] = [
    # Scope modifiers — narrow
    (r"\bsimple\b", -2),
    (r"\bbasic\b", -1),
    (r"\bquick\b", -1),
    (r"\bminor\b", -1),
    (r"\bsmall\b", -1),
    (r"\btrivial\b", -3),
    # Scope modifiers — wide
    (r"\bcomplete\b", 2),
    (r"\bfull\b", 2),
    (r"\bentire\b", 3),
    (r"\bcomprehensive\b", 3),
    (r"\bmajor\b", 3),
    (r"\boverhaul\b", 4),
    (r"\breach\b", 2),
    # Multi-component hints
    (r"\ball\b", 2),
    (r"\bevery\b", 2),
    (r"\bsystem\b", 1),
    (r"\barchitectur", 2),
    (r"\bmodule\b", 1),
    (r"\bservice\b", 1),
    # Technology hints
    (r"\bapi\b", 1),
    (r"\bdatabase\b", 1),
    (r"\bauth", 1),
    (r"\btest", 1),
    (r"\bdeploy", 1),
    # Explicit complexity words
    (r"\bcomplex\b", 3),
    (r"\badvanced\b", 2),
    (r"\bcritical\b", 3),
]

# Category → default recommended agent types
_CATEGORY_AGENTS: dict[GoalCategory, list[str]] = {
    GoalCategory.BUG: ["researcher", "developer", "ceo"],
    GoalCategory.FEATURE: ["researcher", "developer", "developer", "ceo"],
    GoalCategory.REFACTOR: ["researcher", "developer", "ceo"],
    GoalCategory.TESTING: ["researcher", "developer", "ceo"],
    GoalCategory.DOCUMENTATION: ["researcher", "developer", "ceo"],
    GoalCategory.PERFORMANCE: ["researcher", "developer", "developer", "ceo"],
    GoalCategory.SECURITY: ["researcher", "developer", "developer", "ceo"],
    GoalCategory.MAINTENANCE: ["researcher", "developer", "ceo"],
}

# Complexity tier → (min_agents, estimated_minutes)
_COMPLEXITY_TABLE: dict[ComplexityLevel, tuple[int, int]] = {
    ComplexityLevel.TRIVIAL: (1, 15),
    ComplexityLevel.LOW: (2, 30),
    ComplexityLevel.MEDIUM: (3, 60),
    ComplexityLevel.HIGH: (4, 120),
    ComplexityLevel.CRITICAL: (5, 240),
}


# ── Value object ──────────────────────────────────────────────────────────────


@dataclass
class GoalInterpretation:
    """Structured result of goal analysis.

    Attributes:
        goal:                   The original goal string (normalised).
        category:               Classified engineering category.
        complexity:             Estimated complexity tier.
        required_agents:        Recommended agent type list (ordered).
        estimated_duration_min: Estimated execution time in minutes.
        keywords_matched:       Keywords that drove classification.
        complexity_score:       Raw numeric complexity score.
        metadata:               Arbitrary extra context.
    """

    goal: str
    category: GoalCategory
    complexity: ComplexityLevel
    required_agents: list[str]
    estimated_duration_min: int
    keywords_matched: list[str] = field(default_factory=list)
    complexity_score: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "goal": self.goal,
            "category": self.category.value,
            "complexity": self.complexity.value,
            "required_agents": self.required_agents,
            "estimated_duration_min": self.estimated_duration_min,
            "keywords_matched": self.keywords_matched,
            "complexity_score": self.complexity_score,
            "metadata": self.metadata,
        }


# ── GoalInterpreter ───────────────────────────────────────────────────────────


class GoalInterpreter:
    """Classifies a software engineering goal and estimates execution requirements.

    Stateless — each call to :meth:`interpret` is independent.

    Usage::

        interpreter = GoalInterpreter()
        interpretation = interpreter.interpret("Fix the login crash on mobile")
        # GoalCategory.BUG, ComplexityLevel.LOW, ...
    """

    def interpret(self, goal: str) -> GoalInterpretation:
        """Classify and analyse a software engineering goal.

        Args:
            goal: Natural-language goal description.

        Returns:
            A :class:`GoalInterpretation` with full classification.

        Raises:
            ValueError: If ``goal`` is empty or whitespace-only.
        """
        goal = goal.strip()
        if not goal:
            raise ValueError("goal must not be empty.")

        normalised = goal.lower()
        category, keywords_matched = self._classify(normalised)
        complexity, score = self._estimate_complexity(normalised)
        agents = self._select_agents(category, complexity)
        duration = self._estimate_duration(complexity)

        interpretation = GoalInterpretation(
            goal=goal,
            category=category,
            complexity=complexity,
            required_agents=agents,
            estimated_duration_min=duration,
            keywords_matched=keywords_matched,
            complexity_score=score,
            metadata={"normalised": normalised},
        )

        logger.info(
            "goal interpreted",
            category=category.value,
            complexity=complexity.value,
            agents=len(agents),
            duration_min=duration,
            goal=goal[:80],
        )
        return interpretation

    def classify(self, goal: str) -> GoalCategory:
        """Quickly return just the category for a goal string.

        Args:
            goal: Natural-language goal description.

        Returns:
            :class:`GoalCategory`.
        """
        category, _ = self._classify(goal.strip().lower())
        return category

    def estimate_complexity(self, goal: str) -> ComplexityLevel:
        """Return just the complexity estimate for a goal string.

        Args:
            goal: Natural-language goal description.

        Returns:
            :class:`ComplexityLevel`.
        """
        complexity, _ = self._estimate_complexity(goal.strip().lower())
        return complexity

    # ── Private helpers ───────────────────────────────────────────────────────

    def _classify(self, normalised: str) -> tuple[GoalCategory, list[str]]:
        """Keyword-match the goal against all categories.

        Returns the first category whose keyword set has at least one match,
        together with the list of matched keywords.
        """
        best_category = GoalCategory.FEATURE
        best_matches: list[str] = []
        best_count = 0

        for category, keywords in _CATEGORY_KEYWORDS:
            matches = [kw for kw in keywords if kw in normalised]
            if matches and len(matches) > best_count:
                best_category = category
                best_matches = matches
                best_count = len(matches)

        return best_category, best_matches

    def _estimate_complexity(self, normalised: str) -> tuple[ComplexityLevel, int]:
        """Score the goal on the complexity scale.

        Each signal pattern contributes a positive or negative integer weight.
        The final score is clamped to a tier:

            score ≤ -2 → TRIVIAL
            -2 < score ≤ 0 → LOW
            0 < score ≤ 3 → MEDIUM
            3 < score ≤ 6 → HIGH
            score > 6 → CRITICAL
        """
        score = 0
        for pattern, weight in _COMPLEXITY_SIGNALS:
            if re.search(pattern, normalised):
                score += weight

        if score <= -2:
            level = ComplexityLevel.TRIVIAL
        elif score <= 0:
            level = ComplexityLevel.LOW
        elif score <= 3:
            level = ComplexityLevel.MEDIUM
        elif score <= 6:
            level = ComplexityLevel.HIGH
        else:
            level = ComplexityLevel.CRITICAL

        return level, score

    def _select_agents(
        self, category: GoalCategory, complexity: ComplexityLevel
    ) -> list[str]:
        """Determine required agent types for a category × complexity pair.

        For TRIVIAL complexity, only 1 agent (ceo) is used.
        For LOW, the base agents minus the second developer.
        Otherwise the full category-default list, potentially extended
        for CRITICAL complexity.
        """
        base = list(_CATEGORY_AGENTS.get(category, ["researcher", "developer", "ceo"]))
        min_agents, _ = _COMPLEXITY_TABLE[complexity]

        if complexity == ComplexityLevel.TRIVIAL:
            return ["ceo"]

        if complexity == ComplexityLevel.LOW:
            # Keep researcher + developer + ceo (3 max)
            simplified = [a for a in base if base.count(a) == 1 or a == base[-1]]
            return simplified[:3]

        if complexity == ComplexityLevel.CRITICAL and len(base) < min_agents:
            # Pad with extra developer agents
            while len(base) < min_agents:
                # Insert before the final ceo
                base.insert(-1, "developer")

        return base[:min_agents] if len(base) > min_agents else base

    def _estimate_duration(self, complexity: ComplexityLevel) -> int:
        """Return estimated execution duration in minutes."""
        _, minutes = _COMPLEXITY_TABLE[complexity]
        return minutes

    async def health(self) -> dict[str, Any]:
        """Return a health summary for the goal interpreter."""
        return {
            "status": "healthy",
            "categories": [c.value for c in GoalCategory],
            "complexity_levels": [c.value for c in ComplexityLevel],
        }
