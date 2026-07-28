"""BranchManager — safe branch creation, checkout, and deletion.

Safety guarantees
-----------------
- Never deletes the currently checked-out branch.
- Never force-deletes branches (uses ``-d``, not ``-D``).
- Validates branch names before any Git command is issued.
- Validates that the repository is inside a Git working tree before acting.

Supported operations
--------------------
- :meth:`create_branch` — create a new local branch (optionally check it out).
- :meth:`checkout_branch` — switch to an existing local branch.
- :meth:`create_and_checkout` — create and immediately check out a branch.
- :meth:`delete_branch` — safe-delete a merged branch.
- :meth:`list_branches` — return all local branches with metadata.
"""

from __future__ import annotations

import re

from app.core.logging import get_logger
from app.git_engine.models import (
    BranchInfo,
    BranchResult,
    BranchState,
    GitError,
)
from app.git_engine.repository_state import RepositoryState, _run

logger = get_logger(__name__)

# Git branch name rules (simplified):
# - No consecutive dots, no leading/trailing dots or slashes
# - No control chars, spaces, ~, ^, :, ?, *, [, \
# - Cannot be "@", cannot contain ".."
_INVALID_BRANCH_RE = re.compile(
    r"(?:"
    r"\.\.+"        # consecutive dots
    r"|[\x00-\x1f\x7f]"  # control characters
    r"|[ ~^:?*\[\\]"      # forbidden characters
    r"|^[./]"       # leading dot or slash
    r"|[./]$"       # trailing dot or slash
    r"|\.lock$"     # reserved suffix
    r")"
)


def _is_valid_branch_name(name: str) -> bool:
    """Return ``True`` if ``name`` is a legal Git branch name."""
    if not name or name == "@":
        return False
    return not bool(_INVALID_BRANCH_RE.search(name))


class BranchManager:
    """Manages local Git branches safely.

    Args:
        repository_state: Shared :class:`RepositoryState` for validation.
    """

    def __init__(self, repository_state: RepositoryState) -> None:
        self._state = repository_state

    # ── Public API ────────────────────────────────────────────────────────────

    def create_branch(
        self,
        repository: str,
        branch: str,
        *,
        from_branch: str | None = None,
        checkout: bool = False,
    ) -> BranchResult:
        """Create a new local branch.

        Args:
            repository:  Path to the repository root.
            branch:      Name for the new branch.
            from_branch: Base branch/commit to branch from.  Defaults to HEAD.
            checkout:    If ``True``, also check out the branch after creating.

        Returns:
            :class:`BranchResult` describing the outcome.
        """
        err = self._pre_check(repository, branch)
        if err:
            return BranchResult(
                branch=branch,
                created=False,
                checked_out=False,
                success=False,
                error=err.message,
                state=BranchState.NOT_FOUND
                if err.code == "BRANCH_NOT_FOUND"
                else BranchState.UNCHANGED,
            )

        existing = self._state.list_branches(repository)
        if branch in existing:
            return BranchResult(
                branch=branch,
                created=False,
                checked_out=False,
                success=False,
                state=BranchState.ALREADY_EXISTS,
                error=f"Branch '{branch}' already exists.",
            )

        args = ["git", "branch", branch]
        if from_branch:
            args.append(from_branch)

        rc, _out, stderr = _run(args, cwd=repository)
        if rc != 0:
            return BranchResult(
                branch=branch,
                created=False,
                checked_out=False,
                success=False,
                error=stderr or "Branch creation failed.",
            )

        logger.info("branch created", repository=repository, branch=branch)

        if checkout:
            return self.checkout_branch(repository, branch, _already_created=True)

        return BranchResult(
            branch=branch,
            created=True,
            checked_out=False,
            success=True,
            state=BranchState.CREATED,
        )

    def checkout_branch(
        self,
        repository: str,
        branch: str,
        *,
        _already_created: bool = False,
    ) -> BranchResult:
        """Switch to an existing local branch.

        Args:
            repository: Path to the repository root.
            branch:     Name of the branch to check out.

        Returns:
            :class:`BranchResult` describing the outcome.
        """
        err = self._pre_check(repository, branch)
        if err:
            return BranchResult(
                branch=branch,
                created=False,
                checked_out=False,
                success=False,
                error=err.message,
            )

        rc, _out, stderr = _run(["git", "checkout", branch], cwd=repository)
        if rc != 0:
            return BranchResult(
                branch=branch,
                created=_already_created,
                checked_out=False,
                success=False,
                error=stderr or "Checkout failed.",
            )

        logger.info("branch checked out", repository=repository, branch=branch)
        return BranchResult(
            branch=branch,
            created=_already_created,
            checked_out=True,
            success=True,
            state=BranchState.CHECKED_OUT,
        )

    def create_and_checkout(
        self,
        repository: str,
        branch: str,
        *,
        from_branch: str | None = None,
    ) -> BranchResult:
        """Create a new branch and immediately check it out.

        Equivalent to ``git checkout -b <branch> [<from_branch>]``.

        Args:
            repository:  Path to the repository root.
            branch:      Name of the new branch.
            from_branch: Base branch/commit.  Defaults to HEAD.

        Returns:
            :class:`BranchResult` describing the outcome.
        """
        err = self._pre_check(repository, branch)
        if err:
            return BranchResult(
                branch=branch,
                created=False,
                checked_out=False,
                success=False,
                error=err.message,
            )

        existing = self._state.list_branches(repository)
        if branch in existing:
            return BranchResult(
                branch=branch,
                created=False,
                checked_out=False,
                success=False,
                state=BranchState.ALREADY_EXISTS,
                error=f"Branch '{branch}' already exists.",
            )

        args = ["git", "checkout", "-b", branch]
        if from_branch:
            args.append(from_branch)

        rc, _out, stderr = _run(args, cwd=repository)
        if rc != 0:
            return BranchResult(
                branch=branch,
                created=False,
                checked_out=False,
                success=False,
                error=stderr or "Branch creation and checkout failed.",
            )

        logger.info(
            "branch created and checked out", repository=repository, branch=branch
        )
        return BranchResult(
            branch=branch,
            created=True,
            checked_out=True,
            success=True,
            state=BranchState.CREATED,
        )

    def delete_branch(self, repository: str, branch: str) -> BranchResult:
        """Safely delete a local branch.

        Uses ``git branch -d`` (safe delete) — refuses to delete an
        unmerged branch.  Never deletes the currently checked-out branch.

        Args:
            repository: Path to the repository root.
            branch:     Name of the branch to delete.

        Returns:
            :class:`BranchResult` describing the outcome.
        """
        err = self._pre_check(repository, branch)
        if err:
            return BranchResult(
                branch=branch,
                created=False,
                checked_out=False,
                success=False,
                error=err.message,
            )

        current = self._state.current_branch(repository)
        if branch == current:
            return BranchResult(
                branch=branch,
                created=False,
                checked_out=False,
                success=False,
                error=f"Cannot delete the currently checked-out branch: '{branch}'.",
            )

        existing = self._state.list_branches(repository)
        if branch not in existing:
            return BranchResult(
                branch=branch,
                created=False,
                checked_out=False,
                success=False,
                state=BranchState.NOT_FOUND,
                error=f"Branch '{branch}' does not exist.",
            )

        # Use -d (safe delete) — never -D (force delete)
        rc, _out, stderr = _run(["git", "branch", "-d", branch], cwd=repository)
        if rc != 0:
            return BranchResult(
                branch=branch,
                created=False,
                checked_out=False,
                success=False,
                error=stderr or "Branch deletion failed (branch may be unmerged).",
            )

        logger.info("branch deleted", repository=repository, branch=branch)
        return BranchResult(
            branch=branch,
            created=False,
            checked_out=False,
            deleted=True,
            success=True,
            state=BranchState.DELETED,
        )

    def list_branches(self, repository: str) -> list[BranchInfo]:
        """Return metadata for all local branches.

        Args:
            repository: Path to the repository root.

        Returns:
            List of :class:`BranchInfo` objects sorted by branch name.
        """
        err = self._state.validate(repository)
        if err:
            return []

        current = self._state.current_branch(repository)

        # Use format string to get name + upstream in one call
        rc, out, _err = _run(
            [
                "git",
                "branch",
                "--format=%(refname:short)\t%(upstream:short)\t"
                "%(ahead-behind:upstream)",
            ],
            cwd=repository,
        )
        if rc != 0 or not out:
            # Fall back to simple list
            names = self._state.list_branches(repository)
            return [
                BranchInfo(name=n, current=(n == current)) for n in names
            ]

        branches: list[BranchInfo] = []
        for line in out.splitlines():
            parts = line.strip().split("\t")
            name = parts[0].strip() if parts else ""
            if not name:
                continue
            upstream = parts[1].strip() if len(parts) > 1 else ""
            ahead, behind = 0, 0
            if len(parts) > 2 and parts[2].strip():
                ab = parts[2].strip().split()
                if len(ab) == 2:
                    try:
                        ahead = int(ab[0])
                        behind = int(ab[1])
                    except ValueError:
                        pass
            branches.append(
                BranchInfo(
                    name=name,
                    current=(name == current),
                    upstream=upstream,
                    ahead=ahead,
                    behind=behind,
                )
            )
        return sorted(branches, key=lambda b: b.name)

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _pre_check(self, repository: str, branch: str) -> GitError | None:
        """Validate repository and branch name before any operation."""
        repo_err = self._state.validate(repository)
        if repo_err:
            return repo_err

        if not _is_valid_branch_name(branch):
            return GitError(
                operation="branch",
                message=f"Invalid branch name: '{branch}'.",
                code="INVALID_BRANCH_NAME",
            )
        return None
