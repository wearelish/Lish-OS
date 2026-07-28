"""GitHub Engine pull request builder — Sprint 19.

:class:`PullRequestBuilder` assembles everything needed to open or update
a pull request:

1. Derives the PR **title** from the most recent commit subject or a
   provided override.
2. Builds the PR **description** from:
   - A summary of recent commits (Conventional Commits format).
   - A condensed diff stat (files changed, insertions, deletions).
   - An optional custom preamble supplied by the caller.
3. Suggests **labels** via :class:`~app.github_engine.labels.LabelCatalogue`.
4. Delegates the actual GitHub API call to :class:`GitHubClient`.

The builder is **stateless** — every method accepts all required context
as arguments and returns a new result object.  It does not cache state
between calls.

Usage::

    from app.github_engine.pull_request_builder import PullRequestBuilder
    from app.github_engine.github_client import GitHubClient

    client = GitHubClient(token_provider=lambda: os.environ["GITHUB_TOKEN"])
    builder = PullRequestBuilder(client)

    result = builder.create(
        owner="acme",
        repository="platform",
        head="feature/auth-improvements",
        base="main",
        commits=[...],        # list of CommitEntry
        diff=diff_result,     # DiffResult
    )
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from app.core.logging import get_logger
from app.github_engine.exceptions import GitHubPullRequestError
from app.github_engine.labels import LabelCatalogue
from app.github_engine.models import (
    LabelResult,
    PullRequestResult,
    PullRequestState,
    PullRequestStatus,
)

if TYPE_CHECKING:
    from app.git_engine.models import CommitEntry, DiffResult
    from app.github_engine.github_client import GitHubClient

logger = get_logger(__name__)

# Maximum characters included from the diff in the PR description.
_MAX_DIFF_PREVIEW = 3_000


class PullRequestBuilder:
    """Constructs and submits pull requests via :class:`GitHubClient`.

    Args:
        client:   Authenticated :class:`GitHubClient` instance.
        catalogue: Optional :class:`LabelCatalogue`; a default one is
                   created when omitted.
    """

    def __init__(
        self,
        client: "GitHubClient",
        catalogue: LabelCatalogue | None = None,
    ) -> None:
        self._client = client
        self._catalogue = catalogue or LabelCatalogue()

    # ── Title generation ───────────────────────────────────────────────────

    def build_title(
        self,
        *,
        commits: "list[CommitEntry] | None" = None,
        branch: str = "",
        override: str = "",
    ) -> str:
        """Derive a PR title.

        Priority:
        1. *override* — used verbatim when non-empty.
        2. Subject of the most recent commit in *commits*.
        3. A sanitised version of the *branch* name.
        4. ``"chore: update branch"`` fallback.

        Args:
            commits:  Commit history list (newest first).
            branch:   Head branch name.
            override: Explicit title; takes precedence over everything.

        Returns:
            Non-empty PR title string (≤ 256 chars).
        """
        if override:
            return override[:256]

        if commits:
            latest = commits[0]
            subject = (latest.subject or latest.message or "").strip()
            if subject:
                return subject[:256]

        if branch:
            # Turn "feature/auth-improvements" → "feat: auth improvements"
            title = self._branch_to_title(branch)
            if title:
                return title[:256]

        return "chore: update branch"

    # ── Body generation ────────────────────────────────────────────────────

    def build_body(
        self,
        *,
        commits: "list[CommitEntry] | None" = None,
        diff: "DiffResult | None" = None,
        preamble: str = "",
        branch: str = "",
    ) -> str:
        """Build a structured PR description in Markdown.

        Sections (each omitted when empty):
        - Custom preamble.
        - Commit summary table.
        - Diff statistics.
        - Truncated diff preview (first ``_MAX_DIFF_PREVIEW`` chars).

        Args:
            commits:  Commit history (newest first).
            diff:     Diff result for the head branch.
            preamble: Custom text to prepend.
            branch:   Head branch name (used in the header).

        Returns:
            Markdown-formatted PR description.
        """
        sections: list[str] = []

        if preamble:
            sections.append(preamble.strip())

        if branch:
            sections.append(f"## Branch: `{branch}`\n")

        if commits:
            sections.append(self._format_commit_section(commits))

        if diff:
            sections.append(self._format_diff_section(diff))

        body = "\n\n".join(s for s in sections if s.strip())
        if not body:
            body = "_No description provided._"
        return body

    # ── Label suggestion ───────────────────────────────────────────────────

    def suggest_labels(
        self,
        *,
        branch: str = "",
        commits: "list[CommitEntry] | None" = None,
        diff: "DiffResult | None" = None,
    ) -> list[str]:
        """Suggest label names based on branch, commits, and diff.

        Args:
            branch:  Head branch name.
            commits: Commit history.
            diff:    Diff result.

        Returns:
            Sorted, de-duplicated list of suggested label names.
        """
        subjects = [c.subject or c.message for c in commits] if commits else []
        diff_content = diff.content if diff else ""
        return self._catalogue.suggest(
            branch=branch,
            subjects=subjects,
            diff_content=diff_content,
        )

    # ── High-level create / update ─────────────────────────────────────────

    def create(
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
            draft:          Create as a draft.
            apply_labels:   Auto-apply suggested labels after creating.

        Returns:
            :class:`PullRequestResult`.

        Raises:
            :class:`GitHubPullRequestError`: Creation failed.
        """
        title = self.build_title(
            commits=commits, branch=head, override=title_override
        )
        body = self.build_body(
            commits=commits, diff=diff, preamble=preamble, branch=head
        )

        logger.info(
            "pr_builder.create",
            owner=owner,
            repository=repository,
            head=head,
            base=base,
            title=title[:60],
            draft=draft,
        )

        result = self._client.create_pull_request(
            owner,
            repository,
            title=title,
            body=body,
            head=head,
            base=base,
            draft=draft,
        )

        if apply_labels and result.success and result.number:
            labels = self.suggest_labels(commits=commits, branch=head, diff=diff)
            if labels:
                try:
                    self._client.apply_labels(
                        owner, repository, result.number, labels
                    )
                except Exception as exc:
                    # Label failure is non-fatal
                    logger.warning(
                        "pr_builder.create label application failed",
                        pr_number=result.number,
                        error=str(exc),
                    )

        return result

    def update(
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

        When *regenerate_body* is ``True``, the description is rebuilt from
        *commits* / *diff* even if *body* is provided.

        Args:
            owner:           Repository owner.
            repository:      Repository name.
            pr_number:       PR number to update.
            title:           New title (optional).
            body:            New description (optional).
            base:            New base branch (optional).
            commits:         Updated commit history for body regeneration.
            diff:            Updated diff for body regeneration.
            preamble:        Custom preamble for regenerated body.
            regenerate_body: Force body regeneration from commits/diff.

        Returns:
            :class:`PullRequestResult`.
        """
        if regenerate_body or (body is None and (commits or diff)):
            body = self.build_body(
                commits=commits, diff=diff, preamble=preamble
            )

        logger.info(
            "pr_builder.update",
            owner=owner,
            repository=repository,
            pr_number=pr_number,
        )

        return self._client.update_pull_request(
            owner,
            repository,
            pr_number,
            title=title,
            body=body,
            base=base,
        )

    def get_status(
        self,
        owner: str,
        repository: str,
        pr_number: int,
    ) -> PullRequestStatus:
        """Fetch the live status of a pull request.

        Args:
            owner:      Repository owner.
            repository: Repository name.
            pr_number:  PR number.

        Returns:
            :class:`PullRequestStatus`.
        """
        return self._client.get_pull_request(owner, repository, pr_number)

    # ── Internal formatting helpers ────────────────────────────────────────

    def _format_commit_section(
        self, commits: "list[CommitEntry]"
    ) -> str:
        """Format a commit list as a Markdown section."""
        if not commits:
            return ""

        lines = ["## Commits\n"]
        for commit in commits[:20]:  # cap at 20 for readability
            subject = (commit.subject or commit.message or "").strip()
            short = commit.short_hash or commit.hash[:8]
            author = commit.author or ""
            line = f"- `{short}` {subject}"
            if author:
                line += f" _(_{author}_)_"
            lines.append(line)

        if len(commits) > 20:
            lines.append(f"\n_… and {len(commits) - 20} more commit(s)._")

        return "\n".join(lines)

    @staticmethod
    def _format_diff_section(diff: "DiffResult") -> str:
        """Format diff statistics and a truncated preview."""
        if diff.is_empty:
            return "## Changes\n\n_No changes detected._"

        stats_parts: list[str] = []
        if diff.files_changed:
            stats_parts.append(
                f"**{len(diff.files_changed)} file(s)** changed"
            )
        if diff.insertions:
            stats_parts.append(f"**+{diff.insertions}** insertions")
        if diff.deletions:
            stats_parts.append(f"**-{diff.deletions}** deletions")

        stats_line = ", ".join(stats_parts) if stats_parts else "see diff"

        file_list = ""
        if diff.files_changed:
            file_lines = [f"- `{f}`" for f in diff.files_changed[:30]]
            if len(diff.files_changed) > 30:
                file_lines.append(
                    f"_… and {len(diff.files_changed) - 30} more._"
                )
            file_list = "\n".join(file_lines)

        preview = ""
        if diff.content:
            truncated = diff.content[:_MAX_DIFF_PREVIEW]
            if len(diff.content) > _MAX_DIFF_PREVIEW:
                truncated += f"\n… (diff truncated at {_MAX_DIFF_PREVIEW} chars)"
            preview = f"\n<details>\n<summary>Diff preview</summary>\n\n```diff\n{truncated}\n```\n</details>"

        parts = [f"## Changes\n\n{stats_line}"]
        if file_list:
            parts.append(f"\n### Files changed\n\n{file_list}")
        if preview:
            parts.append(preview)

        return "\n".join(parts)

    @staticmethod
    def _branch_to_title(branch: str) -> str:
        """Convert a branch name to a human-readable PR title.

        Examples::

            "feature/auth-improvements" → "feat: auth improvements"
            "fix/crash-on-login"        → "fix: crash on login"
            "hotfix/prod-502"           → "hotfix: prod 502"
        """
        # Strip common prefixes and normalise separators
        prefixes = {
            "feature": "feat",
            "feat": "feat",
            "fix": "fix",
            "bugfix": "fix",
            "hotfix": "hotfix",
            "docs": "docs",
            "doc": "docs",
            "chore": "chore",
            "test": "test",
            "tests": "test",
            "refactor": "refactor",
            "perf": "perf",
            "security": "security",
            "sprint": "chore(sprint)",
        }

        branch = branch.strip()
        # Remove "refs/heads/" prefix if present
        branch = re.sub(r"^refs/heads/", "", branch)

        for prefix, conventional in prefixes.items():
            pattern = rf"^{re.escape(prefix)}[/\-_](.+)$"
            m = re.match(pattern, branch, re.IGNORECASE)
            if m:
                rest = m.group(1)
                # Normalise separators to spaces
                rest = re.sub(r"[-_/]", " ", rest).strip()
                return f"{conventional}: {rest}"

        # No known prefix — just normalise the whole branch name
        normalised = re.sub(r"[-_/]", " ", branch).strip()
        return f"chore: {normalised}" if normalised else ""
