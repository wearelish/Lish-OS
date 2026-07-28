"""Git Engine package — Git & Pull Request Engine (Sprint 18).

Public API::

    from app.git_engine import (
        GitManager,
        RepositoryState,
        BranchManager,
        DiffGenerator,
        CommitBuilder,
        RepositoryStatus,
        CommitResult,
        BranchResult,
        DiffResult,
        CommitEntry,
        BranchInfo,
        GitError,
        GitOperationStatus,
        BranchState,
        WorkingTreeState,
    )
"""

from app.git_engine.branch_manager import BranchManager
from app.git_engine.commit_builder import CommitBuilder
from app.git_engine.diff_generator import DiffGenerator
from app.git_engine.git_manager import GitManager
from app.git_engine.models import (
    BranchInfo,
    BranchResult,
    BranchState,
    CommitEntry,
    CommitResult,
    DiffResult,
    GitError,
    GitOperationStatus,
    RepositoryStatus,
    WorkingTreeState,
)
from app.git_engine.repository_state import RepositoryState

__all__ = [
    # Manager
    "GitManager",
    # Sub-components
    "RepositoryState",
    "BranchManager",
    "DiffGenerator",
    "CommitBuilder",
    # Models
    "RepositoryStatus",
    "CommitResult",
    "BranchResult",
    "DiffResult",
    "CommitEntry",
    "BranchInfo",
    "GitError",
    # Enums
    "GitOperationStatus",
    "BranchState",
    "WorkingTreeState",
]
