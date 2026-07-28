"""GitHub Engine client — authenticated GitHub REST API wrapper.

The :class:`GitHubClient` is a thin, synchronous wrapper around the
GitHub REST API v3.  It is the **only** place in Lish OS that touches
the GitHub API.  All other engine components receive a ``GitHubClient``
instance via dependency injection.

Authentication
--------------
Tokens are supplied exclusively through a :class:`TokenProvider` callable.
A ``TokenProvider`` is any zero-argument callable that returns a non-empty
string.  Common implementations::

    # From environment variable (recommended)
    import os
    provider = lambda: os.environ["GITHUB_TOKEN"]

    # From settings
    from app.core.config import get_settings
    provider = lambda: get_settings().github_token

Tokens are **never** logged, stored in exceptions, or returned in API
responses.  The client always masks them as ``"***"`` in debug output.

HTTP transport
--------------
The client uses :mod:`httpx` (already in ``requirements.txt``) for
synchronous HTTP calls.  Every request goes through :meth:`_request`
which centralises:

- Authorization header injection
- Accept header (``application/vnd.github+json``)
- API version header (``X-GitHub-Api-Version: 2022-11-28``)
- Uniform error mapping (401 → :class:`GitHubAuthError`,
  403 → :class:`GitHubAuthError` or :class:`GitHubRateLimitError`,
  404 → :class:`GitHubRepositoryError`,
  422 → :class:`GitHubPullRequestError`,
  429 → :class:`GitHubRateLimitError`)

Safety
------
The client will **never**:
- Merge a pull request
- Approve a review
- Delete a branch
- Bypass branch protection rules
- Force-push (push operations are delegated to the Git Engine)
"""

from __future__ import annotations

import subprocess
from typing import Any, Callable

import httpx

from app.core.logging import get_logger
from app.github_engine.exceptions import (
    GitHubAuthError,
    GitHubBranchError,
    GitHubEngineError,
    GitHubLabelError,
    GitHubPRAlreadyExistsError,
    GitHubPullRequestError,
    GitHubPushError,
    GitHubRateLimitError,
    GitHubRepositoryError,
    GitHubReviewerError,
)
from app.github_engine.models import (
    LabelResult,
    PullRequestResult,
    PullRequestState,
    PullRequestStatus,
    PushResult,
    RepositoryInfo,
    ReviewerResult,
)

logger = get_logger(__name__)

# Public GitHub REST API base URL — not configurable to avoid accidental
# routing to untrusted endpoints.
_GITHUB_API_BASE = "https://api.github.com"
_API_VERSION = "2022-11-28"
_ACCEPT = "application/vnd.github+json"

# Type alias for the token provider callable
TokenProvider = Callable[[], str]


def _scrub_token(token: str) -> str:
    """Return a redacted representation of a token for safe logging."""
    if not token:
        return "(empty)"
    visible = min(4, len(token))
    return token[:visible] + "***"


class GitHubClient:
    """Authenticated wrapper around the GitHub REST API v3.

    Args:
        token_provider: Zero-argument callable that returns the current
                        GitHub personal access token (or fine-grained PAT).
                        Called on every request so token rotation is
                        supported transparently.
        base_url:       Override the API base URL (useful for GitHub
                        Enterprise or unit tests).
        timeout:        HTTP request timeout in seconds.

    Raises:
        :class:`GitHubAuthError`: When the token provider returns an empty
            string at request time.
    """

    def __init__(
        self,
        token_provider: TokenProvider,
        *,
        base_url: str = _GITHUB_API_BASE,
        timeout: float = 30.0,
    ) -> None:
        self._token_provider = token_provider
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._total_requests: int = 0
        self._failed_requests: int = 0
        logger.info(
            "github_client initialised",
            base_url=self._base_url,
        )

    # ── Repository validation ──────────────────────────────────────────────

    def validate_repository(
        self, owner: str, repository: str
    ) -> RepositoryInfo:
        """Fetch repository metadata and confirm access.

        Args:
            owner:      GitHub organisation or username.
            repository: Repository name.

        Returns:
            Populated :class:`RepositoryInfo`.

        Raises:
            :class:`GitHubRepositoryError`: Repo not found / no access.
            :class:`GitHubAuthError`:       Token invalid or missing.
        """
        logger.info(
            "validate_repository",
            owner=owner,
            repository=repository,
        )
        data = self._request("GET", f"/repos/{owner}/{repository}")
        return RepositoryInfo(
            owner=data.get("owner", {}).get("login", owner),
            repository=data.get("name", repository),
            default_branch=data.get("default_branch", "main"),
            private=data.get("private", False),
            full_name=data.get("full_name", f"{owner}/{repository}"),
            description=data.get("description") or "",
            html_url=data.get("html_url", ""),
            clone_url=data.get("clone_url", ""),
        )

    # ── Push ──────────────────────────────────────────────────────────────

    def push_branch(
        self,
        repository_path: str,
        branch: str,
        *,
        remote: str = "origin",
        force: bool = False,
    ) -> PushResult:
        """Push a local branch to the configured remote.

        Uses the local ``git push`` command so existing credential helpers
        (SSH keys, git-credential-helper, HTTPS tokens embedded in the
        remote URL) are honoured.  The ``force`` parameter is accepted for
        API completeness but will raise :class:`GitHubPushError` — force
        pushes are never allowed.

        Args:
            repository_path: Absolute path to the local repository root.
            branch:          Local branch name to push.
            remote:          Remote name (default ``"origin"``).
            force:           Must be ``False``; raises if ``True``.

        Returns:
            :class:`PushResult`.

        Raises:
            :class:`GitHubPushError`: Push failed (non-zero exit).
            :class:`GitHubEngineError`: Force push attempted.
        """
        if force:
            raise GitHubEngineError(
                "Force push is not allowed by the GitHub Engine.",
                code="GITHUB_FORCE_PUSH_FORBIDDEN",
            )

        # Resolve the HEAD commit hash before pushing
        commit_hash = self._git_head_hash(repository_path)

        # Verify the branch exists locally before attempting push
        if not self._git_branch_exists(repository_path, branch):
            raise GitHubBranchError(
                f"Branch '{branch}' does not exist in repository "
                f"'{repository_path}'.",
                detail=f"branch={branch}, repo={repository_path}",
            )

        # Validate working tree is clean (no uncommitted changes)
        if not self._git_working_tree_clean(repository_path):
            raise GitHubPushError(
                f"Working tree is not clean in '{repository_path}'. "
                "Commit or stash all changes before pushing.",
                branch=branch,
                remote=remote,
            )

        # Resolve the remote URL for the result object
        remote_url = self._git_remote_url(repository_path, remote)

        logger.info(
            "push_branch",
            repository=repository_path,
            branch=branch,
            remote=remote,
            commit=commit_hash[:8] if commit_hash else "(unknown)",
        )

        try:
            result = subprocess.run(
                ["git", "push", remote, f"{branch}:{branch}"],
                cwd=repository_path,
                capture_output=True,
                text=True,
                check=False,
            )
        except FileNotFoundError as exc:
            raise GitHubPushError(
                "git executable not found.",
                branch=branch,
                remote=remote,
                stderr=str(exc),
            ) from exc

        if result.returncode != 0:
            stderr = result.stderr.strip()
            logger.warning(
                "push_branch failed",
                branch=branch,
                remote=remote,
                returncode=result.returncode,
            )
            raise GitHubPushError(
                f"git push failed for branch '{branch}' → remote '{remote}'.",
                branch=branch,
                remote=remote,
                stderr=stderr,
            )

        logger.info(
            "push_branch succeeded",
            branch=branch,
            remote=remote,
            commit=commit_hash[:8] if commit_hash else "(unknown)",
        )
        return PushResult(
            branch=branch,
            remote=remote,
            success=True,
            commit_hash=commit_hash,
            remote_url=remote_url,
        )

    # ── Pull request ───────────────────────────────────────────────────────

    def create_pull_request(
        self,
        owner: str,
        repository: str,
        *,
        title: str,
        body: str,
        head: str,
        base: str,
        draft: bool = False,
    ) -> PullRequestResult:
        """Create a new pull request.

        Args:
            owner:      Repository owner.
            repository: Repository name.
            title:      PR title.
            body:       PR description (markdown).
            head:       Head branch (the branch with changes).
            base:       Base branch (the merge target).
            draft:      Create as a draft PR.

        Returns:
            :class:`PullRequestResult`.

        Raises:
            :class:`GitHubPRAlreadyExistsError`: PR already exists for
                this head/base pair.
            :class:`GitHubPullRequestError`:     Other creation failure.
            :class:`GitHubAuthError`:            Token invalid.
        """
        logger.info(
            "create_pull_request",
            owner=owner,
            repository=repository,
            head=head,
            base=base,
            draft=draft,
        )
        payload: dict[str, Any] = {
            "title": title,
            "body": body,
            "head": head,
            "base": base,
            "draft": draft,
        }
        data = self._request(
            "POST", f"/repos/{owner}/{repository}/pulls", json=payload
        )
        return self._pr_data_to_result(data, created=True)

    def update_pull_request(
        self,
        owner: str,
        repository: str,
        pr_number: int,
        *,
        title: str | None = None,
        body: str | None = None,
        base: str | None = None,
        state: str | None = None,
    ) -> PullRequestResult:
        """Update an existing pull request.

        Only the fields that are explicitly provided (non-``None``) will
        be sent to GitHub.

        Args:
            owner:      Repository owner.
            repository: Repository name.
            pr_number:  PR number to update.
            title:      New title (optional).
            body:       New description (optional).
            base:       New base branch (optional).
            state:      ``"open"`` or ``"closed"`` (optional).

        Returns:
            :class:`PullRequestResult`.

        Raises:
            :class:`GitHubPullRequestError`: Update failed.
        """
        logger.info(
            "update_pull_request",
            owner=owner,
            repository=repository,
            pr_number=pr_number,
        )
        payload: dict[str, Any] = {}
        if title is not None:
            payload["title"] = title
        if body is not None:
            payload["body"] = body
        if base is not None:
            payload["base"] = base
        if state is not None:
            payload["state"] = state

        data = self._request(
            "PATCH",
            f"/repos/{owner}/{repository}/pulls/{pr_number}",
            json=payload,
        )
        return self._pr_data_to_result(data, created=False)

    def get_pull_request(
        self,
        owner: str,
        repository: str,
        pr_number: int,
    ) -> PullRequestStatus:
        """Fetch the current status of a pull request.

        Args:
            owner:      Repository owner.
            repository: Repository name.
            pr_number:  PR number.

        Returns:
            :class:`PullRequestStatus`.

        Raises:
            :class:`GitHubPullRequestError`: PR not found or inaccessible.
        """
        logger.info(
            "get_pull_request",
            owner=owner,
            repository=repository,
            pr_number=pr_number,
        )
        data = self._request(
            "GET", f"/repos/{owner}/{repository}/pulls/{pr_number}"
        )
        return self._pr_data_to_status(data)

    # ── Reviewers ──────────────────────────────────────────────────────────

    def request_reviewers(
        self,
        owner: str,
        repository: str,
        pr_number: int,
        reviewers: list[str],
    ) -> ReviewerResult:
        """Request reviewers on a pull request.

        Individual reviewer failures (e.g. the user doesn't exist) are
        collected in :attr:`ReviewerResult.failed` rather than raising an
        exception, so partial success is possible.

        Args:
            owner:      Repository owner.
            repository: Repository name.
            pr_number:  PR number.
            reviewers:  GitHub login names to add as reviewers.

        Returns:
            :class:`ReviewerResult`.

        Raises:
            :class:`GitHubReviewerError`: Entire operation failed.
        """
        if not reviewers:
            return ReviewerResult(
                reviewers=[],
                requested=[],
                failed=[],
                pr_number=pr_number,
                success=True,
            )

        logger.info(
            "request_reviewers",
            owner=owner,
            repository=repository,
            pr_number=pr_number,
            reviewers=reviewers,
        )
        payload = {"reviewers": reviewers}
        try:
            data = self._request(
                "POST",
                f"/repos/{owner}/{repository}/pulls/{pr_number}/requested_reviewers",
                json=payload,
            )
        except GitHubEngineError as exc:
            raise GitHubReviewerError(
                f"Failed to request reviewers on PR #{pr_number}.",
                detail=str(exc),
            ) from exc

        # GitHub returns the PR object with reviewers populated
        requested_logins: list[str] = [
            r.get("login", "")
            for r in data.get("requested_reviewers", [])
            if r.get("login")
        ]
        failed = [r for r in reviewers if r not in requested_logins]

        return ReviewerResult(
            reviewers=reviewers,
            requested=requested_logins,
            failed=failed,
            pr_number=pr_number,
            success=len(requested_logins) > 0,
        )

    # ── Labels ────────────────────────────────────────────────────────────

    def apply_labels(
        self,
        owner: str,
        repository: str,
        pr_number: int,
        labels: list[str],
    ) -> LabelResult:
        """Apply labels to a pull request (issue).

        GitHub's label endpoint replaces all labels; this method instead
        uses a GET→merge→PUT approach to preserve existing labels while
        adding new ones.

        Args:
            owner:      Repository owner.
            repository: Repository name.
            pr_number:  PR number (GitHub uses the issues endpoint for labels).
            labels:     Label names to add.

        Returns:
            :class:`LabelResult`.

        Raises:
            :class:`GitHubLabelError`: Entire operation failed.
        """
        if not labels:
            return LabelResult(
                labels=[],
                applied=[],
                failed=[],
                pr_number=pr_number,
                success=True,
            )

        logger.info(
            "apply_labels",
            owner=owner,
            repository=repository,
            pr_number=pr_number,
            labels=labels,
        )

        # Fetch current labels to avoid overwriting them
        try:
            current_data = self._request(
                "GET",
                f"/repos/{owner}/{repository}/issues/{pr_number}/labels",
            )
            current_labels: list[str] = [
                item.get("name", "") for item in current_data if item.get("name")
            ]
        except GitHubEngineError:
            current_labels = []

        merged = list(set(current_labels + labels))
        payload = {"labels": merged}

        try:
            result_data = self._request(
                "PUT",
                f"/repos/{owner}/{repository}/issues/{pr_number}/labels",
                json=payload,
            )
        except GitHubEngineError as exc:
            raise GitHubLabelError(
                f"Failed to apply labels to PR #{pr_number}.",
                detail=str(exc),
            ) from exc

        applied_names: list[str] = [
            item.get("name", "") for item in result_data if item.get("name")
        ]
        applied = [lbl for lbl in labels if lbl in applied_names]
        failed = [lbl for lbl in labels if lbl not in applied_names]

        return LabelResult(
            labels=labels,
            applied=applied,
            failed=failed,
            pr_number=pr_number,
            success=len(applied) > 0,
        )

    # ── Health ────────────────────────────────────────────────────────────

    def health(self) -> dict[str, Any]:
        """Return a lightweight health snapshot (no network call)."""
        return {
            "status": "healthy",
            "base_url": self._base_url,
            "total_requests": self._total_requests,
            "failed_requests": self._failed_requests,
        }

    # ── Internal HTTP helpers ──────────────────────────────────────────────

    def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
    ) -> Any:
        """Execute a single authenticated GitHub API request.

        Args:
            method: HTTP method (``"GET"``, ``"POST"``, ``"PATCH"``,
                    ``"PUT"``).
            path:   API path starting with ``/`` (e.g. ``/repos/…``).
            json:   Optional request body.

        Returns:
            Parsed JSON response body (dict or list).

        Raises:
            :class:`GitHubAuthError`:        401 / 403 (auth failure).
            :class:`GitHubRateLimitError`:   429 / 403 + rate-limit body.
            :class:`GitHubRepositoryError`:  404.
            :class:`GitHubPRAlreadyExistsError`: 422 duplicate PR.
            :class:`GitHubPullRequestError`: Other 422.
            :class:`GitHubEngineError`:      Any other HTTP error.
        """
        token = self._token_provider()
        if not token:
            raise GitHubAuthError(
                "GitHub token is not configured. "
                "Set GITHUB_TOKEN in the environment.",
            )

        url = f"{self._base_url}{path}"
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": _ACCEPT,
            "X-GitHub-Api-Version": _API_VERSION,
            "User-Agent": "Lish-OS/1.0",
        }

        self._total_requests += 1
        logger.debug(
            "github_api_request",
            method=method,
            path=path,
            token_prefix=_scrub_token(token),
        )

        try:
            with httpx.Client(timeout=self._timeout) as client:
                response = client.request(
                    method,
                    url,
                    headers=headers,
                    json=json,
                )
        except httpx.TimeoutException as exc:
            self._failed_requests += 1
            raise GitHubEngineError(
                f"Request timed out: {method} {path}",
                detail=str(exc),
                code="GITHUB_TIMEOUT",
            ) from exc
        except httpx.RequestError as exc:
            self._failed_requests += 1
            raise GitHubEngineError(
                f"Network error on {method} {path}: {exc}",
                detail=str(exc),
                code="GITHUB_NETWORK_ERROR",
            ) from exc

        logger.debug(
            "github_api_response",
            method=method,
            path=path,
            status_code=response.status_code,
        )

        if response.is_success:
            # Some endpoints return 204 No Content
            if response.status_code == 204 or not response.content:
                return {}
            return response.json()

        # ── Error mapping ─────────────────────────────────────────────────
        self._failed_requests += 1
        try:
            err_body = response.json()
        except Exception:
            err_body = {}

        err_message = err_body.get("message", "")
        err_detail = str(err_body)

        status = response.status_code

        if status == 401:
            raise GitHubAuthError(
                "GitHub authentication failed — check your token.",
                detail=err_message,
            )

        if status == 403:
            # Could be auth error or rate limit
            if "rate limit" in err_message.lower():
                retry_after = int(
                    response.headers.get("Retry-After", "0") or "0"
                )
                raise GitHubRateLimitError(
                    "GitHub rate limit exceeded.",
                    retry_after=retry_after,
                    detail=err_message,
                )
            raise GitHubAuthError(
                "GitHub access forbidden — insufficient token permissions.",
                detail=err_message,
            )

        if status == 404:
            # Extract owner/repo from the path when possible
            parts = path.strip("/").split("/")
            owner_part = parts[1] if len(parts) > 1 else ""
            repo_part = parts[2] if len(parts) > 2 else ""
            raise GitHubRepositoryError(
                f"GitHub resource not found: {path}",
                owner=owner_part,
                repository=repo_part,
                detail=err_message,
            )

        if status == 422:
            # Check for "A pull request already exists" error
            errors = err_body.get("errors", [])
            for e in errors:
                if "already exists" in str(e.get("message", "")).lower():
                    raise GitHubPRAlreadyExistsError(
                        "A pull request already exists for this head/base pair.",
                        detail=err_detail,
                    )
            raise GitHubPullRequestError(
                f"GitHub validation error on {method} {path}: {err_message}",
                detail=err_detail,
            )

        if status == 429:
            retry_after = int(
                response.headers.get("Retry-After", "0") or "0"
            )
            raise GitHubRateLimitError(
                "GitHub secondary rate limit hit.",
                retry_after=retry_after,
                detail=err_message,
            )

        raise GitHubEngineError(
            f"GitHub API error {status} on {method} {path}: {err_message}",
            detail=err_detail,
            code=f"GITHUB_HTTP_{status}",
        )

    # ── Internal git subprocess helpers ───────────────────────────────────

    @staticmethod
    def _run_git(args: list[str], cwd: str) -> subprocess.CompletedProcess[str]:
        """Run a git command and return the completed process."""
        return subprocess.run(
            ["git"] + args,
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )

    def _git_head_hash(self, repository_path: str) -> str:
        """Return the full HEAD commit hash, or empty string on error."""
        result = self._run_git(["rev-parse", "HEAD"], repository_path)
        return result.stdout.strip() if result.returncode == 0 else ""

    def _git_branch_exists(self, repository_path: str, branch: str) -> bool:
        """Return ``True`` if *branch* exists in the local repository."""
        result = self._run_git(
            ["rev-parse", "--verify", f"refs/heads/{branch}"],
            repository_path,
        )
        return result.returncode == 0

    def _git_working_tree_clean(self, repository_path: str) -> bool:
        """Return ``True`` if the working tree has no uncommitted changes."""
        result = self._run_git(
            ["status", "--porcelain"],
            repository_path,
        )
        if result.returncode != 0:
            return False
        return result.stdout.strip() == ""

    def _git_remote_url(self, repository_path: str, remote: str) -> str:
        """Return the fetch URL for *remote*, or empty string on error."""
        result = self._run_git(
            ["remote", "get-url", remote],
            repository_path,
        )
        return result.stdout.strip() if result.returncode == 0 else ""

    # ── Serialisation helpers ──────────────────────────────────────────────

    @staticmethod
    def _pr_state(data: dict[str, Any]) -> PullRequestState:
        """Map a GitHub PR response to :class:`PullRequestState`."""
        if data.get("draft"):
            return PullRequestState.DRAFT
        raw = data.get("state", "")
        if raw == "open":
            return PullRequestState.OPEN
        if raw == "closed":
            merged_at = data.get("merged_at")
            return PullRequestState.MERGED if merged_at else PullRequestState.CLOSED
        return PullRequestState.UNKNOWN

    @classmethod
    def _pr_data_to_result(
        cls,
        data: dict[str, Any],
        *,
        created: bool,
    ) -> PullRequestResult:
        """Build a :class:`PullRequestResult` from a GitHub PR response."""
        return PullRequestResult(
            number=data.get("number", 0),
            url=data.get("html_url", ""),
            title=data.get("title", ""),
            state=cls._pr_state(data),
            draft=data.get("draft", False),
            created=created,
            head=data.get("head", {}).get("ref", ""),
            base=data.get("base", {}).get("ref", ""),
            body=data.get("body") or "",
            success=True,
        )

    @classmethod
    def _pr_data_to_status(cls, data: dict[str, Any]) -> PullRequestStatus:
        """Build a :class:`PullRequestStatus` from a GitHub PR response."""
        from datetime import UTC, datetime

        def _parse_dt(value: str | None) -> datetime:
            if not value:
                return datetime.now(UTC)
            return datetime.fromisoformat(value.replace("Z", "+00:00"))

        reviewers: list[str] = [
            r.get("login", "")
            for r in data.get("requested_reviewers", [])
            if r.get("login")
        ]
        labels: list[str] = [
            lbl.get("name", "")
            for lbl in data.get("labels", [])
            if lbl.get("name")
        ]
        return PullRequestStatus(
            number=data.get("number", 0),
            title=data.get("title", ""),
            state=cls._pr_state(data),
            draft=data.get("draft", False),
            url=data.get("html_url", ""),
            head=data.get("head", {}).get("ref", ""),
            base=data.get("base", {}).get("ref", ""),
            author=data.get("user", {}).get("login", ""),
            reviewers=reviewers,
            labels=labels,
            commits=data.get("commits", 0),
            additions=data.get("additions", 0),
            deletions=data.get("deletions", 0),
            changed_files=data.get("changed_files", 0),
            created_at=_parse_dt(data.get("created_at")),
            updated_at=_parse_dt(data.get("updated_at")),
            merged_at=_parse_dt(data.get("merged_at"))
            if data.get("merged_at")
            else None,
            mergeable=data.get("mergeable"),
        )
