"""Review Engine review parser — Sprint 20.

:class:`ReviewParser` fetches and parses pull request review data from
GitHub, including:

- Review **decisions** (approved, changes requested, commented).
- Inline and PR-level review **comments**.
- **Duplicate comment detection** — groups semantically similar comments
  so the report can surface recurring themes without noise.

Safety contract
---------------
The review parser is **read-only**.  It will never:
- Submit reviews or comments.
- Dismiss existing reviews.
- Approve or request changes on a PR.
- Modify any GitHub state.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from app.core.logging import get_logger
from app.review_engine.exceptions import ReviewDataError
from app.review_engine.models import (
    ReviewComment,
    ReviewDecision,
    ReviewDecisionState,
    ReviewSummary,
)

if TYPE_CHECKING:
    pass

logger = get_logger(__name__)

# Minimum Jaccard similarity score (0–1) to consider two comments duplicates.
_DUPLICATE_THRESHOLD = 0.5

# Maximum number of duplicate groups to return in one report.
_MAX_DUPLICATE_GROUPS = 20

# Noise words stripped before similarity comparison.
_STOP_WORDS = frozenset(
    {
        "the", "a", "an", "is", "it", "this", "that", "and", "or", "but",
        "in", "on", "at", "to", "for", "of", "with", "as", "by", "are",
        "was", "were", "be", "been", "being", "have", "has", "had", "do",
        "does", "did", "will", "would", "could", "should", "may", "might",
        "can", "not", "no", "yes", "i", "we", "you", "he", "she", "they",
        "please", "also", "its", "their", "there", "here", "if", "else",
    }
)

# Map GitHub review state strings to our ReviewDecisionState enum.
_STATE_MAP: dict[str, ReviewDecisionState] = {
    "APPROVED": ReviewDecisionState.APPROVED,
    "CHANGES_REQUESTED": ReviewDecisionState.CHANGES_REQUESTED,
    "COMMENTED": ReviewDecisionState.COMMENTED,
    "DISMISSED": ReviewDecisionState.DISMISSED,
    "PENDING": ReviewDecisionState.PENDING,
}


class ReviewParser:
    """Fetches and parses pull request review data from GitHub.

    This component is **stateless** — every method accepts all required
    context as arguments and returns new result objects.  It does not
    cache state between calls.

    Args:
        github_client: Authenticated :class:`~app.github_engine.github_client.GitHubClient`
                       instance used for read-only GitHub API calls.
    """

    def __init__(self, github_client: Any) -> None:
        self._client = github_client

    # ── Public API ─────────────────────────────────────────────────────────

    def fetch_review_summary(
        self,
        owner: str,
        repository: str,
        pr_number: int,
    ) -> ReviewSummary:
        """Fetch a complete :class:`ReviewSummary` for a pull request.

        Combines PR metadata, reviewer decisions, and all review comments
        into a single structured object.

        Args:
            owner:      Repository owner.
            repository: Repository name.
            pr_number:  Pull request number.

        Returns:
            :class:`ReviewSummary`.

        Raises:
            :class:`~app.review_engine.exceptions.ReviewNotFoundError`:
                PR not found or inaccessible.
            :class:`~app.review_engine.exceptions.ReviewDataError`:
                Response from GitHub is malformed.
        """
        logger.info(
            "review_parser.fetch_review_summary",
            owner=owner,
            repository=repository,
            pr_number=pr_number,
        )

        # Step 1: PR metadata
        pr_data = self._fetch_pr_metadata(owner, repository, pr_number)

        # Step 2: Reviews (decisions)
        decisions = self.fetch_review_decisions(owner, repository, pr_number)

        # Step 3: Review comments (inline)
        comments = self.fetch_review_comments(owner, repository, pr_number)

        # Step 4: Issue-level comments (PR description replies)
        issue_comments = self.fetch_issue_comments(owner, repository, pr_number)
        all_comments = comments + issue_comments

        # Derive counts
        approvals = sum(
            1 for d in decisions if d.state == ReviewDecisionState.APPROVED
        )
        changes_requested = sum(
            1 for d in decisions
            if d.state == ReviewDecisionState.CHANGES_REQUESTED
        )

        # Requested reviewers
        reviewers: list[str] = [
            r.get("login", "")
            for r in pr_data.get("requested_reviewers", [])
            if r.get("login")
        ]

        return ReviewSummary(
            pull_request=pr_number,
            title=pr_data.get("title", ""),
            author=pr_data.get("user", {}).get("login", ""),
            head=pr_data.get("head", {}).get("ref", ""),
            base=pr_data.get("base", {}).get("ref", ""),
            url=pr_data.get("html_url", ""),
            reviewers=reviewers,
            decisions=decisions,
            approvals=approvals,
            changes_requested=changes_requested,
            comments=all_comments,
            total_comments=len(all_comments),
            files_changed=pr_data.get("changed_files", 0),
            additions=pr_data.get("additions", 0),
            deletions=pr_data.get("deletions", 0),
            commits=pr_data.get("commits", 0),
            labels=[lbl.get("name", "") for lbl in pr_data.get("labels", [])],
            is_draft=pr_data.get("draft", False),
        )

    def fetch_review_decisions(
        self,
        owner: str,
        repository: str,
        pr_number: int,
    ) -> list[ReviewDecision]:
        """Fetch all reviewer decisions for a pull request.

        Returns the **latest** decision per reviewer (GitHub may return
        multiple reviews from the same person).

        Args:
            owner:      Repository owner.
            repository: Repository name.
            pr_number:  PR number.

        Returns:
            De-duplicated list of :class:`ReviewDecision` (one per reviewer).

        Raises:
            :class:`~app.review_engine.exceptions.ReviewDataError`:
                Reviews endpoint returned unexpected data.
        """
        logger.info(
            "review_parser.fetch_review_decisions",
            owner=owner,
            repository=repository,
            pr_number=pr_number,
        )

        try:
            data = self._client._request(
                "GET",
                f"/repos/{owner}/{repository}/pulls/{pr_number}/reviews",
            )
        except Exception as exc:
            raise ReviewDataError(
                f"Failed to fetch reviews for PR #{pr_number}.",
                detail=str(exc),
            ) from exc

        if not isinstance(data, list):
            raise ReviewDataError(
                f"Unexpected response format for PR #{pr_number} reviews.",
                detail=repr(data)[:200],
            )

        return self._parse_decisions(data)

    def fetch_review_comments(
        self,
        owner: str,
        repository: str,
        pr_number: int,
    ) -> list[ReviewComment]:
        """Fetch all inline (diff) review comments for a pull request.

        Args:
            owner:      Repository owner.
            repository: Repository name.
            pr_number:  PR number.

        Returns:
            List of :class:`ReviewComment` objects.

        Raises:
            :class:`~app.review_engine.exceptions.ReviewDataError`:
                Comments endpoint returned unexpected data.
        """
        logger.info(
            "review_parser.fetch_review_comments",
            owner=owner,
            repository=repository,
            pr_number=pr_number,
        )

        try:
            data = self._client._request(
                "GET",
                f"/repos/{owner}/{repository}/pulls/{pr_number}/comments",
            )
        except Exception as exc:
            raise ReviewDataError(
                f"Failed to fetch review comments for PR #{pr_number}.",
                detail=str(exc),
            ) from exc

        if not isinstance(data, list):
            return []

        return [self._parse_review_comment(item) for item in data]

    def fetch_issue_comments(
        self,
        owner: str,
        repository: str,
        pr_number: int,
    ) -> list[ReviewComment]:
        """Fetch PR-level (issue) comments (not inline diff comments).

        Args:
            owner:      Repository owner.
            repository: Repository name.
            pr_number:  PR number.

        Returns:
            List of :class:`ReviewComment` objects with empty ``path``.
        """
        logger.info(
            "review_parser.fetch_issue_comments",
            owner=owner,
            repository=repository,
            pr_number=pr_number,
        )

        try:
            data = self._client._request(
                "GET",
                f"/repos/{owner}/{repository}/issues/{pr_number}/comments",
            )
        except Exception as exc:
            logger.warning(
                "review_parser.fetch_issue_comments failed",
                pr_number=pr_number,
                error=str(exc),
            )
            return []

        if not isinstance(data, list):
            return []

        return [self._parse_issue_comment(item) for item in data]

    def detect_duplicate_comments(
        self,
        comments: list[ReviewComment],
    ) -> list[list[ReviewComment]]:
        """Group semantically duplicate review comments.

        Uses a token-set Jaccard similarity score.  Two comments are
        considered duplicates when their normalised token-set overlap
        exceeds ``_DUPLICATE_THRESHOLD``.

        Args:
            comments: List of :class:`ReviewComment` objects to analyse.

        Returns:
            List of groups; each group is a list of
            :class:`ReviewComment` objects with similar content.  Groups
            with only one member are excluded.
        """
        if len(comments) < 2:
            return []

        # Build token sets
        token_sets = [_tokenise(c.body) for c in comments]

        # Union-Find grouping
        parent = list(range(len(comments)))

        def find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(x: int, y: int) -> None:
            parent[find(x)] = find(y)

        for i in range(len(comments)):
            for j in range(i + 1, len(comments)):
                if _jaccard(token_sets[i], token_sets[j]) >= _DUPLICATE_THRESHOLD:
                    union(i, j)

        # Collect groups
        groups: dict[int, list[ReviewComment]] = {}
        for i, comment in enumerate(comments):
            root = find(i)
            groups.setdefault(root, []).append(comment)

        result = [g for g in groups.values() if len(g) > 1]
        # Sort each group by created_at and cap total groups
        for group in result:
            group.sort(key=lambda c: c.created_at)

        return result[:_MAX_DUPLICATE_GROUPS]

    def summarise_review_thread(
        self, comments: list[ReviewComment]
    ) -> str:
        """Produce a brief text summary of a review thread.

        Args:
            comments: Comments from a single review thread / file.

        Returns:
            One-paragraph plain-text summary.
        """
        if not comments:
            return ""

        authors = sorted({c.author for c in comments if c.author})
        files = sorted({c.path for c in comments if c.path})
        author_str = ", ".join(authors) if authors else "unknown reviewer(s)"
        file_str = ", ".join(f"`{f}`" for f in files[:5])
        if len(files) > 5:
            file_str += f" and {len(files) - 5} more"

        return (
            f"{len(comments)} comment(s) from {author_str}"
            + (f" on {file_str}" if file_str else "")
            + "."
        )

    # ── Internal helpers ───────────────────────────────────────────────────

    def _fetch_pr_metadata(
        self,
        owner: str,
        repository: str,
        pr_number: int,
    ) -> dict[str, Any]:
        """Fetch raw PR metadata from GitHub."""
        from app.review_engine.exceptions import ReviewNotFoundError

        try:
            data = self._client._request(
                "GET",
                f"/repos/{owner}/{repository}/pulls/{pr_number}",
            )
        except Exception as exc:
            # Attempt to distinguish 404 from other errors
            err_str = str(exc).lower()
            if "404" in err_str or "not found" in err_str:
                raise ReviewNotFoundError(
                    f"Pull request #{pr_number} not found in "
                    f"{owner}/{repository}.",
                    pr_number=pr_number,
                    owner=owner,
                    repository=repository,
                    detail=str(exc),
                ) from exc
            raise ReviewDataError(
                f"Failed to fetch PR #{pr_number} metadata.",
                detail=str(exc),
            ) from exc

        if not isinstance(data, dict):
            raise ReviewDataError(
                f"Unexpected response for PR #{pr_number}.",
                detail=repr(data)[:200],
            )
        return data

    @staticmethod
    def _parse_decisions(raw: list[dict[str, Any]]) -> list[ReviewDecision]:
        """Parse raw review objects and return one decision per reviewer."""
        from datetime import datetime

        # Keep only the most recent review per reviewer
        latest: dict[str, dict[str, Any]] = {}
        for review in raw:
            login = (review.get("user") or {}).get("login", "")
            if not login:
                continue
            existing = latest.get(login)
            if existing is None:
                latest[login] = review
            else:
                # Compare submitted_at timestamps
                raw_new = review.get("submitted_at") or ""
                raw_old = existing.get("submitted_at") or ""
                try:
                    dt_new = datetime.fromisoformat(raw_new.replace("Z", "+00:00"))
                    dt_old = datetime.fromisoformat(raw_old.replace("Z", "+00:00"))
                    if dt_new > dt_old:
                        latest[login] = review
                except (ValueError, AttributeError):
                    latest[login] = review

        decisions: list[ReviewDecision] = []
        for login, review in latest.items():
            raw_state = review.get("state", "PENDING").upper()
            state = _STATE_MAP.get(raw_state, ReviewDecisionState.PENDING)
            raw_submitted = review.get("submitted_at") or ""
            try:
                submitted_at = datetime.fromisoformat(
                    raw_submitted.replace("Z", "+00:00")
                )
            except (ValueError, AttributeError):
                from datetime import UTC
                submitted_at = datetime.now(UTC)

            decisions.append(
                ReviewDecision(
                    reviewer=login,
                    state=state,
                    submitted_at=submitted_at,
                    body=review.get("body") or "",
                    review_id=review.get("id", 0),
                )
            )

        return decisions

    @staticmethod
    def _parse_review_comment(item: dict[str, Any]) -> ReviewComment:
        """Parse a single inline review comment dict."""
        from datetime import UTC, datetime

        author = (item.get("user") or {}).get("login", "")
        body = item.get("body") or ""
        path = item.get("path") or ""
        line = item.get("line") or item.get("original_line") or 0
        comment_id = item.get("id", 0)
        raw_created = item.get("created_at") or ""
        outdated = item.get("position") is None and bool(path)

        try:
            created_at = datetime.fromisoformat(
                raw_created.replace("Z", "+00:00")
            )
        except (ValueError, AttributeError):
            created_at = datetime.now(UTC)

        return ReviewComment(
            author=author,
            body=body,
            path=path,
            line=int(line) if line else 0,
            created_at=created_at,
            is_outdated=outdated,
            comment_id=comment_id,
        )

    @staticmethod
    def _parse_issue_comment(item: dict[str, Any]) -> ReviewComment:
        """Parse a PR-level (issue) comment dict."""
        from datetime import UTC, datetime

        author = (item.get("user") or {}).get("login", "")
        body = item.get("body") or ""
        comment_id = item.get("id", 0)
        raw_created = item.get("created_at") or ""

        try:
            created_at = datetime.fromisoformat(
                raw_created.replace("Z", "+00:00")
            )
        except (ValueError, AttributeError):
            created_at = datetime.now(UTC)

        return ReviewComment(
            author=author,
            body=body,
            path="",
            line=0,
            created_at=created_at,
            is_outdated=False,
            comment_id=comment_id,
        )


# ── Text similarity helpers ────────────────────────────────────────────────────


def _tokenise(text: str) -> frozenset[str]:
    """Lower-case, strip punctuation, remove stop words."""
    tokens = re.findall(r"[a-zA-Z0-9]+", text.lower())
    return frozenset(t for t in tokens if t not in _STOP_WORDS and len(t) > 2)


def _jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    """Jaccard similarity between two token sets."""
    if not a or not b:
        return 0.0
    intersection = len(a & b)
    union = len(a | b)
    return intersection / union if union else 0.0
