"""RepositoryState — validate and query the state of a Git repository.

Responsibilities
----------------
- Validate that a path is an accessible Git repository.
- Return a fully-populated :class:`~app.git_engine.models.RepositoryStatus`.
- Determine the working-tree cleanliness classification.
- Expose the current branch and ahead/behind counts relative to upstream.
- Provide the repository root path (walks up until ``.git`` is found).

Safety guarantees
-----------------
- Only read-only Git commands are executed (``git status``, ``git rev-parse``,
  ``git log``, ``git stash list``).
- No write operations are performed in this module.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from app.core.logging import get_logger
from app.git_engine.models import (
    GitError,
    RepositoryStatus,
    WorkingTreeState,
)

logger = get_logger(__name__)

# Characters used by ``git status --porcelain`` to identify file states
_STAGED_CHARS = frozenset("MADRC")  # modified index
_UNSTAGED_CHARS = frozenset("MD")    # modified working tree


def _run(args: list[str], cwd: str, *, timeout: int = 15) -> tuple[int, str, str]:
    """Run a git sub-command and return (returncode, stdout, stderr).

    Args:
        args:    Full argument list including ``"git"`` as the first element.
        cwd:     Working directory for the subprocess.
        timeout: Maximum seconds to wait before raising TimeoutExpired.

    Returns:
        ``(returncode, stdout, stderr)`` — all strings are stripped.
    """
    try:
        result = subprocess.run(
            args,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return result.returncode, result.stdout.strip(), result.stderr.strip()
    except FileNotFoundError:
        return 1, "", "git executable not found"
    except subprocess.TimeoutExpired:
        return 1, "", f"git command timed out after {timeout}s"


class RepositoryState:
    """Read the current state of a Git repository.

    Stateless — every public method accepts a ``repository`` path and
    returns fresh data by running Git sub-commands.
    """

    # ── Validation ─────────────────────────────────────────────────────────

    def validate(self, repository: str) -> GitError | None:
        """Check that ``repository`` is a valid, accessible Git repository.

        Args:
            repository: Absolute or relative path to the repository root.

        Returns:
            ``None`` if the repository is valid, or a :class:`GitError`
            describing the problem.
        """
        path = Path(repository)

        if not path.exists():
            return GitError(
                operation="validate",
                message=f"Repository path does not exist: {repository}",
                code="REPO_NOT_FOUND",
            )

        if not path.is_dir():
            return GitError(
                operation="validate",
                message=f"Repository path is not a directory: {repository}",
                code="REPO_NOT_DIR",
            )

        rc, _out, err = _run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=repository,
        )
        if rc != 0:
            return GitError(
                operation="validate",
                message=f"Not inside a Git repository: {repository}",
                detail=err,
                code="NOT_GIT_REPO",
            )

        return None

    def repository_root(self, repository: str) -> str | None:
        """Return the absolute path of the repository root.

        Walks up from ``repository`` until it finds ``.git``.

        Args:
            repository: Any path inside (or at the root of) a Git repo.

        Returns:
            Absolute root path, or ``None`` if not inside a Git repo.
        """
        rc, out, _err = _run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=repository,
        )
        return out if rc == 0 else None

    # ── Status ──────────────────────────────────────────────────────────────

    def get_status(self, repository: str) -> RepositoryStatus:
        """Return a full :class:`RepositoryStatus` for ``repository``.

        Args:
            repository: Absolute path to the repository root.

        Returns:
            A populated :class:`RepositoryStatus`.  On error, the
            ``error`` field is set and all counts default to zero.
        """
        err = self.validate(repository)
        if err is not None:
            return RepositoryStatus(repository=repository, error=err.message)

        branch = self._current_branch(repository)
        staged, modified, untracked = self._classify_files(repository)
        ahead, behind = self._ahead_behind(repository)
        upstream = self._upstream(repository)
        stash_count = self._stash_count(repository)
        last_commit = self._last_commit_hash(repository)

        clean = not staged and not modified and not untracked
        working_tree = self._working_tree_state(staged, modified, untracked)

        status = RepositoryStatus(
            repository=repository,
            branch=branch,
            clean=clean,
            staged_files=staged,
            modified_files=modified,
            untracked_files=untracked,
            ahead=ahead,
            behind=behind,
            working_tree=working_tree,
            upstream=upstream,
            stash_count=stash_count,
            last_commit=last_commit,
        )

        logger.debug(
            "repository status retrieved",
            repository=repository,
            branch=branch,
            clean=clean,
            staged=len(staged),
            modified=len(modified),
            untracked=len(untracked),
        )
        return status

    def current_branch(self, repository: str) -> str:
        """Return the name of the currently checked-out branch.

        Returns ``"HEAD"`` when the repository is in a detached HEAD state.
        """
        return self._current_branch(repository)

    def list_branches(self, repository: str) -> list[str]:
        """Return names of all local branches in ``repository``.

        Args:
            repository: Path to the repository root.

        Returns:
            Sorted list of local branch names.
        """
        rc, out, _err = _run(
            ["git", "branch", "--format=%(refname:short)"],
            cwd=repository,
        )
        if rc != 0 or not out:
            return []
        return sorted(line.strip() for line in out.splitlines() if line.strip())

    # ── Private helpers ──────────────────────────────────────────────────────

    def _current_branch(self, repository: str) -> str:
        rc, out, _err = _run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=repository,
        )
        return out if rc == 0 and out else "HEAD"

    def _classify_files(
        self, repository: str
    ) -> tuple[list[str], list[str], list[str]]:
        """Parse ``git status --porcelain`` into three file lists.

        Returns:
            ``(staged, modified, untracked)``
        """
        rc, out, _err = _run(
            ["git", "status", "--porcelain", "-u"],
            cwd=repository,
        )
        staged: list[str] = []
        modified: list[str] = []
        untracked: list[str] = []

        if rc != 0 or not out:
            return staged, modified, untracked

        for line in out.splitlines():
            if len(line) < 4:
                continue
            index_char = line[0]
            worktree_char = line[1]
            filepath = line[3:].strip()

            if index_char == "?" and worktree_char == "?":
                untracked.append(filepath)
                continue

            if index_char in _STAGED_CHARS:
                staged.append(filepath)

            if worktree_char in _UNSTAGED_CHARS:
                modified.append(filepath)

        return staged, modified, untracked

    def _ahead_behind(self, repository: str) -> tuple[int, int]:
        """Return ``(ahead, behind)`` counts relative to the upstream."""
        rc, out, _err = _run(
            ["git", "rev-list", "--left-right", "--count", "@{u}...HEAD"],
            cwd=repository,
        )
        if rc != 0 or not out:
            return 0, 0
        parts = out.split()
        if len(parts) != 2:
            return 0, 0
        try:
            behind = int(parts[0])
            ahead = int(parts[1])
            return ahead, behind
        except ValueError:
            return 0, 0

    def _upstream(self, repository: str) -> str:
        rc, out, _err = _run(
            ["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"],
            cwd=repository,
        )
        return out if rc == 0 else ""

    def _stash_count(self, repository: str) -> int:
        rc, out, _err = _run(["git", "stash", "list"], cwd=repository)
        if rc != 0 or not out:
            return 0
        return len([l for l in out.splitlines() if l.strip()])

    def _last_commit_hash(self, repository: str) -> str:
        rc, out, _err = _run(
            ["git", "rev-parse", "--short=8", "HEAD"],
            cwd=repository,
        )
        return out if rc == 0 else ""

    @staticmethod
    def _working_tree_state(
        staged: list[str],
        modified: list[str],
        untracked: list[str],
    ) -> WorkingTreeState:
        has_staged = bool(staged)
        has_modified = bool(modified)
        has_untracked = bool(untracked)

        if not has_staged and not has_modified and not has_untracked:
            return WorkingTreeState.CLEAN
        if has_staged and not has_modified and not has_untracked:
            return WorkingTreeState.STAGED_ONLY
        if not has_staged and not has_modified and has_untracked:
            return WorkingTreeState.UNTRACKED_ONLY
        return WorkingTreeState.DIRTY
