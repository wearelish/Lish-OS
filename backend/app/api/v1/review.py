"""Review Engine API — /api/v1/review

Autonomous Review Engine endpoints (Sprint 20).

Routes
------
POST /api/v1/review/analyze
    Trigger a full review analysis for a pull request.

GET  /api/v1/review/{number}
    Return the cached ReviewReport for a pull request.

GET  /api/v1/review/{number}/report
    Return the full report including a Markdown summary.

GET  /api/v1/review/{number}/recommendations
    Return only the prioritised recommendations for a pull request.

Safety notes
------------
- Every endpoint is **read-only**.  No endpoint in this router modifies
  GitHub state, merges PRs, approves reviews, or pushes code.
- Access tokens are sourced from the GitHubManager token provider
  (environment variable) and are never accepted as request body fields.
- The review engine is separate from the GitHub PR Engine introduced in
  Sprint 19; it consumes its output but never mutates it.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import Field

from app.core.logging import get_logger
from app.schemas.base import BaseSchema

router = APIRouter(prefix="/review", tags=["review"])
logger = get_logger(__name__)


# ── Kernel accessor ───────────────────────────────────────────────────────────


def _get_review_manager() -> Any:
    """Return the ReviewEngineManager from the kernel singleton."""
    from app.kernel import kernel as _k

    if not _k.is_initialized:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Kernel not yet initialized.",
        )
    mgr = _k.review_manager
    if mgr is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="ReviewEngineManager not yet initialized.",
        )
    return mgr


# ── Request schemas ───────────────────────────────────────────────────────────


class AnalyzeReviewRequest(BaseSchema):
    """Request body for triggering a review analysis."""

    owner: str = Field(
        description="GitHub organisation or username that owns the repository."
    )
    repository: str = Field(
        description="Repository name (without the owner prefix)."
    )
    pr_number: int = Field(
        gt=0,
        description="Pull request number to analyse.",
    )


# ── Response schemas ──────────────────────────────────────────────────────────


class ReviewCommentResponse(BaseSchema):
    author: str
    body: str
    path: str
    line: int
    created_at: str
    is_outdated: bool
    comment_id: int


class ReviewDecisionResponse(BaseSchema):
    reviewer: str
    state: str
    submitted_at: str
    body: str
    review_id: int


class ReviewSummaryResponse(BaseSchema):
    pull_request: int
    title: str
    author: str
    head: str
    base: str
    url: str
    reviewers: list[str]
    decisions: list[ReviewDecisionResponse]
    approvals: int
    changes_requested: int
    total_comments: int
    files_changed: int
    additions: int
    deletions: int
    commits: int
    labels: list[str]
    created_at: str
    updated_at: str
    is_draft: bool
    error: str | None


class CIJobResponse(BaseSchema):
    name: str
    status: str
    conclusion: str
    started_at: str | None
    completed_at: str | None
    duration_ms: float
    url: str
    steps: int
    failed_steps: list[str]
    log_excerpt: str


class CIResultResponse(BaseSchema):
    status: str
    failed_jobs: list[CIJobResponse]
    warnings: list[str]
    duration_ms: float
    total_jobs: int
    passing_jobs: int
    failing_jobs: int
    run_id: int
    run_url: str
    commit_sha: str
    branch: str
    error: str | None


class FailureClassificationResponse(BaseSchema):
    category: str
    severity: str
    source: str
    message: str
    file_path: str
    line: int
    rule: str
    raw_output: str


class RecommendationResponse(BaseSchema):
    severity: str
    category: str
    title: str
    description: str
    priority: int
    source: str
    related_failures: list[str]
    auto_fixable: bool


class ReviewReportResponse(BaseSchema):
    pull_request: int
    summary: ReviewSummaryResponse | None
    ci_result: CIResultResponse | None
    classifications: list[FailureClassificationResponse]
    recommendations: list[RecommendationResponse]
    overall_status: str
    duplicate_comments: list[list[ReviewCommentResponse]]
    generated_at: str
    analysis_duration_ms: float
    critical_count: int
    high_count: int
    error: str | None


class ReviewReportWithMarkdownResponse(BaseSchema):
    """Full report response including a Markdown-rendered summary."""

    report: ReviewReportResponse
    markdown_summary: str


class RecommendationsResponse(BaseSchema):
    pull_request: int
    overall_status: str
    total: int
    critical: int
    high: int
    medium: int
    low: int
    recommendations: list[RecommendationResponse]


class AnalyzeReviewResponse(BaseSchema):
    pull_request: int
    owner: str
    repository: str
    overall_status: str
    analysis_duration_ms: float
    critical_count: int
    high_count: int
    total_recommendations: int
    error: str | None


# ── Serialisation helpers ─────────────────────────────────────────────────────


def _comment_to_response(c: Any) -> ReviewCommentResponse:
    return ReviewCommentResponse(
        author=c.author,
        body=c.body,
        path=c.path,
        line=c.line,
        created_at=c.created_at.isoformat(),
        is_outdated=c.is_outdated,
        comment_id=c.comment_id,
    )


def _decision_to_response(d: Any) -> ReviewDecisionResponse:
    return ReviewDecisionResponse(
        reviewer=d.reviewer,
        state=d.state.value,
        submitted_at=d.submitted_at.isoformat(),
        body=d.body,
        review_id=d.review_id,
    )


def _summary_to_response(s: Any) -> ReviewSummaryResponse:
    return ReviewSummaryResponse(
        pull_request=s.pull_request,
        title=s.title,
        author=s.author,
        head=s.head,
        base=s.base,
        url=s.url,
        reviewers=s.reviewers,
        decisions=[_decision_to_response(d) for d in s.decisions],
        approvals=s.approvals,
        changes_requested=s.changes_requested,
        total_comments=s.total_comments,
        files_changed=s.files_changed,
        additions=s.additions,
        deletions=s.deletions,
        commits=s.commits,
        labels=s.labels,
        created_at=s.created_at.isoformat(),
        updated_at=s.updated_at.isoformat(),
        is_draft=s.is_draft,
        error=s.error,
    )


def _ci_job_to_response(j: Any) -> CIJobResponse:
    return CIJobResponse(
        name=j.name,
        status=j.status,
        conclusion=j.conclusion,
        started_at=j.started_at.isoformat() if j.started_at else None,
        completed_at=j.completed_at.isoformat() if j.completed_at else None,
        duration_ms=j.duration_ms,
        url=j.url,
        steps=j.steps,
        failed_steps=j.failed_steps,
        log_excerpt=j.log_excerpt,
    )


def _ci_result_to_response(ci: Any) -> CIResultResponse:
    return CIResultResponse(
        status=ci.status.value,
        failed_jobs=[_ci_job_to_response(j) for j in ci.failed_jobs],
        warnings=ci.warnings,
        duration_ms=ci.duration_ms,
        total_jobs=ci.total_jobs,
        passing_jobs=ci.passing_jobs,
        failing_jobs=ci.failing_jobs,
        run_id=ci.run_id,
        run_url=ci.run_url,
        commit_sha=ci.commit_sha,
        branch=ci.branch,
        error=ci.error,
    )


def _classification_to_response(c: Any) -> FailureClassificationResponse:
    return FailureClassificationResponse(
        category=c.category.value,
        severity=c.severity.value,
        source=c.source,
        message=c.message,
        file_path=c.file_path,
        line=c.line,
        rule=c.rule,
        raw_output=c.raw_output[:500],
    )


def _recommendation_to_response(r: Any) -> RecommendationResponse:
    return RecommendationResponse(
        severity=r.severity.value,
        category=r.category.value,
        title=r.title,
        description=r.description,
        priority=r.priority,
        source=r.source,
        related_failures=r.related_failures,
        auto_fixable=r.auto_fixable,
    )


def _report_to_response(report: Any) -> ReviewReportResponse:
    return ReviewReportResponse(
        pull_request=report.pull_request,
        summary=_summary_to_response(report.summary) if report.summary else None,
        ci_result=_ci_result_to_response(report.ci_result) if report.ci_result else None,
        classifications=[_classification_to_response(c) for c in report.classifications],
        recommendations=[_recommendation_to_response(r) for r in report.recommendations],
        overall_status=report.overall_status.value,
        duplicate_comments=[
            [_comment_to_response(c) for c in group]
            for group in report.duplicate_comments
        ],
        generated_at=report.generated_at.isoformat(),
        analysis_duration_ms=report.analysis_duration_ms,
        critical_count=report.critical_count,
        high_count=report.high_count,
        error=report.error,
    )


# ── Endpoints ─────────────────────────────────────────────────────────────────


@router.post(
    "/analyze",
    response_model=AnalyzeReviewResponse,
    status_code=status.HTTP_200_OK,
    summary="Analyze a pull request",
    description=(
        "Run the full Autonomous Review Engine pipeline for a pull request. "
        "Fetches PR metadata, review decisions, review comments, and CI results, "
        "then produces a structured ReviewReport with prioritised recommendations. "
        "This operation is strictly read-only — it will not modify GitHub state."
    ),
)
async def analyze_review(request: AnalyzeReviewRequest) -> AnalyzeReviewResponse:
    """Trigger a full review analysis for a pull request."""
    mgr = _get_review_manager()
    logger.info(
        "review_api.analyze",
        owner=request.owner,
        repository=request.repository,
        pr_number=request.pr_number,
    )

    try:
        report = await mgr.analyze(
            request.owner,
            request.repository,
            request.pr_number,
        )
    except Exception as exc:
        from app.review_engine.exceptions import (
            ReviewAnalysisError,
            ReviewEngineError,
            ReviewNotFoundError,
        )

        if isinstance(exc, ReviewNotFoundError):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=exc.message,
            ) from exc
        if isinstance(exc, ReviewEngineError):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=exc.message,
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc

    return AnalyzeReviewResponse(
        pull_request=report.pull_request,
        owner=request.owner,
        repository=request.repository,
        overall_status=report.overall_status.value,
        analysis_duration_ms=report.analysis_duration_ms,
        critical_count=report.critical_count,
        high_count=report.high_count,
        total_recommendations=len(report.recommendations),
        error=report.error,
    )


@router.get(
    "/{number}",
    response_model=ReviewReportResponse,
    summary="Get a cached review report",
    description=(
        "Return the cached ReviewReport for a pull request. "
        "Returns 404 if the PR has not been analysed yet. "
        "Call POST /review/analyze first."
    ),
)
async def get_review(number: int) -> ReviewReportResponse:
    """Return the cached ReviewReport for a pull request."""
    mgr = _get_review_manager()
    report = mgr.get_report(number)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"No review report found for PR #{number}. "
                "Run POST /review/analyze first."
            ),
        )
    return _report_to_response(report)


@router.get(
    "/{number}/report",
    response_model=ReviewReportWithMarkdownResponse,
    summary="Get full review report with Markdown summary",
    description=(
        "Return the full ReviewReport for a pull request, including "
        "a pre-rendered Markdown summary suitable for display. "
        "Returns 404 if the PR has not been analysed yet."
    ),
)
async def get_review_report(number: int) -> ReviewReportWithMarkdownResponse:
    """Return the full report and a Markdown-rendered summary."""
    mgr = _get_review_manager()
    report = mgr.get_report(number)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"No review report found for PR #{number}. "
                "Run POST /review/analyze first."
            ),
        )

    from app.review_engine.report_builder import ReportBuilder

    builder = ReportBuilder()
    markdown = builder.build_markdown_summary(report)

    return ReviewReportWithMarkdownResponse(
        report=_report_to_response(report),
        markdown_summary=markdown,
    )


@router.get(
    "/{number}/recommendations",
    response_model=RecommendationsResponse,
    summary="Get prioritised recommendations for a pull request",
    description=(
        "Return only the prioritised recommendations from the cached "
        "ReviewReport. Sorted by priority (lowest number = highest urgency). "
        "Returns 404 if the PR has not been analysed yet."
    ),
)
async def get_review_recommendations(number: int) -> RecommendationsResponse:
    """Return prioritised recommendations for a pull request."""
    mgr = _get_review_manager()
    report = mgr.get_report(number)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"No review report found for PR #{number}. "
                "Run POST /review/analyze first."
            ),
        )

    from app.review_engine.models import Severity

    recs = report.recommendations
    return RecommendationsResponse(
        pull_request=report.pull_request,
        overall_status=report.overall_status.value,
        total=len(recs),
        critical=sum(1 for r in recs if r.severity == Severity.CRITICAL),
        high=sum(1 for r in recs if r.severity == Severity.HIGH),
        medium=sum(1 for r in recs if r.severity == Severity.MEDIUM),
        low=sum(1 for r in recs if r.severity == Severity.LOW),
        recommendations=[_recommendation_to_response(r) for r in recs],
    )
