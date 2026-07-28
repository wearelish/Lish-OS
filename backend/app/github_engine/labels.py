"""GitHub Engine label catalogue — Sprint 19.

Provides a curated set of well-known PR labels and utilities for
selecting labels automatically from PR context (branch name, diff
content, commit subjects).

The label catalogue is intentionally decoupled from any live GitHub
state: it only knows about *what labels should exist*, not whether they
have been created in a specific repository.  The :class:`GitHubClient`
is responsible for actually applying labels via the API.

Usage::

    from app.github_engine.labels import LabelCatalogue

    cat = LabelCatalogue()
    names = cat.suggest_from_branch("feature/auth-improvements")
    # → ["enhancement", "feature"]

    names = cat.suggest_from_subjects(["fix: crash on login"])
    # → ["bug"]

    all_labels = cat.all_names()
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


# ── Label definition ──────────────────────────────────────────────────────────


@dataclass
class LabelDefinition:
    """Metadata for a single label in the catalogue.

    Attributes:
        name:        Label name as it should appear on GitHub.
        color:       Six-character hex colour code (without ``#``).
        description: Short description shown in the GitHub UI.
        keywords:    Lower-case keywords that trigger auto-suggestion.
    """

    name: str
    color: str
    description: str
    keywords: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "color": self.color,
            "description": self.description,
            "keywords": self.keywords,
        }


# ── Catalogue ─────────────────────────────────────────────────────────────────

# Ordered list of well-known labels.  Each entry maps to a standard GitHub
# label colour so the catalogue can be used to bootstrap new repositories.
_CATALOGUE: list[LabelDefinition] = [
    LabelDefinition(
        name="bug",
        color="d73a4a",
        description="Something isn't working",
        keywords=["fix", "bug", "crash", "error", "broken", "regression"],
    ),
    LabelDefinition(
        name="enhancement",
        color="a2eeef",
        description="New feature or request",
        keywords=["feat", "feature", "add", "improve", "improvement", "enhance"],
    ),
    LabelDefinition(
        name="documentation",
        color="0075ca",
        description="Improvements or additions to documentation",
        keywords=["docs", "doc", "documentation", "readme", "guide"],
    ),
    LabelDefinition(
        name="refactor",
        color="e4e669",
        description="Code refactoring without behaviour change",
        keywords=["refactor", "cleanup", "clean", "restructure", "reorganise"],
    ),
    LabelDefinition(
        name="test",
        color="bfd4f2",
        description="Adding or updating tests",
        keywords=["test", "tests", "spec", "coverage", "unit", "integration"],
    ),
    LabelDefinition(
        name="security",
        color="ee0701",
        description="Security fix or hardening",
        keywords=["security", "cve", "vuln", "vulnerability", "auth", "authz"],
    ),
    LabelDefinition(
        name="performance",
        color="f9d0c4",
        description="Performance improvement",
        keywords=["perf", "performance", "speed", "optimise", "optimize", "slow"],
    ),
    LabelDefinition(
        name="chore",
        color="ededed",
        description="Maintenance task with no production impact",
        keywords=["chore", "deps", "dependency", "version", "upgrade", "ci", "build"],
    ),
    LabelDefinition(
        name="breaking-change",
        color="b60205",
        description="Introduces a breaking API change",
        keywords=["breaking", "breaking-change", "bc"],
    ),
    LabelDefinition(
        name="work-in-progress",
        color="fbca04",
        description="Not ready for review",
        keywords=["wip", "draft", "in-progress"],
    ),
    LabelDefinition(
        name="hotfix",
        color="e11d48",
        description="Urgent production fix",
        keywords=["hotfix", "urgent", "critical", "production"],
    ),
    LabelDefinition(
        name="sprint",
        color="c5def5",
        description="Automated sprint delivery PR",
        keywords=["sprint"],
    ),
]


class LabelCatalogue:
    """Registry of well-known PR labels with auto-suggestion utilities.

    All suggestion methods return de-duplicated, sorted label name lists.
    They never call GitHub; they only evaluate locally available data.
    """

    def __init__(self) -> None:
        self._by_name: dict[str, LabelDefinition] = {
            lbl.name: lbl for lbl in _CATALOGUE
        }

    # ── Catalogue queries ──────────────────────────────────────────────────

    def all_names(self) -> list[str]:
        """Return all known label names in alphabetical order."""
        return sorted(self._by_name)

    def all_definitions(self) -> list[LabelDefinition]:
        """Return all label definitions."""
        return list(self._by_name.values())

    def get(self, name: str) -> LabelDefinition | None:
        """Return the :class:`LabelDefinition` for *name*, or ``None``."""
        return self._by_name.get(name)

    # ── Auto-suggestion ────────────────────────────────────────────────────

    def suggest_from_branch(self, branch: str) -> list[str]:
        """Suggest labels based on the branch name.

        Common branch prefixes (``feature/``, ``fix/``, ``hotfix/``,
        ``docs/``, ``chore/``, ``test/``, ``refactor/``, ``perf/``,
        ``security/``, ``sprint/``) are matched against the keyword
        catalogue.

        Args:
            branch: Branch name (e.g. ``"feature/auth-improvements"``).

        Returns:
            Sorted list of matched label names.
        """
        lower = branch.lower()
        return self._match_keywords(lower)

    def suggest_from_subjects(self, subjects: list[str]) -> list[str]:
        """Suggest labels from commit subjects (e.g. Conventional Commits).

        Args:
            subjects: List of commit message subject lines.

        Returns:
            Sorted, de-duplicated list of matched label names.
        """
        combined = " ".join(subjects).lower()
        return self._match_keywords(combined)

    def suggest_from_diff(self, diff_content: str) -> list[str]:
        """Suggest labels by scanning a unified diff for key indicators.

        Scans for file extensions (``test_``, ``_test``, ``.md``,
        ``security``, etc.) in the diff header lines.

        Args:
            diff_content: Raw unified diff string.

        Returns:
            Sorted, de-duplicated list of matched label names.
        """
        # Only look at ``+++ b/<path>`` header lines — cheaper than full scan
        changed_paths = re.findall(r"^\+\+\+ b/(.+)$", diff_content, re.MULTILINE)
        combined = " ".join(changed_paths).lower()
        return self._match_keywords(combined)

    def suggest(
        self,
        *,
        branch: str = "",
        subjects: list[str] | None = None,
        diff_content: str = "",
    ) -> list[str]:
        """Combine all suggestion sources into a single de-duplicated list.

        Args:
            branch:       Branch name.
            subjects:     Commit subject lines.
            diff_content: Raw unified diff.

        Returns:
            Sorted, de-duplicated label names.
        """
        found: set[str] = set()
        if branch:
            found.update(self.suggest_from_branch(branch))
        if subjects:
            found.update(self.suggest_from_subjects(subjects))
        if diff_content:
            found.update(self.suggest_from_diff(diff_content))
        return sorted(found)

    # ── Validation ─────────────────────────────────────────────────────────

    def validate(self, names: list[str]) -> tuple[list[str], list[str]]:
        """Split *names* into (known, unknown) by catalogue membership.

        Args:
            names: Label names to validate.

        Returns:
            ``(known, unknown)`` where *known* are in the catalogue and
            *unknown* are not.
        """
        known = [n for n in names if n in self._by_name]
        unknown = [n for n in names if n not in self._by_name]
        return known, unknown

    # ── Internal ───────────────────────────────────────────────────────────

    def _match_keywords(self, text: str) -> list[str]:
        """Return label names whose keywords appear in *text*."""
        matched: set[str] = set()
        for lbl in _CATALOGUE:
            for kw in lbl.keywords:
                if kw in text:
                    matched.add(lbl.name)
                    break
        return sorted(matched)
