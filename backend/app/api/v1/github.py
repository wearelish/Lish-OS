"""GitHub Engine API — /api/v1/github

GitHub Pull Request Engine endpoints (Sprint 19).

Routes
------
POST /api/v1/github/push
    Push the current (or named) local branch to its remote.

POST /api/v1/github/pull-request
    Create a new pull request.

PATCH /api/v1/github/pull-request
    Update an existing pull request (title, body, base, state).

POST /api/v1/github/reviewers
    Request reviewers on a pull request.

POST /api/v1/github/labels
    Apply labels to a pull request.

GET  /api/v1/github/pull-request/{number}
    Fetch the live status of a pull request.

Safety notes
------------
- Access tokens are sourced from the ``GitHubManager`` token provider
  (environment variable) and are never accepted as request body fields.
- Merging, approving reviews, and bypassing branch protection are not
  supported by any endpoint in this router.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import Field

from app.core.logging import get_logger
from app.schemas.base import BaseSchema

router = APIRouter(prefix="/github", tags=["github"])
logger = get_logger(__name__)


# ── Kernel accessor ───────────────────────────────────────────────────────────


def _get_github_manager() -> Any:
    """Return the GitHubManager from the kernel singleton."""
    from app.kernel import kernel as _k

    if not _k.is_initialized:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Kernel not yet initialized.",
        )
    mgr = _k.github_manager
    if mgr is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GitHubManager not yet initialized.",
        )
    return mgr


# ── Request schemas ───────────────────────────────────────────────────────────


class PushRequest(BaseSchema):
    """Request body for pushing a branch to a remote."""

    repository: str = Field(
        description="Absolute path to the local Git repository root."
    )
    branch: str = Field(
        description="Local branch name to push."
    )
    remote: str = Field(
        default="origin",
        description="Remote name (default: 'origin').",
    )


class CreatePullRequestRequest(BaseSchema):
    """Request body for creating a pull request."""

    owner: str = Field(
        description="GitHub organisation or username that owns the repository."
    )
    repository: str = Field(
        description="Repository name (without the owner prefix)."
    )
    head: str = Field(
        description="Head branch — the branch containing the changes."
    )
    base: str = Field(
        description="Base branch — the merge target (e.g. 'main')."
    )
    title: str = Field(
        default="",
        description=(
            "PR title override. Auto-generated from commit history when empty."
        ),
    )
    preamble: str = Field(
        default="",
        description="Custom text prepended to the PR description.",
    )
    draft: bool = Field(
        default=False,
        description="Create the PR as a draft.",
    )
    apply_labels: bool = Field(
        default=True,
        description="Automatically apply suggested labels after creation.",
    )
    repository_path: str = Field(
        default="",
        description=(
            "Absolute path to the local repository. When provided, the commit "
            "history and diff are read automatically."
        ),
    )


class UpdatePullRequestRequest(BaseSchema):
    """Request body for updating a pull request."""

    owner: str = Field(
        description="GitHub organisation or username."
    )
    repository: str = Field(
        description="Repository name."
    )
    number: int = Field(
        description="Pull request number to update."
    )
    title: str | None = Field(
        default=None,
        description="New PR title (omit to keep current).",
    )
    body: str | None = Field(
        default=None,
        description="New PR description (omit to keep current).",
    )
    base: str | None = Field(
        default=None,
        description="New base branch (omit to keep current).",
    )
    state: str | None = Field(
        default=None,
        description="New state: 'open' or 'closed' (omit to keep current).",
    )


class ReviewersRequest(BaseSchema):
    """Request body for assigning reviewers to a pull request."""

    owner: str = Field(
        description="GitHub organisation or username."
    )
    repository: str = Field(
        description="Repository name."
    )
    number: int = Field(
        description="Pull request number."
    )
    reviewers: list[str] = Field(
        description="GitHub login names to add as reviewers."
    )


class LabelsRequest(BaseSchema):
    """Request body for applying labels to a pull request."""

    owner: str = Field(
        description="GitHub organisation or username."
    )
    repository: str = Field(
        description="Repository name."
    )
    number: int = Field(
        description="Pull request number."
    )
    labels: list[str] = Field(
        description="Label names to apply."
    )


# ── Response schemas ──────────────────────────────────────────────────────────


class PushResponse(BaseSchema):
    branch: str
    remote: str
    success: bool
    commit_hash: str
    remote_url: str
    error: str | None


class PullRequestResponse(BaseSchema):
    number: int
    url: str
    title: str
    state: str
    draft: bool
    created: bool
    head: str
    base: str
    body: str
    success: bool
    error: str | None


class ReviewerResponse(BaseSchema):
    reviewers: list[str]
    requested: list[str]
    failed: list[str]
    pr_number: int
    success: bool
    error: str | None


class LabelResponse(BaseSchema):
    labels: list[str]
    applied: list[str]
    failed: list[str]
    pr_number: int
    success: bool
    error: str | None


class PullRequestStatusResponse(BaseSchema):
    number: int
    title: str
    state: str
    draft: bool
    url: str
    head: str
    base: str
    author: str
    reviewers: list[str]
    labels: list[str]
    commits: int
    additions: int
    deletions: int
    changed_files: int
    created_at: str
    updated_at: str
    merged_at: str | None
    mergeable: bool | None
    error: str | None


# ── Serialisation helpers ─────────────────────────────────────────────────────


def _push_to_response(r: Any) -> PushResponse:
    return PushResponse(
        branch=r.branch,
        remote=r.remote,
        success=r.success,
        commit_hash=r.commit_hash,
        remote_url=r.remote_url,
        error=r.error,
    )


def _pr_result_to_response(r: Any) -> PullRequestResponse:
    return PullRequestResponse(
        number=r.number,
        url=r.url,
        title=r.title,
        state=r.state.value if hasattr(r.state, "value") else str(r.state),
        draft=r.draft,
        created=r.created,
        head=r.head,
        base=r.base,
        body=r.body,
        success=r.success,
        error=r.error,
    )


def _reviewer_to_response(r: Any) -> ReviewerResponse:
    return ReviewerResponse(
        reviewers=r.reviewers,
        requested=r.requested,
        failed=r.failed,
        pr_number=r.pr_number,
        success=r.success,
        error=r.error,
    )


def _label_to_response(r: Any) -> LabelResponse:
    return LabelResponse(
        labels=r.labels,
        applied=r.applied,
        failed=r.failed,
        pr_number=r.pr_number,
        success=r.success,
        error=r.error,
    )


def _pr_status_to_response(s: Any) -> PullRequestStatusResponse:
    return PullRequestStatusResponse(
        number=s.number,
        title=s.title,
        state=s.state.value if hasattr(s.state, "value") else str(s.state),
        draft=s.draft,
        url=s.url,
        head=s.head,
        base=s.base,
        author=s.author,
        reviewers=s.reviewers,
        labels=s.labels,
        commits=s.commits,
        additions=s.additions,
        deletions=s.deletions,
        changed_files=s.changed_files,
        created_at=s.created_at.isoformat(),
        updated_at=s.updated_at.isoformat(),
        merged_at=s.merged_at.isoformat() if s.merged_at else None,
        mergeable=s.mergeable,
        error=s.error,
    )


# ── Helper: load commits + diff from a local repo ────────────────────────────


async def _load_repo_context(
    repository_path: str,
) -> tuple[list[Any], Any]:
    """Load recent commit history and full diff from a local repository.

    Returns ``(commits, diff)`` — both empty/None on any failure so the
    caller can degrade gracefully.
    """
    if not repository_path:
        return [], None

    try:
        from app.git_engine.git_manager import GitManager

        gm = GitManager(project_root=repository_path)
        commits = await gm.history(limit=20)
        diff = await gm.generate_diff(diff_type="full")
        return commits, diff
    except Exception as exc:
        logger.warning(
            "github_api.load_repo_context failed",
            repository=repository_path,
            error=str(exc),
        )
        return [], None


# ── Endpoints ─────────────────────────────────────────────────────────────────


@router.post(
    "/push",
    response_model=PushResponse,
    summary="Push a branch to its remote",
    description=(
        "Push the named local branch to the configured remote. "
        "Force push is never allowed. "
        "The working tree must be clean before pushing."
    ),
)
async def push_branch(request: PushRequest) -> PushResponse:
    """Push a local branch to the remote."""
    gh = _get_github_manager()
    logger.info(
        "github_api.push_branch",
        repository=request.repository,
        branch=request.branch,
        remote=request.remote,
    )
    try:
        result = await gh.push_branch(
            request.repository,
            request.branch,
            remote=request.remote,
        )
    except Exception as exc:
        from app.github_engine.exceptions import GitHubEngineError

        if isinstance(exc, GitHubEngineError):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=exc.message,
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    return _push_to_response(result)


@router.post(
    "/pull-request",
    response_model=PullRequestResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a pull request",
    description=(
        "Build and submit a new pull request. "
        "Title and description are auto-generated from commit history and diff "
        "when repository_path is supplied. "
        "Labels are applied automatically based on the branch name and commits."
    ),
)
async def create_pull_request(
    request: CreatePullRequestRequest,
) -> PullRequestResponse:
    """Create a new pull request."""
    gh = _get_github_manager()
    logger.info(
        "github_api.create_pull_request",
        owner=request.owner,
        repository=request.repository,
        head=request.head,
        base=request.base,
    )

    commits, diff = await _load_repo_context(request.repository_path)

    try:
        result = await gh.create_pull_request(
            request.owner,
            request.repository,
            head=request.head,
            base=request.base,
            commits=commits or None,
            diff=diff,
            title_override=request.title,
            preamble=request.preamble,
            draft=request.draft,
            apply_labels=request.apply_labels,
        )
    except Exception as exc:
        from app.github_engine.exceptions import (
            GitHubAuthError,
            GitHubEngineError,
            GitHubPRAlreadyExistsError,
        )

        if isinstance(exc, GitHubPRAlreadyExistsError):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=exc.message,
            ) from exc
        if isinstance(exc, GitHubAuthError):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=exc.message,
            ) from exc
        if isinstance(exc, GitHubEngineError):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=exc.message,
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc

    return _pr_result_to_response(result)


@router.patch(
    "/pull-request",
    response_model=PullRequestResponse,
    summary="Update a pull request",
    description=(
        "Update an existing pull request. Only fields that are explicitly "
        "provided will be sent to GitHub — omit a field to leave it unchanged."
    ),
)
async def update_pull_request(
    request: UpdatePullRequestRequest,
) -> PullRequestResponse:
    """Update an existing pull request."""
    gh = _get_github_manager()
    logger.info(
        "github_api.update_pull_request",
        owner=request.owner,
        repository=request.repository,
        number=request.number,
    )
    try:
        result = await gh.update_pull_request(
            request.owner,
            request.repository,
            request.number,
            title=request.title,
            body=request.body,
            base=request.base,
        )
    except Exception as exc:
        from app.github_engine.exceptions import GitHubEngineError

        if isinstance(exc, GitHubEngineError):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=exc.message,
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    return _pr_result_to_response(result)


@router.post(
    "/reviewers",
    response_model=ReviewerResponse,
    summary="Request pull request reviewers",
    description=(
        "Add one or more GitHub users as requested reviewers on a pull request. "
        "Reviewer logins that cannot be found are collected in 'failed' rather "
        "than causing the entire request to fail."
    ),
)
async def request_reviewers(request: ReviewersRequest) -> ReviewerResponse:
    """Assign reviewers to a pull request."""
    gh = _get_github_manager()
    logger.info(
        "github_api.request_reviewers",
        owner=request.owner,
        repository=request.repository,
        number=request.number,
        count=len(request.reviewers),
    )
    try:
        result = await gh.request_reviewers(
            request.owner,
            request.repository,
            request.number,
            request.reviewers,
        )
    except Exception as exc:
        from app.github_engine.exceptions import GitHubEngineError

        if isinstance(exc, GitHubEngineError):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=exc.message,
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    return _reviewer_to_response(result)


@router.post(
    "/labels",
    response_model=LabelResponse,
    summary="Apply labels to a pull request",
    description=(
        "Add labels to an existing pull request. "
        "Existing labels are preserved — this endpoint only adds, never removes. "
        "Labels not present in the repository are collected in 'failed'."
    ),
)
async def apply_labels(request: LabelsRequest) -> LabelResponse:
    """Apply labels to a pull request."""
    gh = _get_github_manager()
    logger.info(
        "github_api.apply_labels",
        owner=request.owner,
        repository=request.repository,
        number=request.number,
        labels=request.labels,
    )
    try:
        result = await gh.apply_labels(
            request.owner,
            request.repository,
            request.number,
            request.labels,
        )
    except Exception as exc:
        from app.github_engine.exceptions import GitHubEngineError

        if isinstance(exc, GitHubEngineError):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=exc.message,
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    return _label_to_response(result)


@router.get(
    "/pull-request/{number}",
    response_model=PullRequestStatusResponse,
    summary="Get pull request status",
    description=(
        "Fetch the live status of a pull request from GitHub, including "
        "state, reviewers, labels, commit counts, and diff statistics."
    ),
)
async def get_pull_request(
    number: int,
    owner: str,
    repository: str,
) -> PullRequestStatusResponse:
    """Fetch the current status of a pull request."""
    gh = _get_github_manager()
    logger.info(
        "github_api.get_pull_request",
        owner=owner,
        repository=repository,
        number=number,
    )
    try:
        result = await gh.get_pull_request(owner, repository, number)
    except Exception as exc:
        from app.github_engine.exceptions import (
            GitHubEngineError,
            GitHubRepositoryError,
        )

        if isinstance(exc, GitHubRepositoryError):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=exc.message,
            ) from exc
        if isinstance(exc, GitHubEngineError):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=exc.message,
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    return _pr_status_to_response(result)
