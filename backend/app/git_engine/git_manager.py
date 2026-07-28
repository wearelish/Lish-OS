"""GitManager — public facade for the Git Engine.

The GitManager is the single entry point for all Git operations.
It composes the four sub-components and presents a clean async-compatible
API to the rest of Lish OS.

Architecture
------------
::

    GitManager
    ├── RepositoryState  — read-only repo queries and validation
    ├── BranchManager    — branch create / checkout / delete
    ├── DiffGenerator    — staged, unstaged, commit diffs
    └── CommitBuilder    — message generation and commit execution

All heavy lifting is synchronous subprocess I/O inside the sub-components.
The manager wraps every operation in ``asyncio.to_thread`` so callers can
``await`` it without blocking the event loop.

Safety guarantees
-----------------
The GitManager inherits all safety restrictions of its sub-components:

- No force-push, no ``--force`` flags.
- No ``reset --hard`` or history rewriting.
- No deletion of the currently checked-out branch.
- Commit requires a non-empty message and at least one staged file.
- All destructive-looking operations return structured errors rather than
  raising exceptions.

Engineering integration
------------------------
:class:`EngineeringManager` can call the following async methods directly::

    git = git_manager
    await git.create_branch(repo, "feature/sprint-18")
    diff = await git.generate_diff(repo)
    msg  = await git.prepare_commit_message(repo)
    result = await git.commit_changes(repo, msg)
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from app.core.logging import get_logger
from app.git_engine.branch_manager import BranchManager
from app.git_engine.commit_builder import CommitBuilder
from app.git_engine.diff_generator import DiffGenerator
from app.git_engine.models import (
    BranchInfo,
    BranchResult,
    CommitEntry,
    CommitResult,
    DiffResult,
    RepositoryStatus,
)
from app.git_engine.repository_state import RepositoryState

logger = get_logger(__name__)


class GitManager:
    """Coordinates all Git Engine operations for Lish OS.

    This class is the recommended integration point for other Lish OS
    subsystems.  Each method is async and safe to ``await`` from FastAPI
    route handlers or the EngineeringManager.

    Args:
        project_root: Optional default repository path.  When provided,
                      callers may omit the ``repository`` argument.
    """

    def __init__(self, project_root: str | None = None) -> None:
        self._project_root = project_root
        self._repo_state = RepositoryState()
        self._branch_manager = BranchManager(self._repo_state)
        self._diff_generator = DiffGenerator(self._repo_state)
        self._commit_builder = CommitBuilder(self._repo_state, self._diff_generator)

        # Lightweight stats for health reporting
        self._total_operations: int = 0
        self._failed_operations: int = 0
        self._last_operation: datetime | None = None

        logger.info(
            "git_manager initialised",
            project_root=project_root or "(not set)",
        )

    # ── Repository status ──────────────────────────────────────────────────

    async def status(self, repository: str | None = None) -> RepositoryStatus:
        """Return a full :class:`RepositoryStatus` for ``repository``.

        Args:
            repository: Path to the repo root.  Falls back to
                        ``project_root`` if omitted.

        Returns:
            A populated :class:`RepositoryStatus`.
        """
        repo = self._resolve_repo(repository)
        self._record_call()
        result = await asyncio.to_thread(self._repo_state.get_status, repo)
        if result.error:
            self._failed_operations += 1
        return result

    async def current_branch(self, repository: str | None = None) -> str:
        """Return the name of the currently checked-out branch."""
        repo = self._resolve_repo(repository)
        self._record_call()
        return await asyncio.to_thread(self._repo_state.current_branch, repo)

    # ── Branch operations ──────────────────────────────────────────────────

    async def create_branch(
        self,
        repository: str | None = None,
        branch: str = "",
        *,
        from_branch: str | None = None,
        checkout: bool = False,
    ) -> BranchResult:
        """Create a new local branch.

        Args:
            repository:  Path to the repository root.
            branch:      New branch name.
            from_branch: Base ref to branch from (default: HEAD).
            checkout:    If ``True``, check out the branch after creating.

        Returns:
            :class:`BranchResult`.
        """
        repo = self._resolve_repo(repository)
        self._record_call()
        result = await asyncio.to_thread(
            self._branch_manager.create_branch,
            repo,
            branch,
            from_branch=from_branch,
            checkout=checkout,
        )
        if not result.success:
            self._failed_operations += 1
        return result

    async def checkout_branch(
        self, repository: str | None = None, branch: str = ""
    ) -> BranchResult:
        """Switch to an existing local branch.

        Args:
            repository: Path to the repository root.
            branch:     Name of the branch to check out.

        Returns:
            :class:`BranchResult`.
        """
        repo = self._resolve_repo(repository)
        self._record_call()
        result = await asyncio.to_thread(
            self._branch_manager.checkout_branch, repo, branch
        )
        if not result.success:
            self._failed_operations += 1
        return result

    async def create_and_checkout(
        self,
        repository: str | None = None,
        branch: str = "",
        *,
        from_branch: str | None = None,
    ) -> BranchResult:
        """Create a branch and immediately check it out.

        Args:
            repository:  Path to the repository root.
            branch:      Name of the new branch.
            from_branch: Base ref.  Defaults to HEAD.

        Returns:
            :class:`BranchResult`.
        """
        repo = self._resolve_repo(repository)
        self._record_call()
        result = await asyncio.to_thread(
            self._branch_manager.create_and_checkout,
            repo,
            branch,
            from_branch=from_branch,
        )
        if not result.success:
            self._failed_operations += 1
        return result

    async def delete_branch(
        self, repository: str | None = None, branch: str = ""
    ) -> BranchResult:
        """Safely delete a merged local branch.

        Never deletes the currently checked-out branch or uses force-delete.

        Args:
            repository: Path to the repository root.
            branch:     Name of the branch to delete.

        Returns:
            :class:`BranchResult`.
        """
        repo = self._resolve_repo(repository)
        self._record_call()
        result = await asyncio.to_thread(
            self._branch_manager.delete_branch, repo, branch
        )
        if not result.success:
            self._failed_operations += 1
        return result

    async def list_branches(
        self, repository: str | None = None
    ) -> list[BranchInfo]:
        """Return metadata for all local branches.

        Args:
            repository: Path to the repository root.

        Returns:
            List of :class:`BranchInfo`.
        """
        repo = self._resolve_repo(repository)
        self._record_call()
        return await asyncio.to_thread(
            self._branch_manager.list_branches, repo
        )

    # ── Diff operations ────────────────────────────────────────────────────

    async def generate_diff(
        self,
        repository: str | None = None,
        *,
        diff_type: str = "staged",
        ref: str = "",
    ) -> DiffResult:
        """Generate a unified diff.

        Args:
            repository: Path to the repository root.
            diff_type:  ``"staged"`` (default), ``"unstaged"``, ``"commit"``,
                        or ``"full"``.
            ref:        Required when ``diff_type="commit"``; the commit ref.

        Returns:
            :class:`DiffResult`.
        """
        repo = self._resolve_repo(repository)
        self._record_call()

        if diff_type == "staged":
            result = await asyncio.to_thread(
                self._diff_generator.staged_diff, repo
            )
        elif diff_type == "unstaged":
            result = await asyncio.to_thread(
                self._diff_generator.unstaged_diff, repo
            )
        elif diff_type == "commit":
            result = await asyncio.to_thread(
                self._diff_generator.commit_diff, repo, ref
            )
        else:  # "full"
            result = await asyncio.to_thread(
                self._diff_generator.full_diff, repo
            )

        if result.error:
            self._failed_operations += 1
        return result

    # ── Commit operations ──────────────────────────────────────────────────

    async def prepare_commit_message(
        self, repository: str | None = None
    ) -> str:
        """Generate a suggested commit message from staged changes.

        Intended for use by the EngineeringManager before calling
        :meth:`commit_changes`.

        Args:
            repository: Path to the repository root.

        Returns:
            A suggested commit message string.
        """
        repo = self._resolve_repo(repository)
        self._record_call()
        return await asyncio.to_thread(
            self._commit_builder.generate_message, repo
        )

    async def commit_changes(
        self,
        repository: str | None = None,
        message: str = "",
        *,
        author_name: str = "",
        author_email: str = "",
    ) -> CommitResult:
        """Execute a Git commit.

        Args:
            repository:   Path to the repository root.
            message:      Non-empty commit message.
            author_name:  Override author name.
            author_email: Override author email.

        Returns:
            :class:`CommitResult`.
        """
        repo = self._resolve_repo(repository)
        self._record_call()
        result = await asyncio.to_thread(
            self._commit_builder.commit,
            repo,
            message,
            author_name=author_name,
            author_email=author_email,
        )
        if not result.success:
            self._failed_operations += 1
        return result

    async def history(
        self,
        repository: str | None = None,
        *,
        limit: int = 20,
        branch: str = "",
    ) -> list[CommitEntry]:
        """Return recent commit history.

        Args:
            repository: Path to the repository root.
            limit:      Maximum commits to return.
            branch:     Branch to read history from.  Defaults to HEAD.

        Returns:
            Ordered list of :class:`CommitEntry`, newest first.
        """
        repo = self._resolve_repo(repository)
        self._record_call()
        return await asyncio.to_thread(
            self._commit_builder.history, repo, limit=limit, branch=branch
        )

    # ── Engineering integration helpers ───────────────────────────────────

    async def prepare_commit(
        self,
        repository: str | None = None,
        message: str | None = None,
    ) -> CommitResult:
        """Convenience wrapper: generate message if none provided, then commit.

        Used by :class:`~app.engineering.engineering_manager.EngineeringManager`
        to commit changes produced by the engineering pipeline.

        Args:
            repository: Path to the repository root.
            message:    Explicit message; auto-generated when ``None``.

        Returns:
            :class:`CommitResult`.
        """
        repo = self._resolve_repo(repository)
        if not message:
            message = await self.prepare_commit_message(repo)
        return await self.commit_changes(repo, message)

    # ── Health & diagnostics ───────────────────────────────────────────────

    async def health(self) -> dict[str, Any]:
        """Return a health summary for the Git Engine."""
        return {
            "status": "healthy",
            "project_root": self._project_root,
            "total_operations": self._total_operations,
            "failed_operations": self._failed_operations,
            "last_operation": self._last_operation.isoformat()
            if self._last_operation
            else None,
        }

    # ── Internals ──────────────────────────────────────────────────────────

    def _resolve_repo(self, repository: str | None) -> str:
        """Return the effective repository path.

        Args:
            repository: Caller-supplied path, or ``None``.

        Returns:
            The resolved path string.

        Raises:
            ValueError: When neither ``repository`` nor ``project_root``
                        is available.
        """
        path = repository or self._project_root
        if not path:
            raise ValueError(
                "No repository path provided and no project_root configured."
            )
        return path

    def _record_call(self) -> None:
        self._total_operations += 1
        self._last_operation = datetime.now(UTC)
