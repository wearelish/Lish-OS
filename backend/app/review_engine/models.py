"""Review Engine models — typed data structures for Sprint 20.

All models are plain dataclasses (not Pydantic) so they can be used
freely inside the engine without Pydantic overhead at import time.
The API layer has its own Pydantic response schemas in
``app/api/v1/review.py``.

Model inventory
---------------
ReviewComment        — a single review comment from a PR reviewer
ReviewDecision       — a reviewer's overall decision (approve/changes/comment)
ReviewSummary        — aggregated metadata for a pull request under review
CIJob                — a single CI job and its outcome
CIResult             — aggregated CI status across all jobs
FailureClassification — a classified failure with severity and category
Recommendation       — a single actionable improvement recommendation
ReviewReport         — the full structured output of the Review Engine
OverallStatus        — overall health enum for a review report
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


# ── Enums ─────────────────────────────────────────────────────────────────────


class OverallStatus(StrEnum):
    """Aggregate health status for a review report."""

    PASSING = "PASSING"
    FAILING = "FAILING"
    WARNING = "WARNING"
    PENDING = "PENDING"
    UNKNOWN = "UNKNOWN"


class Severity(StrEnum):
    """Severity level of a failure or recommendation."""

    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INFO = "INFO"


class ReviewDecisionState(StrEnum):
    """State of an individual reviewer's decision."""

    APPROVED = "APPROVED"
    CHANGES_REQUESTED = "CHANGES_REQUESTED"
    COMMENTED = "COMMENTED"
    DISMISSED = "DISMISSED"
    PENDING = "PENDING"


class FailureCategory(StrEnum):
    """Category of a CI or code failure."""

    LINT = "LINT"
    TEST = "TEST"
    TYPE_CHECK = "TYPE_CHECK"
    BUILD = "BUILD"
    SECURITY = "SECURITY"
    PERFORMANCE = "PERFORMANCE"
    COVERAGE = "COVERAGE"
    OTHER = "OTHER"


class CIStatus(StrEnum):
    """Overall CI pipeline status."""

    SUCCESS = "SUCCESS"
    FAILURE = "FAILURE"
    PENDING = "PENDING"
    CANCELLED = "CANCELLED"
    SKIPPED = "SKIPPED"
    UNKNOWN = "UNKNOWN"


class RecommendationCategory(StrEnum):
    """Category for an actionable recommendation."""

    CODE_QUALITY = "CODE_QUALITY"
    TESTING = "TESTING"
    SECURITY = "SECURITY"
    PERFORMANCE = "PERFORMANCE"
    DOCUMENTATION = "DOCUMENTATION"
    CI_PIPELINE = "CI_PIPELINE"
    REVIEW_PROCESS = "REVIEW_PROCESS"
    GENERAL = "GENERAL"


# ── Review models ─────────────────────────────────────────────────────────────


@dataclass
class ReviewComment:
    """A single comment left on a pull request review.

    Attributes:
        author:     GitHub login of the commenter.
        body:       Comment text.
        path:       File path the comment is anchored to (empty for PR-level).
        line:       Line number within the file (0 if not line-specific).
        created_at: When the comment was posted.
        is_outdated: True when the diff line the comment references has changed.
        comment_id: GitHub comment ID (0 if not available).
    """

    author: str
    body: str
    path: str = ""
    line: int = 0
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    is_outdated: bool = False
    comment_id: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "author": self.author,
            "body": self.body,
            "path": self.path,
            "line": self.line,
            "created_at": self.created_at.isoformat(),
            "is_outdated": self.is_outdated,
            "comment_id": self.comment_id,
        }


@dataclass
class ReviewDecision:
    """An individual reviewer's overall decision on a pull request.

    Attributes:
        reviewer:   GitHub login of the reviewer.
        state:      :class:`ReviewDecisionState` value.
        submitted_at: When the review was submitted.
        body:       Optional summary comment attached to the review.
        review_id:  GitHub review ID (0 if not available).
    """

    reviewer: str
    state: ReviewDecisionState
    submitted_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    body: str = ""
    review_id: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "reviewer": self.reviewer,
            "state": self.state.value,
            "submitted_at": self.submitted_at.isoformat(),
            "body": self.body,
            "review_id": self.review_id,
        }


@dataclass
class ReviewSummary:
    """Aggregated metadata for a pull request under review.

    Attributes:
        pull_request:        PR number.
        title:               PR title.
        author:              GitHub login of the PR author.
        head:                Head branch name.
        base:                Base branch name.
        url:                 HTML URL of the PR.
        reviewers:           List of requested reviewer logins.
        decisions:           Individual :class:`ReviewDecision` objects.
        approvals:           Count of APPROVED decisions.
        changes_requested:   Count of CHANGES_REQUESTED decisions.
        comments:            Inline / PR-level review comments.
        total_comments:      Total comment count (inline + PR-level).
        files_changed:       Number of files changed by the PR.
        additions:           Total line additions.
        deletions:           Total line deletions.
        commits:             Number of commits in the PR.
        labels:              Label names currently applied.
        created_at:          When the PR was opened.
        updated_at:          When the PR was last updated.
        is_draft:            Whether the PR is a draft.
        error:               Set when PR data could not be fetched.
    """

    pull_request: int
    title: str
    author: str = ""
    head: str = ""
    base: str = ""
    url: str = ""
    reviewers: list[str] = field(default_factory=list)
    decisions: list[ReviewDecision] = field(default_factory=list)
    approvals: int = 0
    changes_requested: int = 0
    comments: list[ReviewComment] = field(default_factory=list)
    total_comments: int = 0
    files_changed: int = 0
    additions: int = 0
    deletions: int = 0
    commits: int = 0
    labels: list[str] = field(default_factory=list)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    is_draft: bool = False
    error: str | None = None

    def __post_init__(self) -> None:
        # Recompute approval / changes_requested counts from decisions
        if self.decisions and self.approvals == 0 and self.changes_requested == 0:
            self.approvals = sum(
                1 for d in self.decisions
                if d.state == ReviewDecisionState.APPROVED
            )
            self.changes_requested = sum(
                1 for d in self.decisions
                if d.state == ReviewDecisionState.CHANGES_REQUESTED
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "pull_request": self.pull_request,
            "title": self.title,
            "author": self.author,
            "head": self.head,
            "base": self.base,
            "url": self.url,
            "reviewers": self.reviewers,
            "decisions": [d.to_dict() for d in self.decisions],
            "approvals": self.approvals,
            "changes_requested": self.changes_requested,
            "comments": [c.to_dict() for c in self.comments],
            "total_comments": self.total_comments,
            "files_changed": self.files_changed,
            "additions": self.additions,
            "deletions": self.deletions,
            "commits": self.commits,
            "labels": self.labels,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "is_draft": self.is_draft,
            "error": self.error,
        }


# ── CI models ─────────────────────────────────────────────────────────────────


@dataclass
class CIJob:
    """A single job within a CI workflow run.

    Attributes:
        name:        Job name as shown in GitHub Actions.
        status:      Overall job status string from GitHub.
        conclusion:  Job conclusion (success, failure, cancelled, skipped, etc.).
        started_at:  When the job started.
        completed_at: When the job completed.
        duration_ms: Wall-clock duration in milliseconds.
        url:         Link to the job's log page.
        steps:       Number of steps in the job.
        failed_steps: Names of failed steps.
        log_excerpt: Truncated stdout/stderr excerpt from failed steps.
    """

    name: str
    status: str
    conclusion: str = ""
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_ms: float = 0.0
    url: str = ""
    steps: int = 0
    failed_steps: list[str] = field(default_factory=list)
    log_excerpt: str = ""

    @property
    def is_failed(self) -> bool:
        """True when this job did not pass."""
        return self.conclusion in ("failure", "timed_out", "action_required")

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "conclusion": self.conclusion,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "duration_ms": round(self.duration_ms, 1),
            "url": self.url,
            "steps": self.steps,
            "failed_steps": self.failed_steps,
            "log_excerpt": self.log_excerpt,
        }


@dataclass
class CIResult:
    """Aggregated CI status across all workflow runs for a pull request.

    Attributes:
        status:       Overall :class:`CIStatus`.
        failed_jobs:  List of :class:`CIJob` objects that failed.
        warnings:     Non-fatal issues detected in CI output.
        duration_ms:  Total wall-clock time for the CI run.
        total_jobs:   Number of jobs inspected.
        passing_jobs: Number of jobs that passed.
        run_id:       GitHub Actions workflow run ID (0 if unavailable).
        run_url:      URL to the workflow run summary page.
        commit_sha:   Commit SHA that triggered the CI run.
        branch:       Branch name CI ran on.
        error:        Set when CI data could not be fetched.
    """

    status: CIStatus = CIStatus.UNKNOWN
    failed_jobs: list[CIJob] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    duration_ms: float = 0.0
    total_jobs: int = 0
    passing_jobs: int = 0
    run_id: int = 0
    run_url: str = ""
    commit_sha: str = ""
    branch: str = ""
    error: str | None = None

    @property
    def failing_jobs(self) -> int:
        """Count of failed jobs."""
        return len(self.failed_jobs)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "failed_jobs": [j.to_dict() for j in self.failed_jobs],
            "warnings": self.warnings,
            "duration_ms": round(self.duration_ms, 1),
            "total_jobs": self.total_jobs,
            "passing_jobs": self.passing_jobs,
            "failing_jobs": self.failing_jobs,
            "run_id": self.run_id,
            "run_url": self.run_url,
            "commit_sha": self.commit_sha,
            "branch": self.branch,
            "error": self.error,
        }


# ── Failure classification ────────────────────────────────────────────────────


@dataclass
class FailureClassification:
    """A classified failure extracted from CI or review output.

    Attributes:
        category:    :class:`FailureCategory` this failure belongs to.
        severity:    :class:`Severity` of the failure.
        source:      Where the failure was detected (e.g. job name, file path).
        message:     Human-readable failure description.
        file_path:   Source file path if applicable.
        line:        Line number if applicable.
        rule:        Lint/type-check rule ID if applicable.
        raw_output:  Verbatim log fragment that produced this classification.
    """

    category: FailureCategory
    severity: Severity
    source: str
    message: str
    file_path: str = ""
    line: int = 0
    rule: str = ""
    raw_output: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "category": self.category.value,
            "severity": self.severity.value,
            "source": self.source,
            "message": self.message,
            "file_path": self.file_path,
            "line": self.line,
            "rule": self.rule,
            "raw_output": self.raw_output[:500],  # cap log excerpt
        }


# ── Recommendations ───────────────────────────────────────────────────────────


@dataclass
class Recommendation:
    """A single actionable improvement recommendation.

    Attributes:
        severity:     :class:`Severity` indicating urgency.
        category:     :class:`RecommendationCategory` grouping.
        title:        Short one-line title (≤ 80 chars).
        description:  Detailed explanation and suggested action.
        priority:     Numeric priority (1 = highest) used for sorting.
        source:       Where this recommendation was derived from.
        related_failures: References to :class:`FailureClassification` sources.
        auto_fixable: True when an automated fix is theoretically possible.
    """

    severity: Severity
    category: RecommendationCategory
    title: str
    description: str
    priority: int = 50
    source: str = ""
    related_failures: list[str] = field(default_factory=list)
    auto_fixable: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity.value,
            "category": self.category.value,
            "title": self.title,
            "description": self.description,
            "priority": self.priority,
            "source": self.source,
            "related_failures": self.related_failures,
            "auto_fixable": self.auto_fixable,
        }


# ── Review report ─────────────────────────────────────────────────────────────


@dataclass
class ReviewReport:
    """The full structured output of the Autonomous Review Engine.

    Attributes:
        pull_request:    PR number.
        summary:         :class:`ReviewSummary` with PR metadata.
        ci_result:       :class:`CIResult` with CI pipeline outcomes.
        classifications: All :class:`FailureClassification` objects found.
        recommendations: Prioritised :class:`Recommendation` list.
        overall_status:  :class:`OverallStatus` derived from CI + reviews.
        duplicate_comments: Groups of semantically duplicate review comments.
        generated_at:    UTC timestamp when the report was generated.
        analysis_duration_ms: Time taken to produce this report.
        error:           Set when the analysis could not complete.
    """

    pull_request: int
    summary: ReviewSummary | None = None
    ci_result: CIResult | None = None
    classifications: list[FailureClassification] = field(default_factory=list)
    recommendations: list[Recommendation] = field(default_factory=list)
    overall_status: OverallStatus = OverallStatus.UNKNOWN
    duplicate_comments: list[list[ReviewComment]] = field(default_factory=list)
    generated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    analysis_duration_ms: float = 0.0
    error: str | None = None

    @property
    def critical_count(self) -> int:
        """Number of CRITICAL recommendations."""
        return sum(
            1 for r in self.recommendations if r.severity == Severity.CRITICAL
        )

    @property
    def high_count(self) -> int:
        """Number of HIGH severity recommendations."""
        return sum(
            1 for r in self.recommendations if r.severity == Severity.HIGH
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "pull_request": self.pull_request,
            "summary": self.summary.to_dict() if self.summary else None,
            "ci_result": self.ci_result.to_dict() if self.ci_result else None,
            "classifications": [c.to_dict() for c in self.classifications],
            "recommendations": [r.to_dict() for r in self.recommendations],
            "overall_status": self.overall_status.value,
            "duplicate_comments": [
                [c.to_dict() for c in group]
                for group in self.duplicate_comments
            ],
            "generated_at": self.generated_at.isoformat(),
            "analysis_duration_ms": round(self.analysis_duration_ms, 1),
            "critical_count": self.critical_count,
            "high_count": self.high_count,
            "error": self.error,
        }
