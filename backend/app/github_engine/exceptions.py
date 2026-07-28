"""GitHub Engine exceptions — Sprint 19.

All GitHub-specific errors are rooted at :class:`GitHubEngineError` so
callers can catch the whole family with a single ``except`` clause.

Hierarchy::

    GitHubEngineError                 ← base
    ├── GitHubAuthError               ← token missing / invalid / expired
    ├── GitHubRepositoryError         ← repo not found / no access
    ├── GitHubBranchError             ← branch doesn't exist on remote
    ├── GitHubPullRequestError        ← PR creation / update failure
    │   └── GitHubPRAlreadyExistsError
    ├── GitHubReviewerError           ← reviewer assignment failure
    ├── GitHubLabelError              ← label apply / create failure
    ├── GitHubPushError               ← git push failure
    └── GitHubRateLimitError          ← 429 / secondary rate-limit hit

Design notes
------------
- Every exception carries a ``detail`` field with the raw GitHub API
  response body (or subprocess stderr) so callers can surface it in logs.
- Access tokens are **never** stored inside exceptions; callers must scrub
  them before constructing error messages.
- All exceptions are serialisable via :meth:`to_dict` for structured
  logging and API error responses.
"""

from __future__ import annotations

from typing import Any


class GitHubEngineError(Exception):
    """Base exception for all GitHub Engine failures.

    Args:
        message: Human-readable description of the failure.
        detail:  Optional low-level detail (API body, subprocess stderr).
        code:    Application-level error code string.
    """

    code: str = "GITHUB_ERROR"

    def __init__(
        self,
        message: str,
        *,
        detail: str = "",
        code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail
        if code is not None:
            self.code = code

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "error": self.__class__.__name__,
            "code": self.code,
            "message": self.message,
            "detail": self.detail,
        }

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"{self.__class__.__name__}("
            f"code={self.code!r}, message={self.message!r})"
        )


# ── Authentication ────────────────────────────────────────────────────────────


class GitHubAuthError(GitHubEngineError):
    """Raised when a GitHub token is missing, invalid, or expired.

    The token value is **never** included in the error message or detail.
    """

    code = "GITHUB_AUTH_ERROR"


# ── Repository ────────────────────────────────────────────────────────────────


class GitHubRepositoryError(GitHubEngineError):
    """Raised when the target repository cannot be found or accessed.

    Args:
        owner:      GitHub organisation or username.
        repository: Repository name.
    """

    code = "GITHUB_REPOSITORY_ERROR"

    def __init__(
        self,
        message: str,
        *,
        owner: str = "",
        repository: str = "",
        detail: str = "",
        code: str | None = None,
    ) -> None:
        super().__init__(message, detail=detail, code=code)
        self.owner = owner
        self.repository = repository

    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        d.update({"owner": self.owner, "repository": self.repository})
        return d


# ── Branch ────────────────────────────────────────────────────────────────────


class GitHubBranchError(GitHubEngineError):
    """Raised when a branch does not exist on the remote or cannot be pushed."""

    code = "GITHUB_BRANCH_ERROR"


# ── Pull request ──────────────────────────────────────────────────────────────


class GitHubPullRequestError(GitHubEngineError):
    """Raised when a pull request cannot be created or updated."""

    code = "GITHUB_PR_ERROR"


class GitHubPRAlreadyExistsError(GitHubPullRequestError):
    """Raised when a pull request already exists for the given head/base pair."""

    code = "GITHUB_PR_ALREADY_EXISTS"

    def __init__(
        self,
        message: str,
        *,
        existing_number: int = 0,
        detail: str = "",
        code: str | None = None,
    ) -> None:
        super().__init__(message, detail=detail, code=code)
        self.existing_number = existing_number

    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        d["existing_number"] = self.existing_number
        return d


# ── Reviewers ─────────────────────────────────────────────────────────────────


class GitHubReviewerError(GitHubEngineError):
    """Raised when a reviewer request partially or fully fails."""

    code = "GITHUB_REVIEWER_ERROR"


# ── Labels ────────────────────────────────────────────────────────────────────


class GitHubLabelError(GitHubEngineError):
    """Raised when label assignment fails."""

    code = "GITHUB_LABEL_ERROR"


# ── Push ──────────────────────────────────────────────────────────────────────


class GitHubPushError(GitHubEngineError):
    """Raised when ``git push`` to the remote fails.

    Args:
        branch: Branch name that could not be pushed.
        remote: Remote name (typically ``"origin"``).
        stderr: Raw stderr output from the git process.
    """

    code = "GITHUB_PUSH_ERROR"

    def __init__(
        self,
        message: str,
        *,
        branch: str = "",
        remote: str = "origin",
        stderr: str = "",
        detail: str = "",
        code: str | None = None,
    ) -> None:
        super().__init__(message, detail=detail or stderr, code=code)
        self.branch = branch
        self.remote = remote

    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        d.update({"branch": self.branch, "remote": self.remote})
        return d


# ── Rate limiting ─────────────────────────────────────────────────────────────


class GitHubRateLimitError(GitHubEngineError):
    """Raised when GitHub returns a 429 or secondary rate-limit response.

    Args:
        retry_after: Seconds to wait before retrying (0 if unknown).
    """

    code = "GITHUB_RATE_LIMIT"

    def __init__(
        self,
        message: str,
        *,
        retry_after: int = 0,
        detail: str = "",
        code: str | None = None,
    ) -> None:
        super().__init__(message, detail=detail, code=code)
        self.retry_after = retry_after

    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        d["retry_after"] = self.retry_after
        return d
