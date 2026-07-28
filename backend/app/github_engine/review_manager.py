"""GitHub Engine review manager — Sprint 19.

:class:`ReviewManager` handles everything related to pull request reviews
**except** automatic approval and merging, which are explicitly out of
scope.

Supported operations
--------------------
- :meth:`request_reviewers`  — add individual reviewer logins to a PR.
- :meth:`request_team_reviewers` — add GitHub team slugs as reviewers.
- :meth:`list_requested_reviewers` — fetch the current reviewer list.
- :meth:`remove_reviewer`    — remove a single reviewer from a PR.

Safety contract
---------------
The review manager will **never**:
- Submit an approval review (``APPROVE`` event) — must be done by a human.
- Submit a ``REQUEST_CHANGES`` review automatically.
- Dismiss existing reviews.
- Bypass required-review branch-protection rules.

All methods delegate the actual HTTP call to :class:`GitHubClient` and
return structured result objects.  Partial failures (e.g. one reviewer
not found) are collected in :attr:`ReviewerResult.failed` instead of
raising an exception.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.core.logging import get_logger
from app.github_engine.exceptions import GitHubEngineError, GitHubReviewerError
from app.github_engine.models import ReviewerResult

if TYPE_CHECKING:
    from app.github_engine.github_client import GitHubClient

logger = get_logger(__name__)


class ReviewManager:
    """Manages reviewer assignment for GitHub pull requests.

    Args:
        client: Authenticated :class:`GitHubClient` instance.
    """

    def __init__(self, client: "GitHubClient") -> None:
        self._client = client

    # ── Reviewer assignment ────────────────────────────────────────────────

    def request_reviewers(
        self,
        owner: str,
        repository: str,
        pr_number: int,
        reviewers: list[str],
    ) -> ReviewerResult:
        """Request individual GitHub users as reviewers on a PR.

        Duplicate entries in *reviewers* are silently de-duplicated.
        If *reviewers* is empty an immediate success result is returned.

        Args:
            owner:      Repository owner.
            repository: Repository name.
            pr_number:  PR number.
            reviewers:  List of GitHub login names.

        Returns:
            :class:`ReviewerResult`.

        Raises:
            :class:`GitHubReviewerError`: When the entire request fails.
        """
        unique = list(dict.fromkeys(reviewers))  # deduplicate, preserve order

        if not unique:
            logger.debug(
                "review_manager.request_reviewers no-op",
                pr_number=pr_number,
            )
            return ReviewerResult(
                reviewers=[],
                requested=[],
                failed=[],
                pr_number=pr_number,
                success=True,
            )

        logger.info(
            "review_manager.request_reviewers",
            owner=owner,
            repository=repository,
            pr_number=pr_number,
            count=len(unique),
        )

        return self._client.request_reviewers(
            owner, repository, pr_number, unique
        )

    def request_team_reviewers(
        self,
        owner: str,
        repository: str,
        pr_number: int,
        teams: list[str],
    ) -> ReviewerResult:
        """Request GitHub teams as reviewers on a PR.

        Team slugs must belong to *owner*'s organisation.  This method
        uses the same ``/requested_reviewers`` endpoint but passes team
        slugs in ``team_reviewers`` instead of individual logins.

        Args:
            owner:      Repository owner (must be an organisation).
            repository: Repository name.
            pr_number:  PR number.
            teams:      List of team slugs (e.g. ``["backend", "qa"]``).

        Returns:
            :class:`ReviewerResult` — ``reviewers`` contains team slugs.

        Raises:
            :class:`GitHubReviewerError`: When the entire request fails.
        """
        unique_teams = list(dict.fromkeys(teams))

        if not unique_teams:
            return ReviewerResult(
                reviewers=[],
                requested=[],
                failed=[],
                pr_number=pr_number,
                success=True,
            )

        logger.info(
            "review_manager.request_team_reviewers",
            owner=owner,
            repository=repository,
            pr_number=pr_number,
            teams=unique_teams,
        )

        try:
            data = self._client._request(
                "POST",
                f"/repos/{owner}/{repository}/pulls/{pr_number}"
                "/requested_reviewers",
                json={"team_reviewers": unique_teams},
            )
        except GitHubEngineError as exc:
            raise GitHubReviewerError(
                f"Failed to request team reviewers on PR #{pr_number}.",
                detail=str(exc),
            ) from exc

        requested_teams: list[str] = [
            t.get("slug", "")
            for t in data.get("requested_teams", [])
            if t.get("slug")
        ]
        failed = [t for t in unique_teams if t not in requested_teams]

        return ReviewerResult(
            reviewers=unique_teams,
            requested=requested_teams,
            failed=failed,
            pr_number=pr_number,
            success=len(requested_teams) > 0 or len(unique_teams) == 0,
        )

    def list_requested_reviewers(
        self,
        owner: str,
        repository: str,
        pr_number: int,
    ) -> dict[str, Any]:
        """Fetch the current list of requested reviewers for a PR.

        Returns both individual users and team reviewers.

        Args:
            owner:      Repository owner.
            repository: Repository name.
            pr_number:  PR number.

        Returns:
            Dict with keys ``"users"`` (list of logins) and
            ``"teams"`` (list of team slugs).

        Raises:
            :class:`GitHubReviewerError`: When the request fails.
        """
        logger.info(
            "review_manager.list_requested_reviewers",
            owner=owner,
            repository=repository,
            pr_number=pr_number,
        )

        try:
            data = self._client._request(
                "GET",
                f"/repos/{owner}/{repository}/pulls/{pr_number}"
                "/requested_reviewers",
            )
        except GitHubEngineError as exc:
            raise GitHubReviewerError(
                f"Failed to list reviewers for PR #{pr_number}.",
                detail=str(exc),
            ) from exc

        users: list[str] = [
            u.get("login", "")
            for u in data.get("users", [])
            if u.get("login")
        ]
        teams: list[str] = [
            t.get("slug", "")
            for t in data.get("teams", [])
            if t.get("slug")
        ]
        return {"users": users, "teams": teams}

    def remove_reviewer(
        self,
        owner: str,
        repository: str,
        pr_number: int,
        reviewer: str,
    ) -> ReviewerResult:
        """Remove a single reviewer from a PR's review request list.

        Args:
            owner:      Repository owner.
            repository: Repository name.
            pr_number:  PR number.
            reviewer:   GitHub login to remove.

        Returns:
            :class:`ReviewerResult` with ``success=True`` when the
            reviewer was removed.

        Raises:
            :class:`GitHubReviewerError`: When removal fails.
        """
        logger.info(
            "review_manager.remove_reviewer",
            owner=owner,
            repository=repository,
            pr_number=pr_number,
            reviewer=reviewer,
        )

        try:
            self._client._request(
                "DELETE",
                f"/repos/{owner}/{repository}/pulls/{pr_number}"
                "/requested_reviewers",
                json={"reviewers": [reviewer]},
            )
        except GitHubEngineError as exc:
            raise GitHubReviewerError(
                f"Failed to remove reviewer '{reviewer}' from PR #{pr_number}.",
                detail=str(exc),
            ) from exc

        return ReviewerResult(
            reviewers=[reviewer],
            requested=[],
            failed=[],
            pr_number=pr_number,
            success=True,
        )

    # ── Health ────────────────────────────────────────────────────────────

    def health(self) -> dict[str, Any]:
        """Return a lightweight health snapshot (no network call)."""
        return {"status": "healthy", "component": "review_manager"}
