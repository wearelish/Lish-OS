"""GitHub Engine models — typed data structures for Sprint 19.

All models are plain dataclasses (not Pydantic) so they can be used
freely inside the engine without Pydantic overhead at import time.
The API layer has its own Pydantic response schemas in
``app/api/v1/github.py``.

Model inventory
---------------
RepositoryInfo       — validated GitHub repository metadata
PullRequestResult    — outcome of a create / update PR operation
PushResult           — outcome of pushing a branch to a remote
ReviewerResult       — outcome of requesting reviewers on a PR
LabelResult          — outcome of applying labels to a PR
PullRequestStatus    — snapshot of an existing PR fetched from GitHub
GitHubOperationStatus — success / failed / skipped enum
PullRequestState     — open / closed / merged enum
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


# ── Enums ─────────────────────────────────────────────────────────────────────


class GitHubOperationStatus(StrEnum):
    """Outcome of a GitHub Engine operation."""

    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class PullRequestState(StrEnum):
    """Current lifecycle state of a pull request."""

    OPEN = "open"
    CLOSED = "closed"
    MERGED = "merged"
    DRAFT = "draft"
    UNKNOWN = "unknown"


# ── Core models ───────────────────────────────────────────────────────────────


@dataclass
class RepositoryInfo:
    """Validated metadata for a GitHub repository.

    Attributes:
        owner:          GitHub organisation or username that owns the repo.
        repository:     Repository name (without the owner prefix).
        default_branch: The repository's default branch (e.g. ``"main"``).
        private:        ``True`` if the repository is private.
        full_name:      ``owner/repository`` convenience string.
        description:    Repository description, if any.
        html_url:       Web URL of the repository.
        clone_url:      HTTPS clone URL.
        error:          Set when the repository could not be validated.
    """

    owner: str
    repository: str
    default_branch: str = "main"
    private: bool = False
    full_name: str = ""
    description: str = ""
    html_url: str = ""
    clone_url: str = ""
    error: str | None = None

    def __post_init__(self) -> None:
        if not self.full_name and self.owner and self.repository:
            self.full_name = f"{self.owner}/{self.repository}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "owner": self.owner,
            "repository": self.repository,
            "default_branch": self.default_branch,
            "private": self.private,
            "full_name": self.full_name,
            "description": self.description,
            "html_url": self.html_url,
            "clone_url": self.clone_url,
            "error": self.error,
        }


@dataclass
class PullRequestResult:
    """Result of a pull request create or update operation.

    Attributes:
        number:  PR number on GitHub (0 on failure).
        url:     HTML URL of the pull request.
        title:   PR title as accepted by GitHub.
        state:   Current :class:`PullRequestState`.
        draft:   Whether the PR was created as a draft.
        created: ``True`` when the PR was newly created; ``False`` when
                 an existing PR was updated.
        head:    Head branch name.
        base:    Base branch name.
        body:    PR description body.
        success: Whether the operation completed without error.
        error:   Error message if ``success`` is ``False``.
    """

    number: int
    url: str
    title: str
    state: PullRequestState
    draft: bool
    created: bool
    head: str = ""
    base: str = ""
    body: str = ""
    success: bool = True
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "number": self.number,
            "url": self.url,
            "title": self.title,
            "state": self.state.value,
            "draft": self.draft,
            "created": self.created,
            "head": self.head,
            "base": self.base,
            "body": self.body,
            "success": self.success,
            "error": self.error,
        }


@dataclass
class PushResult:
    """Result of pushing a local branch to a remote.

    Attributes:
        branch:      Local branch name that was pushed.
        remote:      Remote name (usually ``"origin"``).
        success:     Whether the push completed without error.
        commit_hash: The HEAD commit hash at the time of the push.
        remote_url:  The remote's fetch/push URL.
        error:       Error message if ``success`` is ``False``.
    """

    branch: str
    remote: str
    success: bool
    commit_hash: str = ""
    remote_url: str = ""
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "branch": self.branch,
            "remote": self.remote,
            "success": self.success,
            "commit_hash": self.commit_hash,
            "remote_url": self.remote_url,
            "error": self.error,
        }


@dataclass
class ReviewerResult:
    """Result of requesting reviewers on a pull request.

    Attributes:
        reviewers:  All reviewers that were requested (logins).
        requested:  Reviewers successfully added.
        failed:     Reviewers that could not be added (not found, etc.).
        pr_number:  Pull request number.
        success:    Whether at least one reviewer was added.
        error:      Error message when the whole operation failed.
    """

    reviewers: list[str] = field(default_factory=list)
    requested: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    pr_number: int = 0
    success: bool = True
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "reviewers": self.reviewers,
            "requested": self.requested,
            "failed": self.failed,
            "pr_number": self.pr_number,
            "success": self.success,
            "error": self.error,
        }


@dataclass
class LabelResult:
    """Result of applying labels to a pull request.

    Attributes:
        labels:   All labels that were requested.
        applied:  Labels successfully applied.
        failed:   Labels that could not be applied (not found, etc.).
        pr_number: Pull request number.
        success:  Whether at least one label was applied.
        error:    Error message when the whole operation failed.
    """

    labels: list[str] = field(default_factory=list)
    applied: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    pr_number: int = 0
    success: bool = True
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "labels": self.labels,
            "applied": self.applied,
            "failed": self.failed,
            "pr_number": self.pr_number,
            "success": self.success,
            "error": self.error,
        }


@dataclass
class PullRequestStatus:
    """Live snapshot of a pull request fetched from GitHub.

    Attributes:
        number:      PR number.
        title:       PR title.
        state:       Current :class:`PullRequestState`.
        draft:       Whether the PR is in draft state.
        url:         HTML URL.
        head:        Head branch name.
        base:        Base branch name.
        author:      GitHub login of the PR author.
        reviewers:   Requested reviewer logins.
        labels:      Label names currently applied.
        commits:     Number of commits in the PR.
        additions:   Total lines added.
        deletions:   Total lines removed.
        changed_files: Number of files changed.
        created_at:  When the PR was opened.
        updated_at:  When the PR was last updated.
        merged_at:   When the PR was merged (``None`` if not merged).
        mergeable:   ``True`` if GitHub reports the PR is mergeable.
        error:       Set when the status could not be retrieved.
    """

    number: int
    title: str
    state: PullRequestState
    draft: bool
    url: str
    head: str = ""
    base: str = ""
    author: str = ""
    reviewers: list[str] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)
    commits: int = 0
    additions: int = 0
    deletions: int = 0
    changed_files: int = 0
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    merged_at: datetime | None = None
    mergeable: bool | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "number": self.number,
            "title": self.title,
            "state": self.state.value,
            "draft": self.draft,
            "url": self.url,
            "head": self.head,
            "base": self.base,
            "author": self.author,
            "reviewers": self.reviewers,
            "labels": self.labels,
            "commits": self.commits,
            "additions": self.additions,
            "deletions": self.deletions,
            "changed_files": self.changed_files,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "merged_at": self.merged_at.isoformat() if self.merged_at else None,
            "mergeable": self.mergeable,
            "error": self.error,
        }


@dataclass
class GitHubError:
    """Structured error returned by any GitHub Engine operation.

    Attributes:
        operation: The operation that failed (e.g. ``"create_pr"``).
        message:   Human-readable error description.
        detail:    Optional low-level detail (e.g. GitHub API response body).
        code:      Application-level error code string.
    """

    operation: str
    message: str
    detail: str = ""
    code: str = "GITHUB_ERROR"

    def to_dict(self) -> dict[str, Any]:
        return {
            "operation": self.operation,
            "message": self.message,
            "detail": self.detail,
            "code": self.code,
        }
