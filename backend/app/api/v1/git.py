"""Git Engine API — /api/v1/git

Git & Pull Request Engine endpoints (Sprint 18).

Routes
------
POST /api/v1/git/status
    Return the current status of a Git repository.

POST /api/v1/git/branches
    List all local branches, or create / checkout / delete a branch.

POST /api/v1/git/checkout
    Switch to an existing local branch.

POST /api/v1/git/diff
    Generate a unified diff (staged, unstaged, commit, or full).

POST /api/v1/git/commit
    Execute a Git commit.

GET  /api/v1/git/history
    Return recent commit history.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import Field

from app.core.logging import get_logger
from app.schemas.base import BaseSchema

router = APIRouter(prefix="/git", tags=["git"])
logger = get_logger(__name__)


# ── Kernel accessor ───────────────────────────────────────────────────────────


def _get_git_manager() -> Any:
    """Return the GitManager from the kernel singleton."""
    from app.kernel import kernel as _k

    if not _k.is_initialized:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Kernel not yet initialized.",
        )
    mgr = _k.git_manager
    if mgr is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GitManager not yet initialized.",
        )
    return mgr


# ── Request schemas ───────────────────────────────────────────────────────────


class GitRepositoryRequest(BaseSchema):
    """Base request that carries the target repository path."""

    repository: str = Field(
        description="Absolute path to the Git repository root."
    )


class GitBranchRequest(BaseSchema):
    """Request for branch operations."""

    repository: str = Field(
        description="Absolute path to the Git repository root."
    )
    branch: str = Field(
        default="",
        description="Branch name to create, checkout, or delete.",
    )
    action: str = Field(
        default="list",
        description=(
            "Branch action: 'list', 'create', 'checkout', "
            "'create_and_checkout', or 'delete'."
        ),
    )
    from_branch: str | None = Field(
        default=None,
        description="Base branch/ref for 'create' and 'create_and_checkout'.",
    )
    checkout: bool = Field(
        default=False,
        description="When action='create', also check out the new branch.",
    )


class GitCheckoutRequest(BaseSchema):
    repository: str = Field(
        description="Absolute path to the Git repository root."
    )
    branch: str = Field(description="Branch name to switch to.")


class GitDiffRequest(BaseSchema):
    repository: str = Field(
        description="Absolute path to the Git repository root."
    )
    diff_type: str = Field(
        default="staged",
        description="One of: 'staged', 'unstaged', 'commit', 'full'.",
    )
    ref: str = Field(
        default="",
        description="Commit ref (required when diff_type='commit').",
    )


class GitCommitRequest(BaseSchema):
    repository: str = Field(
        description="Absolute path to the Git repository root."
    )
    message: str = Field(
        default="",
        description=(
            "Commit message. When empty, a message is auto-generated "
            "from the staged diff."
        ),
    )
    author_name: str = Field(
        default="",
        description="Override author name (uses git config when empty).",
    )
    author_email: str = Field(
        default="",
        description="Override author email (uses git config when empty).",
    )
    auto_message: bool = Field(
        default=False,
        description=(
            "When True, generate a commit message from the staged diff "
            "even if 'message' is provided."
        ),
    )


class GitHistoryRequest(BaseSchema):
    repository: str = Field(
        description="Absolute path to the Git repository root."
    )
    limit: int = Field(
        default=20,
        ge=1,
        le=200,
        description="Maximum number of commits to return.",
    )
    branch: str = Field(
        default="",
        description="Branch to read history from. Defaults to HEAD.",
    )


# ── Response schemas ──────────────────────────────────────────────────────────


class RepositoryStatusResponse(BaseSchema):
    repository: str
    branch: str
    clean: bool
    staged_files: list[str]
    modified_files: list[str]
    untracked_files: list[str]
    ahead: int
    behind: int
    working_tree: str
    remote: str
    upstream: str
    stash_count: int
    last_commit: str
    error: str | None


class BranchInfoResponse(BaseSchema):
    name: str
    current: bool
    remote: bool
    upstream: str
    ahead: int
    behind: int


class BranchResultResponse(BaseSchema):
    branch: str
    created: bool
    checked_out: bool
    deleted: bool
    state: str
    success: bool
    error: str | None


class BranchListResponse(BaseSchema):
    repository: str
    branches: list[BranchInfoResponse]
    total: int


class DiffResultResponse(BaseSchema):
    repository: str
    diff_type: str
    content: str
    files_changed: list[str]
    insertions: int
    deletions: int
    is_empty: bool
    error: str | None


class CommitResultResponse(BaseSchema):
    hash: str
    short_hash: str
    message: str
    author: str
    timestamp: str
    success: bool
    files_committed: list[str]
    error: str | None


class CommitEntryResponse(BaseSchema):
    hash: str
    short_hash: str
    author: str
    email: str
    message: str
    subject: str
    timestamp: str


class CommitHistoryResponse(BaseSchema):
    repository: str
    branch: str
    total: int
    commits: list[CommitEntryResponse]


# ── Serialisation helpers ─────────────────────────────────────────────────────


def _status_to_response(s: Any) -> RepositoryStatusResponse:
    return RepositoryStatusResponse(
        repository=s.repository,
        branch=s.branch,
        clean=s.clean,
        staged_files=s.staged_files,
        modified_files=s.modified_files,
        untracked_files=s.untracked_files,
        ahead=s.ahead,
        behind=s.behind,
        working_tree=s.working_tree.value
        if hasattr(s.working_tree, "value")
        else str(s.working_tree),
        remote=s.remote,
        upstream=s.upstream,
        stash_count=s.stash_count,
        last_commit=s.last_commit,
        error=s.error,
    )


def _branch_result_to_response(r: Any) -> BranchResultResponse:
    return BranchResultResponse(
        branch=r.branch,
        created=r.created,
        checked_out=r.checked_out,
        deleted=r.deleted,
        state=r.state.value if hasattr(r.state, "value") else str(r.state),
        success=r.success,
        error=r.error,
    )


def _branch_info_to_response(b: Any) -> BranchInfoResponse:
    return BranchInfoResponse(
        name=b.name,
        current=b.current,
        remote=b.remote,
        upstream=b.upstream,
        ahead=b.ahead,
        behind=b.behind,
    )


def _diff_to_response(d: Any) -> DiffResultResponse:
    return DiffResultResponse(
        repository=d.repository,
        diff_type=d.diff_type,
        content=d.content,
        files_changed=d.files_changed,
        insertions=d.insertions,
        deletions=d.deletions,
        is_empty=d.is_empty,
        error=d.error,
    )


def _commit_result_to_response(c: Any) -> CommitResultResponse:
    return CommitResultResponse(
        hash=c.hash,
        short_hash=c.short_hash,
        message=c.message,
        author=c.author,
        timestamp=c.timestamp.isoformat(),
        success=c.success,
        files_committed=c.files_committed,
        error=c.error,
    )


def _commit_entry_to_response(e: Any) -> CommitEntryResponse:
    return CommitEntryResponse(
        hash=e.hash,
        short_hash=e.short_hash,
        author=e.author,
        email=e.email,
        message=e.message,
        subject=e.subject,
        timestamp=e.timestamp.isoformat(),
    )


# ── Endpoints ─────────────────────────────────────────────────────────────────


@router.post(
    "/status",
    response_model=RepositoryStatusResponse,
    summary="Get repository status",
    description=(
        "Return the full status of a Git repository: current branch, "
        "staged / modified / untracked files, ahead/behind counts."
    ),
)
async def git_status(request: GitRepositoryRequest) -> RepositoryStatusResponse:
    git = _get_git_manager()
    logger.info("git_status requested", repository=request.repository)
    result = await git.status(request.repository)
    return _status_to_response(result)


@router.post(
    "/branches",
    summary="List, create, checkout, or delete a branch",
    description=(
        "Multipurpose branch endpoint. Set 'action' to one of: "
        "'list', 'create', 'checkout', 'create_and_checkout', 'delete'."
    ),
)
async def git_branches(
    request: GitBranchRequest,
) -> BranchListResponse | BranchResultResponse:
    git = _get_git_manager()
    action = request.action.strip().lower()

    logger.info(
        "git_branches requested",
        repository=request.repository,
        action=action,
        branch=request.branch,
    )

    if action == "list":
        branches = await git.list_branches(request.repository)
        return BranchListResponse(
            repository=request.repository,
            branches=[_branch_info_to_response(b) for b in branches],
            total=len(branches),
        )

    if not request.branch:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Field 'branch' is required for this action.",
        )

    if action == "create":
        result = await git.create_branch(
            request.repository,
            request.branch,
            from_branch=request.from_branch,
            checkout=request.checkout,
        )
    elif action == "checkout":
        result = await git.checkout_branch(request.repository, request.branch)
    elif action == "create_and_checkout":
        result = await git.create_and_checkout(
            request.repository,
            request.branch,
            from_branch=request.from_branch,
        )
    elif action == "delete":
        result = await git.delete_branch(request.repository, request.branch)
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Unknown action '{action}'. Use: list, create, checkout, "
                "create_and_checkout, delete."
            ),
        )

    if not result.success:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=result.error or "Branch operation failed.",
        )
    return _branch_result_to_response(result)


@router.post(
    "/checkout",
    response_model=BranchResultResponse,
    summary="Checkout a branch",
    description="Switch to an existing local branch.",
)
async def git_checkout(request: GitCheckoutRequest) -> BranchResultResponse:
    git = _get_git_manager()
    logger.info(
        "git_checkout requested",
        repository=request.repository,
        branch=request.branch,
    )
    result = await git.checkout_branch(request.repository, request.branch)
    if not result.success:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=result.error or "Checkout failed.",
        )
    return _branch_result_to_response(result)


@router.post(
    "/diff",
    response_model=DiffResultResponse,
    summary="Generate a diff",
    description=(
        "Generate a unified diff. Use diff_type='staged' for index changes, "
        "'unstaged' for working-tree changes, 'commit' for a specific ref, "
        "or 'full' for everything."
    ),
)
async def git_diff(request: GitDiffRequest) -> DiffResultResponse:
    git = _get_git_manager()
    logger.info(
        "git_diff requested",
        repository=request.repository,
        diff_type=request.diff_type,
        ref=request.ref or "(none)",
    )
    result = await git.generate_diff(
        request.repository,
        diff_type=request.diff_type,
        ref=request.ref,
    )
    return _diff_to_response(result)


@router.post(
    "/commit",
    response_model=CommitResultResponse,
    summary="Execute a commit",
    description=(
        "Commit all staged files with the provided message. "
        "Omit 'message' (or set auto_message=true) to auto-generate "
        "one from the staged diff."
    ),
)
async def git_commit(request: GitCommitRequest) -> CommitResultResponse:
    git = _get_git_manager()

    # Resolve commit message
    message = request.message
    if not message or request.auto_message:
        message = await git.prepare_commit_message(request.repository)

    logger.info(
        "git_commit requested",
        repository=request.repository,
        message=message[:60],
    )

    result = await git.commit_changes(
        request.repository,
        message,
        author_name=request.author_name,
        author_email=request.author_email,
    )

    if not result.success:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=result.error or "Commit failed.",
        )
    return _commit_result_to_response(result)


@router.get(
    "/history",
    response_model=CommitHistoryResponse,
    summary="Get commit history",
    description="Return recent commits from git log.",
)
async def git_history(
    repository: str,
    limit: int = 20,
    branch: str = "",
) -> CommitHistoryResponse:
    git = _get_git_manager()
    logger.info(
        "git_history requested",
        repository=repository,
        limit=limit,
        branch=branch or "HEAD",
    )
    commits = await git.history(repository, limit=limit, branch=branch)
    current = await git.current_branch(repository)
    return CommitHistoryResponse(
        repository=repository,
        branch=current,
        total=len(commits),
        commits=[_commit_entry_to_response(c) for c in commits],
    )
