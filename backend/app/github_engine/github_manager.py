"""GitHub Engine manager — async facade for Sprint 19.

:class:`GitHubManager` is the single public entry point for all GitHub
operations.  It composes the three engine sub-components and presents a
clean ``async``-compatible API to the rest of Lish OS.

Architecture::

    GitHubManager
    ├── GitHubClient      — authenticated GitHub REST API wrapper
    ├── PullRequestBuilder — title / body / label assembly + PR creation
    └── ReviewManager     — reviewer assignment (no auto-approve)

Every public method is ``async`` and wraps synchronous subprocess /
HTTP I/O with ``asyncio.to_thread`` so callers can ``await`` without
blocking the event loop.

Engineering integration
-----------------------
:class:`~app.engineering.engineering_manager.EngineeringManager` calls
the following methods to complete the end-to-end PR workflow::

    # Push the feature branch to the remote
    push = await github_manager.push_branch(repo, "feature/sprint-19")

    # Create the pull request
    pr = await github_manager.create_pull_request(
        owner="acme",
        repository="platform",
        head="feature/sprint-19",
        base="main",
        commits=commits,
        diff=diff,
    )

Safety
------
The manager inherits all safety guarantees of its sub-components:

- No force-push.
- No auto-merge.
- No auto-approve.
- No branch-protection bypass.
- Tokens are never logged or surfaced in responses.
- Working tree must be clean before push.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from app.core.logging import get_logger
from app.github_engine.github_client import GitHubClient, TokenProvider
from app.github_engine.labels import LabelCatalogue
from app.github_engine.models import (
    LabelResult,
    PullRequestResult,
    PullRequestStatus,
    PushResult,
    RepositoryInfo,
    ReviewerResult,
)
from app.github_engine.pull_request_builder import PullRequestBuilder
from app.github_engine.review_manager import ReviewManager

if TYPE_CHECKING:
    from app.git_engine.models import CommitEntry, DiffResult

logger = get_logger(__name__)


class GitHubManager:
    """Coordinates all GitHub Engine operations for Lish OS.

    Args:
        token_provider: Zero-argument callable returning the current
                        GitHub personal access token.  Must return a
                        non-empty string at call time.
        base_url:       Override the GitHub API base URL (for testing or
                        GitHub Enterprise).
        timeout:        HTTP request timeout in seconds.
    """

    def __init__(
        self,
        token_provider: TokenProvider,
        *,
        base_url: str = "https://api.github.com",
        timeout: float = 30.0,
    ) -> None:
        self._token_provider = token_provider
        self._client = GitHubClient(
            token_provider,
            base_url=base_url,
            timeout=timeout,
        )
        self._catalogue = LabelCatalogue()
        self._builder = PullRequestBuilder(self._client, self._catalogue)
        self._review_manager = ReviewManager(self._client)

        self._total_operations: int = 0
        self._failed_operations: int = 0
        self._last_operation: datetime | None = None

        logger.info("github_manager initialised")

    # ── Repository ─────────────────────────────────────────────────────────

    async def validate_repository(
        self, owner: str, repository: str
    ) -> RepositoryInfo:
        """Validate that a GitHub repository is accessible.

        Args:
            owner:      GitHub organisation or username.
            repository: Repository name.

        Returns:
            Populated :class:`RepositoryInfo`.
        """
        self._record_call()
        try:
            return await asyncio.to_thread(
                self._client.validate_repository, owner, repository
            )
        except Exception:
            self._failed_operations += 1
            raise

    # ── Push ───────────────────────────────────────────────────────────────

    async def push_branch(
        self,
        repository_path: str,
        branch: str,
        *,
        remote: str = "origin",
    ) -> PushResult:
        """Push a local branch to the configured remote.

        Args:
            repository_path: Absolute path to the local repository.
            branch:          Branch name to push.
            remote:          Remote name (default ``"origin"``).

        Returns:
            :class:`PushResult`.
        """
        self._record_call()
        logger.info(
            "github_manager.push_branch",
            repository=repository_path,
            branch=branch,
            remote=remote,
        )
        try:
            result = await asyncio.to_thread(
                self._client.push_branch,
                repository_path,
                branch,
                remote=remote,
            )
            if not result.success:
                self._failed_operations += 1
            return result
        except Exception:
            self._failed_operations += 1
            raise

    # ── Pull request ────────────────────────────────────────────────────────

    async def create_pull_request(
        self,
        owner: str,
        repository: str,
        *,
        head: str,
        base: str,
        commits: "list[CommitEntry] | None" = None,
        diff: "DiffResult | None" = None,
        title_override: str = "",
        preamble: str = "",
        draft: bool = False,
        apply_labels: bool = True,
    ) -> PullRequestResult:
        """Build and submit a new pull request.

        Args:
            owner:          Repository owner.
            repository:     Repository name.
            head:           Head branch (source of changes).
            base:           Base branch (merge target).
            commits:        Recent commit history for title/body/labels.
            diff:           Diff result for body/labels.
            title_override: Override the auto-generated title.
            preamble:       Custom text prepended to the PR description.
            draft:          Create as a draft PR.
            apply_labels:   Auto-apply suggested labels after creation.

        Returns:
            :class:`PullRequestResult`.
        """
        self._record_call()
        logger.info(
            "github_manager.create_pull_request",
            owner=owner,
            repository=repository,
            head=head,
            base=base,
        )
        try:
            result = await asyncio.to_thread(
                self._builder.create,
                owner,
                repository,
                head=head,
                base=base,
                commits=commits,
                diff=diff,
                title_override=title_override,
                preamble=preamble,
                draft=draft,
                apply_labels=apply_labels,
            )
            if not result.success:
                self._failed_operations += 1
            return result
        except Exception:
            self._failed_operations += 1
            raise

    async def update_pull_request(
        self,
        owner: str,
        repository: str,
        pr_number: int,
        *,
        title: str | None = None,
        body: str | None = None,
        base: str | None = None,
        commits: "list[CommitEntry] | None" = None,
        diff: "DiffResult | None" = None,
        preamble: str = "",
        regenerate_body: bool = False,
    ) -> PullRequestResult:
        """Update an existing pull request.

        Args:
            owner:           Repository owner.
            repository:      Repository name.
            pr_number:       PR number to update.
            title:           New title (optional).
            body:            New description (optional).
            base:            New base branch (optional).
            commits:         Updated commit history.
            diff:            Updated diff.
            preamble:        Custom preamble for regenerated body.
            regenerate_body: Force body regeneration from commits/diff.

        Returns:
            :class:`PullRequestResult`.
        """
        self._record_call()
        logger.info(
            "github_manager.update_pull_request",
            owner=owner,
            repository=repository,
            pr_number=pr_number,
        )
        try:
            result = await asyncio.to_thread(
                self._builder.update,
                owner,
                repository,
                pr_number,
                title=title,
                body=body,
                base=base,
                commits=commits,
                diff=diff,
                preamble=preamble,
                regenerate_body=regenerate_body,
            )
            if not result.success:
                self._failed_operations += 1
            return result
        except Exception:
            self._failed_operations += 1
            raise

    async def get_pull_request(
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
        """
        self._record_call()
        try:
            return await asyncio.to_thread(
                self._builder.get_status, owner, repository, pr_number
            )
        except Exception:
            self._failed_operations += 1
            raise

    # ── Reviewers ───────────────────────────────────────────────────────────

    async def request_reviewers(
        self,
        owner: str,
        repository: str,
        pr_number: int,
        reviewers: list[str],
    ) -> ReviewerResult:
        """Request individual reviewers on a pull request.

        Args:
            owner:      Repository owner.
            repository: Repository name.
            pr_number:  PR number.
            reviewers:  GitHub login names.

        Returns:
            :class:`ReviewerResult`.
        """
        self._record_call()
        logger.info(
            "github_manager.request_reviewers",
            owner=owner,
            repository=repository,
            pr_number=pr_number,
            count=len(reviewers),
        )
        try:
            result = await asyncio.to_thread(
                self._review_manager.request_reviewers,
                owner,
                repository,
                pr_number,
                reviewers,
            )
            if not result.success:
                self._failed_operations += 1
            return result
        except Exception:
            self._failed_operations += 1
            raise

    # ── Labels ──────────────────────────────────────────────────────────────

    async def apply_labels(
        self,
        owner: str,
        repository: str,
        pr_number: int,
        labels: list[str],
    ) -> LabelResult:
        """Apply labels to a pull request.

        Args:
            owner:      Repository owner.
            repository: Repository name.
            pr_number:  PR number.
            labels:     Label names to apply.

        Returns:
            :class:`LabelResult`.
        """
        self._record_call()
        logger.info(
            "github_manager.apply_labels",
            owner=owner,
            repository=repository,
            pr_number=pr_number,
            labels=labels,
        )
        try:
            result = await asyncio.to_thread(
                self._client.apply_labels,
                owner,
                repository,
                pr_number,
                labels,
            )
            if not result.success:
                self._failed_operations += 1
            return result
        except Exception:
            self._failed_operations += 1
            raise

    # ── Health ───────────────────────────────────────────────────────────────

    async def health(self) -> dict[str, Any]:
        """Return a structured health report."""
        client_health = self._client.health()
        return {
            "status": "healthy",
            "total_operations": self._total_operations,
            "failed_operations": self._failed_operations,
            "last_operation": self._last_operation.isoformat()
            if self._last_operation
            else None,
            "client": client_health,
            "review_manager": self._review_manager.health(),
        }

    # ── Internal ──────────────────────────────────────────────────────────────

    def _record_call(self) -> None:
        self._total_operations += 1
        self._last_operation = datetime.now(UTC)
