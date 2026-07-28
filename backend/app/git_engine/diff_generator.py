"""DiffGenerator — produce unified diffs from a Git repository.

Safety guarantees
-----------------
- Only read-only Git commands are executed (``git diff``, ``git show``).
- No write operations are performed in this module.

Supported diff types
--------------------
- **staged**   — changes in the index ready for the next commit
                 (``git diff --cached``).
- **unstaged** — changes in the working tree not yet staged
                 (``git diff``).
- **commit**   — diff introduced by a specific commit
                 (``git show <ref>``).
"""

from __future__ import annotations

import re

from app.core.logging import get_logger
from app.git_engine.models import DiffResult, GitError
from app.git_engine.repository_state import RepositoryState, _run

logger = get_logger(__name__)

# Regex to extract ``+N`` / ``-N`` counts from ``git diff --stat`` output
_STAT_RE = re.compile(r"(\d+) insertion" r"|(\d+) deletion")


class DiffGenerator:
    """Generates unified diffs for staged, unstaged, and historical changes.

    Args:
        repository_state: Shared :class:`RepositoryState` for validation.
    """

    def __init__(self, repository_state: RepositoryState) -> None:
        self._state = repository_state

    # ── Public API ────────────────────────────────────────────────────────────

    def staged_diff(self, repository: str) -> DiffResult:
        """Return the diff for all staged (indexed) changes.

        Equivalent to ``git diff --cached``.

        Args:
            repository: Absolute path to the repository root.

        Returns:
            :class:`DiffResult` with ``diff_type="staged"``.
        """
        err = self._state.validate(repository)
        if err:
            return self._error_result(repository, "staged", err)

        rc, content, stderr = _run(
            ["git", "diff", "--cached", "--unified=3"],
            cwd=repository,
        )
        if rc != 0:
            return self._error_result(
                repository,
                "staged",
                GitError(
                    operation="diff",
                    message="Failed to generate staged diff.",
                    detail=stderr,
                ),
            )

        return self._build_result(repository, "staged", content)

    def unstaged_diff(self, repository: str) -> DiffResult:
        """Return the diff for all unstaged working-tree changes.

        Equivalent to ``git diff``.

        Args:
            repository: Absolute path to the repository root.

        Returns:
            :class:`DiffResult` with ``diff_type="unstaged"``.
        """
        err = self._state.validate(repository)
        if err:
            return self._error_result(repository, "unstaged", err)

        rc, content, stderr = _run(
            ["git", "diff", "--unified=3"],
            cwd=repository,
        )
        if rc != 0:
            return self._error_result(
                repository,
                "unstaged",
                GitError(
                    operation="diff",
                    message="Failed to generate unstaged diff.",
                    detail=stderr,
                ),
            )

        return self._build_result(repository, "unstaged", content)

    def commit_diff(self, repository: str, ref: str) -> DiffResult:
        """Return the diff introduced by a specific commit.

        Equivalent to ``git show <ref>``.

        Args:
            repository: Absolute path to the repository root.
            ref:        Commit hash, tag, or branch name.

        Returns:
            :class:`DiffResult` with ``diff_type="commit"``.
        """
        err = self._state.validate(repository)
        if err:
            return self._error_result(repository, "commit", err)

        if not ref or not ref.strip():
            return self._error_result(
                repository,
                "commit",
                GitError(
                    operation="diff",
                    message="Commit ref cannot be empty.",
                    code="INVALID_REF",
                ),
            )

        rc, content, stderr = _run(
            ["git", "show", "--unified=3", ref.strip()],
            cwd=repository,
        )
        if rc != 0:
            return self._error_result(
                repository,
                "commit",
                GitError(
                    operation="diff",
                    message=f"Failed to show diff for ref '{ref}'.",
                    detail=stderr,
                ),
            )

        return self._build_result(repository, "commit", content)

    def full_diff(self, repository: str) -> DiffResult:
        """Return a combined diff of all staged and unstaged changes.

        Useful as a pre-commit overview.

        Args:
            repository: Absolute path to the repository root.

        Returns:
            :class:`DiffResult` with ``diff_type="full"``.
        """
        err = self._state.validate(repository)
        if err:
            return self._error_result(repository, "full", err)

        staged = self.staged_diff(repository)
        unstaged = self.unstaged_diff(repository)

        parts: list[str] = []
        if staged.content:
            parts.append("# --- STAGED CHANGES ---")
            parts.append(staged.content)
        if unstaged.content:
            parts.append("# --- UNSTAGED CHANGES ---")
            parts.append(unstaged.content)

        combined = "\n".join(parts)
        all_files = list(dict.fromkeys(staged.files_changed + unstaged.files_changed))

        return DiffResult(
            repository=repository,
            diff_type="full",
            content=combined,
            files_changed=all_files,
            insertions=staged.insertions + unstaged.insertions,
            deletions=staged.deletions + unstaged.deletions,
            is_empty=not combined,
        )

    # ── Private helpers ───────────────────────────────────────────────────────

    def _build_result(
        self, repository: str, diff_type: str, content: str
    ) -> DiffResult:
        """Parse a raw diff string into a :class:`DiffResult`."""
        files_changed = self._extract_files(content)
        insertions, deletions = self._count_changes(content)

        result = DiffResult(
            repository=repository,
            diff_type=diff_type,
            content=content,
            files_changed=files_changed,
            insertions=insertions,
            deletions=deletions,
            is_empty=not content,
        )

        logger.debug(
            "diff generated",
            repository=repository,
            diff_type=diff_type,
            files=len(files_changed),
            insertions=insertions,
            deletions=deletions,
        )
        return result

    @staticmethod
    def _extract_files(diff_content: str) -> list[str]:
        """Extract unique file paths from a unified diff."""
        files: list[str] = []
        for line in diff_content.splitlines():
            # ``diff --git a/path b/path``
            if line.startswith("diff --git "):
                parts = line.split(" b/", 1)
                if len(parts) == 2:
                    filepath = parts[1].strip()
                    if filepath and filepath not in files:
                        files.append(filepath)
        return files

    @staticmethod
    def _count_changes(diff_content: str) -> tuple[int, int]:
        """Count inserted and deleted lines from a unified diff."""
        insertions = 0
        deletions = 0
        for line in diff_content.splitlines():
            if line.startswith("+") and not line.startswith("+++"):
                insertions += 1
            elif line.startswith("-") and not line.startswith("---"):
                deletions += 1
        return insertions, deletions

    @staticmethod
    def _error_result(
        repository: str, diff_type: str, err: GitError
    ) -> DiffResult:
        return DiffResult(
            repository=repository,
            diff_type=diff_type,
            content="",
            is_empty=True,
            error=err.message,
        )
