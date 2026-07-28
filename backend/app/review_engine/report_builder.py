"""Review Engine report builder — Sprint 20.

:class:`ReportBuilder` assembles all analysis outputs into a single
:class:`~app.review_engine.models.ReviewReport`.

Responsibilities
----------------
1. Derive :class:`~app.review_engine.models.OverallStatus` from CI + review state.
2. Combine classified failures with review-derived recommendations.
3. Attach the duplicate-comment groups to the report.
4. Record wall-clock analysis duration.
5. Return a self-contained, JSON-serialisable report object.

Safety contract
---------------
The report builder is **read-only**.  It accepts already-computed data
objects and assembles them — it never calls any external API, modifies
files, or triggers any GitHub operation.
"""

from __future__ import annotations

import time
from typing import Any

from app.core.logging import get_logger
from app.review_engine.models import (
    CIResult,
    CIStatus,
    FailureClassification,
    OverallStatus,
    Recommendation,
    ReviewComment,
    ReviewReport,
    ReviewSummary,
    Severity,
)

logger = get_logger(__name__)


class ReportBuilder:
    """Assembles a :class:`ReviewReport` from analysis components.

    This class is **stateless** — every method accepts all required
    context as arguments and returns a new :class:`ReviewReport`.
    """

    # ── Public API ─────────────────────────────────────────────────────────

    def build(
        self,
        pr_number: int,
        *,
        summary: ReviewSummary | None = None,
        ci_result: CIResult | None = None,
        classifications: list[FailureClassification] | None = None,
        recommendations: list[Recommendation] | None = None,
        duplicate_comment_groups: list[list[ReviewComment]] | None = None,
        start_time: float | None = None,
        error: str | None = None,
    ) -> ReviewReport:
        """Assemble and return a :class:`ReviewReport`.

        Args:
            pr_number:               Pull request number.
            summary:                 :class:`ReviewSummary` for the PR.
            ci_result:               :class:`CIResult` from CI analysis.
            classifications:         Classified failures.
            recommendations:         Prioritised recommendations.
            duplicate_comment_groups: Groups of duplicate review comments.
            start_time:              ``time.monotonic()`` value recorded
                                     before analysis began. Used to
                                     compute ``analysis_duration_ms``.
            error:                   Set when analysis failed partially.

        Returns:
            Fully assembled :class:`ReviewReport`.
        """
        logger.info(
            "report_builder.build",
            pr_number=pr_number,
        )

        classifications = classifications or []
        recommendations = recommendations or []
        duplicate_groups = duplicate_comment_groups or []

        overall_status = self.derive_overall_status(
            summary=summary,
            ci_result=ci_result,
            classifications=classifications,
        )

        duration_ms = 0.0
        if start_time is not None:
            duration_ms = (time.monotonic() - start_time) * 1000

        report = ReviewReport(
            pull_request=pr_number,
            summary=summary,
            ci_result=ci_result,
            classifications=classifications,
            recommendations=recommendations,
            overall_status=overall_status,
            duplicate_comments=duplicate_groups,
            analysis_duration_ms=round(duration_ms, 1),
            error=error,
        )

        logger.info(
            "report_builder.build complete",
            pr_number=pr_number,
            overall_status=overall_status.value,
            recommendations=len(recommendations),
            classifications=len(classifications),
            duration_ms=round(duration_ms, 1),
        )
        return report

    def derive_overall_status(
        self,
        *,
        summary: ReviewSummary | None,
        ci_result: CIResult | None,
        classifications: list[FailureClassification],
    ) -> OverallStatus:
        """Derive a single :class:`OverallStatus` from all available data.

        Decision tree
        -------------
        1. FAILING — any CRITICAL classification present.
        2. FAILING — CI status is FAILURE.
        3. FAILING — review has changes_requested > 0.
        4. WARNING — CI status is PENDING.
        5. WARNING — PR is a draft.
        6. WARNING — PR has HIGH-severity classifications.
        7. PASSING — CI is SUCCESS and no changes_requested.
        8. PENDING — CI status is PENDING and no other failures.
        9. UNKNOWN — insufficient data.

        Args:
            summary:         :class:`ReviewSummary` or ``None``.
            ci_result:       :class:`CIResult` or ``None``.
            classifications: List of :class:`FailureClassification`.

        Returns:
            :class:`OverallStatus`.
        """
        has_critical = any(
            c.severity == Severity.CRITICAL for c in classifications
        )
        has_high = any(
            c.severity == Severity.HIGH for c in classifications
        )

        ci_status = ci_result.status if ci_result else CIStatus.UNKNOWN
        changes_requested = summary.changes_requested if summary else 0
        is_draft = summary.is_draft if summary else False

        # Rule 1: any critical security / test failure → FAILING
        if has_critical:
            return OverallStatus.FAILING

        # Rule 2: CI explicitly failing → FAILING
        if ci_status == CIStatus.FAILURE:
            return OverallStatus.FAILING

        # Rule 3: reviewer(s) requested changes → FAILING
        if changes_requested > 0:
            return OverallStatus.FAILING

        # Rule 4 / 5: non-blocking concerns → WARNING
        if ci_status == CIStatus.PENDING:
            return OverallStatus.PENDING

        if is_draft:
            return OverallStatus.WARNING

        if has_high:
            return OverallStatus.WARNING

        # Rule 7: all green
        if ci_status == CIStatus.SUCCESS and changes_requested == 0:
            return OverallStatus.PASSING

        # Rule 9: not enough info
        if ci_status == CIStatus.UNKNOWN and summary is None:
            return OverallStatus.UNKNOWN

        return OverallStatus.WARNING

    def build_markdown_summary(self, report: ReviewReport) -> str:
        """Render a :class:`ReviewReport` as a human-readable Markdown string.

        This is intended for display in API responses, GitHub comments
        (when a human copies it), or logs.  The engine itself never
        posts this text anywhere.

        Args:
            report: The fully assembled :class:`ReviewReport`.

        Returns:
            Markdown-formatted string.
        """
        lines: list[str] = []

        # Header
        lines.append(f"# Review Report — PR #{report.pull_request}\n")
        lines.append(
            f"**Overall Status:** `{report.overall_status.value}`  "
            f"| **Generated:** {report.generated_at.strftime('%Y-%m-%d %H:%M UTC')}\n"
        )

        # Summary section
        if report.summary:
            s = report.summary
            lines.append("## Pull Request\n")
            lines.append(f"- **Title:** {s.title}")
            lines.append(f"- **Author:** {s.author}")
            lines.append(f"- **Branch:** `{s.head}` → `{s.base}`")
            lines.append(f"- **URL:** {s.url}")
            lines.append(f"- **Approvals:** {s.approvals} | **Changes requested:** {s.changes_requested}")
            lines.append(f"- **Comments:** {s.total_comments} | **Files changed:** {s.files_changed}")
            lines.append(
                f"- **Diff:** +{s.additions} / -{s.deletions} lines  "
                f"({'draft' if s.is_draft else 'ready for review'})\n"
            )

        # CI section
        if report.ci_result:
            ci = report.ci_result
            lines.append("## CI Status\n")
            lines.append(f"- **Status:** `{ci.status.value}`")
            lines.append(f"- **Jobs:** {ci.total_jobs} total, {ci.passing_jobs} passing, {ci.failing_jobs} failing")
            if ci.failed_jobs:
                lines.append("\n### Failed Jobs\n")
                for job in ci.failed_jobs:
                    lines.append(f"- `{job.name}` — {job.conclusion}")
            lines.append("")

        # Recommendations section
        if report.recommendations:
            lines.append("## Recommendations\n")
            for i, rec in enumerate(report.recommendations[:20], 1):
                badge = f"[{rec.severity.value}]"
                lines.append(f"{i}. **{badge} {rec.title}**")
                lines.append(f"   {rec.description}\n")

        # Duplicate comments
        if report.duplicate_comments:
            lines.append("## Recurring Review Themes\n")
            for i, group in enumerate(report.duplicate_comments[:5], 1):
                sample = group[0].body[:80].replace("\n", " ")
                authors = ", ".join(sorted({c.author for c in group if c.author}))
                lines.append(
                    f"{i}. {len(group)} similar comment(s) from {authors}: "
                    f'_"{sample}…"_'
                )
            lines.append("")

        lines.append(
            f"\n_Analysis completed in {report.analysis_duration_ms:.0f} ms._"
        )

        return "\n".join(lines)
