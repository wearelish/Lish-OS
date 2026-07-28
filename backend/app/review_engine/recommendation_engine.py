"""Review Engine recommendation engine — Sprint 20.

:class:`RecommendationEngine` analyses :class:`~app.review_engine.models.ReviewSummary`,
:class:`~app.review_engine.models.CIResult`, and classified failures to
produce a **prioritised** list of :class:`~app.review_engine.models.Recommendation`
objects.

Recommendation sources
----------------------
1. **CI failures** — one recommendation per distinct failure category.
2. **Review decisions** — if changes_requested > 0, recommend addressing them.
3. **Review comments** — recommend addressing high-comment-volume files.
4. **Draft PR** — remind the author to mark ready for review.
5. **Missing reviewers** — flag PRs with no requested reviewers.
6. **Large PR** — warn when the changeset exceeds size thresholds.
7. **Duplicate comments** — flag recurring themes from reviewers.

Priority scoring
----------------
Lower number = higher priority.  Mapping:

    CRITICAL → 1–10
    HIGH     → 11–30
    MEDIUM   → 31–50
    LOW      → 51–70
    INFO     → 71–99

Safety contract
---------------
This engine is **read-only** and **non-mutating**.  It only produces
:class:`~app.review_engine.models.Recommendation` objects; it never
triggers any action on GitHub, CI, or the repository.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from app.core.logging import get_logger
from app.review_engine.models import (
    CIResult,
    CIStatus,
    FailureCategory,
    FailureClassification,
    Recommendation,
    RecommendationCategory,
    ReviewComment,
    ReviewDecisionState,
    ReviewSummary,
    Severity,
)

logger = get_logger(__name__)

# PR size thresholds (lines changed)
_LARGE_PR_WARNING = 400
_LARGE_PR_CRITICAL = 1_000

# File comment density threshold — files with >= this many comments get flagged.
_HIGH_COMMENT_FILE_THRESHOLD = 3

# Priority base values per severity level
_PRIORITY_BASE: dict[Severity, int] = {
    Severity.CRITICAL: 5,
    Severity.HIGH: 15,
    Severity.MEDIUM: 35,
    Severity.LOW: 55,
    Severity.INFO: 75,
}


class RecommendationEngine:
    """Generates prioritised recommendations from review and CI data.

    This class is **stateless** — every method accepts all required
    context and returns new objects.
    """

    # ── Public API ─────────────────────────────────────────────────────────

    def generate(
        self,
        summary: ReviewSummary | None,
        ci_result: CIResult | None,
        classifications: list[FailureClassification],
        duplicate_comment_groups: list[list[ReviewComment]] | None = None,
    ) -> list[Recommendation]:
        """Generate a prioritised list of :class:`Recommendation` objects.

        Args:
            summary:                  :class:`ReviewSummary` for the PR.
            ci_result:                :class:`CIResult` from the CI analyser.
            classifications:          Classified failures from the CI analyser.
            duplicate_comment_groups: Groups of duplicate review comments.

        Returns:
            Recommendations sorted by ``priority`` (ascending = highest first).
        """
        logger.info("recommendation_engine.generate starting")

        recs: list[Recommendation] = []

        if ci_result is not None:
            recs.extend(self._from_ci_result(ci_result, classifications))

        if summary is not None:
            recs.extend(self._from_review_summary(summary))
            recs.extend(self._from_comment_density(summary.comments))
            recs.extend(self._from_pr_size(summary))

        if duplicate_comment_groups:
            recs.extend(self._from_duplicate_comments(duplicate_comment_groups))

        if classifications:
            recs.extend(self._from_classifications(classifications))

        # De-duplicate by title (keep the highest-priority copy)
        recs = _deduplicate(recs)

        # Sort by priority ascending, then severity descending
        _severity_order = list(Severity)
        recs.sort(
            key=lambda r: (
                r.priority,
                _severity_order.index(r.severity),
            )
        )

        logger.info(
            "recommendation_engine.generate complete",
            total=len(recs),
        )
        return recs

    def classify_by_severity(
        self,
        recommendations: list[Recommendation],
    ) -> dict[str, list[Recommendation]]:
        """Group recommendations by their :class:`Severity` value.

        Args:
            recommendations: List to classify.

        Returns:
            Dict keyed by severity string (``"CRITICAL"``, ``"HIGH"``, …).
        """
        groups: dict[str, list[Recommendation]] = {s.value: [] for s in Severity}
        for rec in recommendations:
            groups[rec.severity.value].append(rec)
        return groups

    def top_n(
        self,
        recommendations: list[Recommendation],
        n: int = 10,
    ) -> list[Recommendation]:
        """Return the top-*n* highest-priority recommendations.

        Args:
            recommendations: Source list (assumed already sorted).
            n:               Maximum number to return.

        Returns:
            At most *n* :class:`Recommendation` objects.
        """
        return recommendations[:n]

    # ── CI-derived recommendations ─────────────────────────────────────────

    def _from_ci_result(
        self,
        ci_result: CIResult,
        classifications: list[FailureClassification],
    ) -> list[Recommendation]:
        recs: list[Recommendation] = []

        if ci_result.status == CIStatus.FAILURE:
            # Overall CI failure
            failing_count = ci_result.failing_jobs
            recs.append(
                Recommendation(
                    severity=Severity.HIGH,
                    category=RecommendationCategory.CI_PIPELINE,
                    title=f"CI pipeline is failing ({failing_count} job(s))",
                    description=(
                        f"The CI pipeline has {failing_count} failing job(s) "
                        f"out of {ci_result.total_jobs} total. "
                        "Review the failed jobs and fix all reported errors "
                        "before requesting a merge."
                    ),
                    priority=_PRIORITY_BASE[Severity.HIGH],
                    source="ci_result",
                    related_failures=[j.name for j in ci_result.failed_jobs],
                )
            )

        elif ci_result.status == CIStatus.PENDING:
            recs.append(
                Recommendation(
                    severity=Severity.INFO,
                    category=RecommendationCategory.CI_PIPELINE,
                    title="CI checks are still pending",
                    description=(
                        "One or more CI checks have not yet completed. "
                        "Wait for all checks to finish before merging."
                    ),
                    priority=_PRIORITY_BASE[Severity.INFO],
                    source="ci_result",
                )
            )

        # Category-specific recommendations from failed jobs
        categories_seen: set[FailureCategory] = set()
        for job in ci_result.failed_jobs:
            from app.review_engine.ci_analyzer import CIAnalyzer
            category = CIAnalyzer._categorise_job(job.name)
            if category not in categories_seen:
                categories_seen.add(category)
                recs.append(self._category_recommendation(category, job.name))

        # Warnings
        for warning in ci_result.warnings[:5]:
            recs.append(
                Recommendation(
                    severity=Severity.LOW,
                    category=RecommendationCategory.CI_PIPELINE,
                    title="CI warning detected",
                    description=warning,
                    priority=_PRIORITY_BASE[Severity.LOW] + 5,
                    source="ci_result",
                )
            )

        return recs

    # ── Review-derived recommendations ────────────────────────────────────

    def _from_review_summary(self, summary: ReviewSummary) -> list[Recommendation]:
        recs: list[Recommendation] = []

        if summary.changes_requested > 0:
            recs.append(
                Recommendation(
                    severity=Severity.HIGH,
                    category=RecommendationCategory.REVIEW_PROCESS,
                    title=f"Changes requested by {summary.changes_requested} reviewer(s)",
                    description=(
                        f"{summary.changes_requested} reviewer(s) have requested changes. "
                        "Address all requested changes before re-requesting review."
                    ),
                    priority=_PRIORITY_BASE[Severity.HIGH] + 2,
                    source="review_summary",
                    related_failures=[
                        d.reviewer
                        for d in summary.decisions
                        if d.state == ReviewDecisionState.CHANGES_REQUESTED
                    ],
                )
            )

        if summary.approvals == 0 and not summary.is_draft:
            recs.append(
                Recommendation(
                    severity=Severity.MEDIUM,
                    category=RecommendationCategory.REVIEW_PROCESS,
                    title="No approvals yet",
                    description=(
                        "This PR has not been approved by any reviewer. "
                        "Request review from qualified team members."
                    ),
                    priority=_PRIORITY_BASE[Severity.MEDIUM] + 5,
                    source="review_summary",
                )
            )

        if not summary.reviewers and not summary.is_draft:
            recs.append(
                Recommendation(
                    severity=Severity.MEDIUM,
                    category=RecommendationCategory.REVIEW_PROCESS,
                    title="No reviewers requested",
                    description=(
                        "No reviewers have been requested for this PR. "
                        "Assign at least one reviewer to ensure the change is validated."
                    ),
                    priority=_PRIORITY_BASE[Severity.MEDIUM] + 8,
                    source="review_summary",
                )
            )

        if summary.is_draft:
            recs.append(
                Recommendation(
                    severity=Severity.INFO,
                    category=RecommendationCategory.REVIEW_PROCESS,
                    title="PR is in draft state",
                    description=(
                        "This PR is marked as a draft. "
                        "Mark it ready for review when the implementation is complete."
                    ),
                    priority=_PRIORITY_BASE[Severity.INFO] + 5,
                    source="review_summary",
                )
            )

        return recs

    def _from_comment_density(
        self, comments: list[ReviewComment]
    ) -> list[Recommendation]:
        """Flag files that have accumulated many review comments."""
        recs: list[Recommendation] = []
        file_counts: Counter[str] = Counter(
            c.path for c in comments if c.path
        )
        hot_files = [
            (path, count)
            for path, count in file_counts.most_common()
            if count >= _HIGH_COMMENT_FILE_THRESHOLD
        ]
        if hot_files:
            file_list = "; ".join(
                f"`{p}` ({n} comment(s))" for p, n in hot_files[:5]
            )
            recs.append(
                Recommendation(
                    severity=Severity.MEDIUM,
                    category=RecommendationCategory.CODE_QUALITY,
                    title=f"High review comment density in {len(hot_files)} file(s)",
                    description=(
                        f"The following file(s) have received significant reviewer attention: "
                        f"{file_list}. Consider refactoring these areas."
                    ),
                    priority=_PRIORITY_BASE[Severity.MEDIUM] + 2,
                    source="comment_density",
                    related_failures=[p for p, _ in hot_files],
                )
            )
        return recs

    def _from_pr_size(self, summary: ReviewSummary) -> list[Recommendation]:
        """Warn when the changeset is very large."""
        recs: list[Recommendation] = []
        total_lines = summary.additions + summary.deletions
        if total_lines >= _LARGE_PR_CRITICAL:
            recs.append(
                Recommendation(
                    severity=Severity.HIGH,
                    category=RecommendationCategory.REVIEW_PROCESS,
                    title=f"PR is very large ({total_lines} lines changed)",
                    description=(
                        f"This PR changes {total_lines} lines across "
                        f"{summary.files_changed} file(s). "
                        "Large PRs are harder to review and more error-prone. "
                        "Consider breaking it into smaller, focused pull requests."
                    ),
                    priority=_PRIORITY_BASE[Severity.HIGH] + 10,
                    source="pr_size",
                )
            )
        elif total_lines >= _LARGE_PR_WARNING:
            recs.append(
                Recommendation(
                    severity=Severity.MEDIUM,
                    category=RecommendationCategory.REVIEW_PROCESS,
                    title=f"PR is large ({total_lines} lines changed)",
                    description=(
                        f"This PR changes {total_lines} lines. "
                        "Aim to keep PRs under 400 lines for efficient review."
                    ),
                    priority=_PRIORITY_BASE[Severity.MEDIUM] + 10,
                    source="pr_size",
                )
            )
        return recs

    def _from_duplicate_comments(
        self,
        groups: list[list[ReviewComment]],
    ) -> list[Recommendation]:
        """Surface recurring reviewer feedback as a consolidated recommendation."""
        recs: list[Recommendation] = []
        for group in groups[:5]:  # cap at 5 groups per report
            sample = group[0].body[:100]
            authors = sorted({c.author for c in group if c.author})
            recs.append(
                Recommendation(
                    severity=Severity.MEDIUM,
                    category=RecommendationCategory.CODE_QUALITY,
                    title=f"Recurring review theme ({len(group)} similar comments)",
                    description=(
                        f"Reviewer(s) {', '.join(authors)} have left {len(group)} "
                        f"similar comments. "
                        f"Recurring theme: \"{sample}\". "
                        "Address this pattern systematically across the codebase."
                    ),
                    priority=_PRIORITY_BASE[Severity.MEDIUM] + 3,
                    source="duplicate_comments",
                )
            )
        return recs

    def _from_classifications(
        self,
        classifications: list[FailureClassification],
    ) -> list[Recommendation]:
        """Generate a security recommendation when CRITICAL failures exist."""
        recs: list[Recommendation] = []
        critical = [c for c in classifications if c.severity == Severity.CRITICAL]
        if critical:
            sources = [c.source for c in critical[:5]]
            recs.append(
                Recommendation(
                    severity=Severity.CRITICAL,
                    category=RecommendationCategory.SECURITY,
                    title=f"Critical security failure(s) detected ({len(critical)})",
                    description=(
                        f"Critical failure(s) were classified in: "
                        f"{', '.join(sources)}. "
                        "These must be resolved immediately before any merge consideration."
                    ),
                    priority=_PRIORITY_BASE[Severity.CRITICAL],
                    source="classification",
                    related_failures=[c.message[:80] for c in critical],
                    auto_fixable=False,
                )
            )
        return recs

    # ── Category-specific recommendation factories ─────────────────────────

    @staticmethod
    def _category_recommendation(
        category: FailureCategory,
        job_name: str,
    ) -> Recommendation:
        """Build a category-specific recommendation for a failed job."""
        mapping: dict[FailureCategory, tuple[Severity, RecommendationCategory, str, str]] = {
            FailureCategory.LINT: (
                Severity.MEDIUM,
                RecommendationCategory.CODE_QUALITY,
                f"Fix lint failures in '{job_name}'",
                "Lint checks are failing. Run the linter locally and resolve all "
                "reported issues before pushing again. "
                "Common fixes: remove unused imports, fix line length, add missing "
                "blank lines.",
            ),
            FailureCategory.TEST: (
                Severity.HIGH,
                RecommendationCategory.TESTING,
                f"Fix failing tests in '{job_name}'",
                "One or more tests are failing. Review the test output, identify the "
                "root cause, and ensure all tests pass locally before pushing. "
                "Do not disable or skip tests without team approval.",
            ),
            FailureCategory.TYPE_CHECK: (
                Severity.HIGH,
                RecommendationCategory.CODE_QUALITY,
                f"Fix type-check errors in '{job_name}'",
                "Type-checking is failing. Add missing type annotations, resolve "
                "incompatible types, and ensure ``mypy`` / ``pyright`` passes locally.",
            ),
            FailureCategory.SECURITY: (
                Severity.CRITICAL,
                RecommendationCategory.SECURITY,
                f"Resolve security scan failures in '{job_name}'",
                "A security scanner has detected issues. Review the scan report, "
                "address all findings with CRITICAL or HIGH severity, and ensure "
                "no secrets or vulnerable dependencies are introduced.",
            ),
            FailureCategory.BUILD: (
                Severity.HIGH,
                RecommendationCategory.CI_PIPELINE,
                f"Fix build failure in '{job_name}'",
                "The build job is failing. Check for missing dependencies, syntax "
                "errors, or environment issues and resolve them before merging.",
            ),
            FailureCategory.PERFORMANCE: (
                Severity.LOW,
                RecommendationCategory.PERFORMANCE,
                f"Review performance regression in '{job_name}'",
                "A performance benchmark has failed. Investigate the regression, "
                "profile the affected code path, and optimise or update the baseline.",
            ),
            FailureCategory.COVERAGE: (
                Severity.MEDIUM,
                RecommendationCategory.TESTING,
                f"Increase test coverage ('{job_name}')",
                "Code coverage has dropped below the required threshold. "
                "Add tests for uncovered code paths.",
            ),
        }

        default = (
            Severity.MEDIUM,
            RecommendationCategory.CI_PIPELINE,
            f"Resolve CI failure in '{job_name}'",
            f"CI job '{job_name}' is failing. Review the job logs and address "
            "all reported errors.",
        )

        severity, rec_cat, title, description = mapping.get(category, default)
        return Recommendation(
            severity=severity,
            category=rec_cat,
            title=title,
            description=description,
            priority=_PRIORITY_BASE[severity] + 1,
            source=job_name,
        )


# ── Helpers ───────────────────────────────────────────────────────────────────


def _deduplicate(recs: list[Recommendation]) -> list[Recommendation]:
    """Remove duplicate titles, keeping the recommendation with lowest priority."""
    seen: dict[str, Recommendation] = {}
    for rec in recs:
        key = rec.title.lower().strip()
        if key not in seen or rec.priority < seen[key].priority:
            seen[key] = rec
    return list(seen.values())
