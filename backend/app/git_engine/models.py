"""Git Engine models — typed data structures for Sprint 18.

All models are plain dataclasses (not Pydantic) so they can be used
freely inside the engine without import-time Pydantic overhead.
The API layer has its own Pydantic response schemas in
``app/api/v1/git.py``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum, auto
from typing import Any


# ── Enums ─────────────────────────────────────────────────────────────────────


class GitOperationStatus(StrEnum):
    """Outcome of a Git operation."""

    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class BranchState(StrEnum):
    """Describes what happened to a branch during an operation."""

    CREATED = "CREATED"
    CHECKED_OUT = "CHECKED_OUT"
    DELETED = "DELETED"
    ALREADY_EXISTS = "ALREADY_EXISTS"
    NOT_FOUND = "NOT_FOUND"
    UNCHANGED = "UNCHANGED"


class WorkingTreeState(StrEnum):
    """High-level cleanliness of a working tree."""

    CLEAN = "CLEAN"
    DIRTY = "DIRTY"
    UNTRACKED_ONLY = "UNTRACKED_ONLY"
    STAGED_ONLY = "STAGED_ONLY"
    UNKNOWN = "UNKNOWN"


# ── Core models ───────────────────────────────────────────────────────────────


@dataclass
class RepositoryStatus:
    """Complete status snapshot of a Git repository.

    Attributes:
        repository:      Absolute path to the repository root.
        branch:          Current branch name (``"HEAD"`` if detached).
        clean:           ``True`` if working tree is fully clean.
        staged_files:    Files staged for the next commit.
        modified_files:  Files modified but not staged.
        untracked_files: Files not tracked by Git.
        ahead:           Commits ahead of the upstream branch.
        behind:          Commits behind the upstream branch.
        working_tree:    High-level cleanliness classification.
        remote:          Configured remote name (usually ``"origin"``).
        upstream:        Full upstream reference (e.g. ``"origin/main"``).
        stash_count:     Number of stash entries.
        last_commit:     Short hash of the most recent commit, if any.
        error:           Error message when status could not be retrieved.
    """

    repository: str
    branch: str = "HEAD"
    clean: bool = True
    staged_files: list[str] = field(default_factory=list)
    modified_files: list[str] = field(default_factory=list)
    untracked_files: list[str] = field(default_factory=list)
    ahead: int = 0
    behind: int = 0
    working_tree: WorkingTreeState = WorkingTreeState.CLEAN
    remote: str = "origin"
    upstream: str = ""
    stash_count: int = 0
    last_commit: str = ""
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "repository": self.repository,
            "branch": self.branch,
            "clean": self.clean,
            "staged_files": self.staged_files,
            "modified_files": self.modified_files,
            "untracked_files": self.untracked_files,
            "ahead": self.ahead,
            "behind": self.behind,
            "working_tree": self.working_tree.value,
            "remote": self.remote,
            "upstream": self.upstream,
            "stash_count": self.stash_count,
            "last_commit": self.last_commit,
            "error": self.error,
        }


@dataclass
class CommitResult:
    """Result of a Git commit operation.

    Attributes:
        hash:      Full 40-character commit hash (empty on failure).
        short_hash: First 8 characters of the hash.
        message:   Commit message used.
        author:    Author string in ``"Name <email>"`` format.
        timestamp: When the commit was created (UTC).
        success:   Whether the commit completed without error.
        files_committed: List of file paths included in the commit.
        error:     Error message if ``success`` is ``False``.
    """

    hash: str
    message: str
    author: str
    timestamp: datetime
    success: bool
    short_hash: str = ""
    files_committed: list[str] = field(default_factory=list)
    error: str | None = None

    def __post_init__(self) -> None:
        if self.hash and not self.short_hash:
            self.short_hash = self.hash[:8]

    def to_dict(self) -> dict[str, Any]:
        return {
            "hash": self.hash,
            "short_hash": self.short_hash,
            "message": self.message,
            "author": self.author,
            "timestamp": self.timestamp.isoformat(),
            "success": self.success,
            "files_committed": self.files_committed,
            "error": self.error,
        }


@dataclass
class BranchResult:
    """Result of a branch create / checkout / delete operation.

    Attributes:
        branch:      Name of the branch acted upon.
        created:     ``True`` if the branch was newly created.
        checked_out: ``True`` if the branch is now the active branch.
        deleted:     ``True`` if the branch was deleted.
        state:       Detailed :class:`BranchState` outcome.
        success:     Whether the operation completed without error.
        error:       Error message if ``success`` is ``False``.
    """

    branch: str
    created: bool
    checked_out: bool
    success: bool
    deleted: bool = False
    state: BranchState = BranchState.UNCHANGED
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "branch": self.branch,
            "created": self.created,
            "checked_out": self.checked_out,
            "deleted": self.deleted,
            "state": self.state.value,
            "success": self.success,
            "error": self.error,
        }


@dataclass
class DiffResult:
    """Output of a Git diff operation.

    Attributes:
        repository:    Absolute path to the repository root.
        diff_type:     ``"staged"``, ``"unstaged"``, or ``"commit"``.
        content:       Raw unified diff output.
        files_changed: List of file paths that appear in the diff.
        insertions:    Total lines added.
        deletions:     Total lines removed.
        is_empty:      ``True`` when there is nothing to diff.
        error:         Error message on failure.
    """

    repository: str
    diff_type: str
    content: str
    files_changed: list[str] = field(default_factory=list)
    insertions: int = 0
    deletions: int = 0
    is_empty: bool = False
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "repository": self.repository,
            "diff_type": self.diff_type,
            "content": self.content,
            "files_changed": self.files_changed,
            "insertions": self.insertions,
            "deletions": self.deletions,
            "is_empty": self.is_empty,
            "error": self.error,
        }


@dataclass
class CommitEntry:
    """A single entry from ``git log``.

    Attributes:
        hash:       Full 40-character commit hash.
        short_hash: First 8 characters.
        author:     Author name.
        email:      Author email.
        message:    Full commit message (first line is subject).
        subject:    First line of the commit message.
        timestamp:  Commit timestamp (UTC).
    """

    hash: str
    short_hash: str
    author: str
    email: str
    message: str
    subject: str
    timestamp: datetime

    def to_dict(self) -> dict[str, Any]:
        return {
            "hash": self.hash,
            "short_hash": self.short_hash,
            "author": self.author,
            "email": self.email,
            "message": self.message,
            "subject": self.subject,
            "timestamp": self.timestamp.isoformat(),
        }


@dataclass
class GitError:
    """Structured error returned by any Git Engine operation.

    Attributes:
        operation: The operation that failed (e.g. ``"commit"``).
        message:   Human-readable error description.
        detail:    Optional low-level detail (e.g. stderr from git).
        code:      Application-level error code string.
    """

    operation: str
    message: str
    detail: str = ""
    code: str = "GIT_ERROR"

    def to_dict(self) -> dict[str, Any]:
        return {
            "operation": self.operation,
            "message": self.message,
            "detail": self.detail,
            "code": self.code,
        }


# ── Branch list entry ─────────────────────────────────────────────────────────


@dataclass
class BranchInfo:
    """Metadata for a single branch.

    Attributes:
        name:     Branch name.
        current:  Whether this is the currently checked-out branch.
        remote:   Whether this is a remote-tracking branch.
        upstream: Configured upstream tracking ref, if any.
        ahead:    Commits ahead of upstream.
        behind:   Commits behind upstream.
    """

    name: str
    current: bool = False
    remote: bool = False
    upstream: str = ""
    ahead: int = 0
    behind: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "current": self.current,
            "remote": self.remote,
            "upstream": self.upstream,
            "ahead": self.ahead,
            "behind": self.behind,
        }
