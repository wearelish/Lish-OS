"""Review Engine manager — Sprint 20.

:class:`ReviewEngineManager` is the single public entry point for all
Autonomous Review Engine operations.  It orchestrates the full pipeline:

1. Fetch PR metadata and review state via :class:`ReviewParser`.
2. Fetch and classify CI results via :class:`CIAnalyzer`.
3. Detect duplicate review comments.
4. Generate prioritised recommendations via :class:`RecommendationEngine`.
5. Assemble the final :class:`ReviewReport` via :class:`ReportBuilder`.

The manager keeps an **in-memory cache** of completed reports so the
``GET /review/{number}/report`` endpoint can return results without
re-running the analysis.

Architecture
------------
::

    ReviewEngineManager
    ├── ReviewParser          — PR metadata, decisions, comments
    ├── CIAnalyzer            — CI job fetch and failure classification
    ├── RecommendationEngine  — prioritised recommendations
    └── ReportBuilder         — assembles ReviewReport

Integration
-----------
The manager receives an authenticated :class:`GitHubClient` from the
Kernel (via ``GitHubManager._client``) at construction.  It is also
injected with the :class:`EngineeringManager` reference so it can
participate in the end-to-end engineering workflow:

    Create Branch → Commit → Push → Create PR → **Analyze Review** → Report

Safety contract
---------------
The Review Engine is **strictly read-only**.  The manager will never:
- Submit review approvals or change requests.
- Dismiss reviews.
- Merge pull requests.
- Push commits.
- Re-run CI jobs.
- Modify any GitHub state.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from app.core.logging import get_logger
from app.review_engine.ci_analyzer import CIAnalyzer
from app.review_engine.exceptions import (
    ReviewAnalysisError,
    ReviewEngineUnavailableError,
    ReviewNotFoundError,
)
from app.review_engine.models import (
    CIResult,
    CIStatus,
    FailureClassification,
    OverallStatus,
    ReviewReport,
    ReviewSummary,
)
from app.review_engine.recommendation_engine import RecommendationEngine
from app.review_engine.report_builder import ReportBuilder
from app.review_engine.review_parser import ReviewParser

if TYPE_CHECKING:
    from app.github_engine.github_client import GitHubClient

logger = get_logger(__name__)


class ReviewEngineManager:
    """Orchestrates the full Autonomous Review Engine pipeline.

    Args:
        github_client: Authenticated :class:`~app.github_engine.github_client.GitHubClient`
                       instance.  All GitHub API calls go through this
                       client.
    """

    def __init__(self, github_client: "GitHubClient") -> None:
        self._client = github_client
        self._parser = ReviewParser(github_client)
        self._ci_analyzer = CIAnalyzer(github_client)
        self._rec_engine = RecommendationEngine()
        self._report_builder = ReportBuilder()

        # In-memory report cache: pr_number → ReviewReport
        self._reports: dict[int, ReviewReport] = {}

        self._total_analyses: int = 0
        self._failed_analyses: int = 0

        logger.info("review_engine_manager initialised")

    # ── Public API ─────────────────────────────────────────────────────────

    async def analyze(
        self,
        owner: str,
        repository: str,
        pr_number: int,
    ) -> ReviewReport:
        """Run the full review analysis pipeline for a pull request.

        This is the primary entry point.  It executes all pipeline stages
        and stores the result in the in-memory cache.

        Args:
            owner:      GitHub organisation or username.
            repository: Repository name.
            pr_number:  Pull request number.

        Returns:
            Fully assembled :class:`ReviewReport`.

        Raises:
            :class:`~app.review_engine.exceptions.ReviewNotFoundError`:
                PR not found or inaccessible.
            :class:`~app.review_engine.exceptions.ReviewAnalysisError`:
                Pipeline failed mid-analysis.
        """
        logger.info(
            "review_manager.analyze",
            owner=owner,
            repository=repository,
            pr_number=pr_number,
        )
        self._total_analyses += 1
        start = time.monotonic()

        try:
            report = await asyncio.to_thread(
                self._run_pipeline,
                owner,
                repository,
                pr_number,
                start,
            )
        except ReviewNotFoundError:
            self._failed_analyses += 1
            raise
        except Exception as exc:
            self._failed_analyses += 1
            raise ReviewAnalysisError(
                f"Review analysis failed for PR #{pr_number}.",
                stage="pipeline",
                detail=str(exc),
            ) from exc

        self._reports[pr_number] = report
        return report

    def get_report(self, pr_number: int) -> ReviewReport | None:
        """Return a cached :class:`ReviewReport` for *pr_number*, or ``None``."""
        return self._reports.get(pr_number)

    def list_analyzed(self) -> list[int]:
        """Return a sorted list of PR numbers that have been analysed."""
        return sorted(self._reports.keys())

    async def health(self) -> dict[str, Any]:
        """Return a health summary for the review engine manager."""
        return {
            "status": "healthy",
            "total_analyses": self._total_analyses,
            "failed_analyses": self._failed_analyses,
            "cached_reports": len(self._reports),
        }

    # ── Pipeline ───────────────────────────────────────────────────────────

    def _run_pipeline(
        self,
        owner: str,
        repository: str,
        pr_number: int,
        start: float,
    ) -> ReviewReport:
        """Execute all pipeline stages synchronously (called via to_thread)."""
        summary: ReviewSummary | None = None
        ci_result: CIResult | None = None
        classifications: list[FailureClassification] = []
        error: str | None = None

        # ── Stage 1: Fetch PR review summary ─────────────────────────────
        try:
            summary = self._parser.fetch_review_summary(
                owner, repository, pr_number
            )
            logger.info(
                "review_pipeline.summary fetched",
                pr_number=pr_number,
                approvals=summary.approvals,
                changes_requested=summary.changes_requested,
                comments=summary.total_comments,
            )
        except ReviewNotFoundError:
            raise
        except Exception as exc:
            logger.warning(
                "review_pipeline.summary fetch failed",
                pr_number=pr_number,
                error=str(exc),
            )
            error = f"Failed to fetch review summary: {exc}"

        # ── Stage 2: Fetch CI result ───────────────────────────────────
        commit_sha = ""
        branch = ""
        if summary:
            try:
                # Get the head commit SHA from the PR metadata
                pr_data = self._client._request(
                    "GET",
                    f"/repos/{owner}/{repository}/pulls/{pr_number}",
                )
                commit_sha = (pr_data.get("head") or {}).get("sha", "")
                branch = summary.head
            except Exception:
                pass  # Non-fatal — proceed without SHA

        try:
            ci_result = self._ci_analyzer.fetch_ci_result(
                owner,
                repository,
                pr_number,
                commit_sha=commit_sha,
                branch=branch,
            )
            logger.info(
                "review_pipeline.ci fetched",
                pr_number=pr_number,
                status=ci_result.status.value,
                failed_jobs=ci_result.failing_jobs,
            )
        except Exception as exc:
            logger.warning(
                "review_pipeline.ci fetch failed",
                pr_number=pr_number,
                error=str(exc),
            )
            ci_result = CIResult(
                status=CIStatus.UNKNOWN,
                error=str(exc),
            )

        # ── Stage 3: Classify failures ────────────────────────────────
        try:
            if ci_result:
                classifications = self._ci_analyzer.classify_failures(ci_result)
            logger.info(
                "review_pipeline.classifications",
                pr_number=pr_number,
                count=len(classifications),
            )
        except Exception as exc:
            logger.warning(
                "review_pipeline.classify failed",
                error=str(exc),
            )

        # ── Stage 4: Detect duplicate comments ───────────────────────
        duplicate_groups = []
        try:
            if summary and summary.comments:
                duplicate_groups = self._parser.detect_duplicate_comments(
                    summary.comments
                )
        except Exception as exc:
            logger.warning(
                "review_pipeline.duplicate_detection failed",
                error=str(exc),
            )

        # ── Stage 5: Generate recommendations ────────────────────────
        recommendations = []
        try:
            recommendations = self._rec_engine.generate(
                summary=summary,
                ci_result=ci_result,
                classifications=classifications,
                duplicate_comment_groups=duplicate_groups,
            )
            logger.info(
                "review_pipeline.recommendations",
                pr_number=pr_number,
                count=len(recommendations),
            )
        except Exception as exc:
            logger.warning(
                "review_pipeline.recommendations failed",
                error=str(exc),
            )

        # ── Stage 6: Build report ─────────────────────────────────────
        return self._report_builder.build(
            pr_number,
            summary=summary,
            ci_result=ci_result,
            classifications=classifications,
            recommendations=recommendations,
            duplicate_comment_groups=duplicate_groups,
            start_time=start,
            error=error,
        )
