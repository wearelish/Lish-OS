"""GitHub Engine package — GitHub Pull Request Engine (Sprint 19).

Public API::

    from app.github_engine import (
        # Manager (primary integration point)
        GitHubManager,

        # Sub-components (injectable for testing)
        GitHubClient,
        PullRequestBuilder,
        ReviewManager,
        LabelCatalogue,

        # Models
        RepositoryInfo,
        PullRequestResult,
        PullRequestStatus,
        PushResult,
        ReviewerResult,
        LabelResult,
        GitHubError,

        # Enums
        GitHubOperationStatus,
        PullRequestState,

        # Exceptions
        GitHubEngineError,
        GitHubAuthError,
        GitHubRepositoryError,
        GitHubBranchError,
        GitHubPullRequestError,
        GitHubPRAlreadyExistsError,
        GitHubReviewerError,
        GitHubLabelError,
        GitHubPushError,
        GitHubRateLimitError,
    )
"""

from app.github_engine.exceptions import (
    GitHubAuthError,
    GitHubBranchError,
    GitHubEngineError,
    GitHubLabelError,
    GitHubPRAlreadyExistsError,
    GitHubPullRequestError,
    GitHubPushError,
    GitHubRateLimitError,
    GitHubRepositoryError,
    GitHubReviewerError,
)
from app.github_engine.github_client import GitHubClient
from app.github_engine.github_manager import GitHubManager
from app.github_engine.labels import LabelCatalogue
from app.github_engine.models import (
    GitHubError,
    GitHubOperationStatus,
    LabelResult,
    PullRequestResult,
    PullRequestState,
    PullRequestStatus,
    PushResult,
    RepositoryInfo,
    ReviewerResult,
)
from app.github_engine.pull_request_builder import PullRequestBuilder
from app.github_engine.review_manager import ReviewManager

__all__ = [
    # Manager
    "GitHubManager",
    # Sub-components
    "GitHubClient",
    "PullRequestBuilder",
    "ReviewManager",
    "LabelCatalogue",
    # Models
    "RepositoryInfo",
    "PullRequestResult",
    "PullRequestStatus",
    "PushResult",
    "ReviewerResult",
    "LabelResult",
    "GitHubError",
    # Enums
    "GitHubOperationStatus",
    "PullRequestState",
    # Exceptions
    "GitHubEngineError",
    "GitHubAuthError",
    "GitHubRepositoryError",
    "GitHubBranchError",
    "GitHubPullRequestError",
    "GitHubPRAlreadyExistsError",
    "GitHubReviewerError",
    "GitHubLabelError",
    "GitHubPushError",
    "GitHubRateLimitError",
]
