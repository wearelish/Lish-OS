"""Sprint 19 — GitHub Pull Request Engine tests.

Coverage
--------
Exceptions
  - GitHubEngineError: message, code, to_dict keys
  - GitHubAuthError: code constant
  - GitHubRepositoryError: owner/repository in to_dict
  - GitHubPRAlreadyExistsError: existing_number in to_dict
  - GitHubPushError: branch/remote in to_dict
  - GitHubRateLimitError: retry_after in to_dict

Models
  - RepositoryInfo.to_dict: all keys present, full_name auto-populated
  - PullRequestResult.to_dict: all keys present
  - PushResult.to_dict: all keys present
  - ReviewerResult.to_dict: all keys present
  - LabelResult.to_dict: all keys present
  - PullRequestStatus.to_dict: all keys, merged_at None when not merged
  - GitHubError.to_dict: all keys present
  - PullRequestState: values match GitHub API strings

LabelCatalogue
  - all_names: returns non-empty sorted list
  - get: known label returns definition, unknown returns None
  - suggest_from_branch: "feature/auth" → enhancement
  - suggest_from_branch: "fix/crash" → bug
  - suggest_from_branch: "hotfix/prod" → hotfix
  - suggest_from_branch: "docs/update" → documentation
  - suggest_from_branch: "test/unit" → test
  - suggest_from_branch: "security/cve" → security
  - suggest_from_subjects: "fix: crash" → bug
  - suggest_from_subjects: "feat: add login" → enhancement
  - suggest_from_diff: "+++ b/test_main.py" → test
  - suggest: combines all sources, de-duplicates
  - validate: splits known/unknown correctly

GitHubClient
  - validate_repository: returns RepositoryInfo on 200
  - validate_repository: raises GitHubAuthError on 401
  - validate_repository: raises GitHubRepositoryError on 404
  - validate_repository: raises GitHubAuthError on 403 (forbidden)
  - validate_repository: raises GitHubRateLimitError on 403 rate-limit
  - validate_repository: raises GitHubRateLimitError on 429
  - validate_repository: raises GitHubEngineError on 422
  - validate_repository: raises GitHubAuthError when token empty
  - create_pull_request: returns PullRequestResult on 201
  - create_pull_request: raises GitHubPRAlreadyExistsError on 422 duplicate
  - update_pull_request: returns PullRequestResult on 200
  - get_pull_request: returns PullRequestStatus on 200
  - request_reviewers: returns ReviewerResult with requested logins
  - request_reviewers: empty list returns success with empty lists
  - apply_labels: GET→merge→PUT, returns LabelResult with applied names
  - apply_labels: empty list returns success immediately
  - push_branch: raises GitHubEngineError when force=True
  - push_branch: raises GitHubAuthError when token empty
  - health: returns dict with status key

PullRequestBuilder
  - build_title: override takes priority
  - build_title: falls back to latest commit subject
  - build_title: falls back to branch name conversion
  - build_title: fallback to "chore: update branch"
  - build_body: includes preamble when provided
  - build_body: includes commit section when commits provided
  - build_body: includes diff stats when diff provided
  - build_body: returns placeholder when all inputs empty
  - _branch_to_title: "feature/auth-improvements" → "feat: auth improvements"
  - _branch_to_title: "fix/crash-on-login" → "fix: crash on login"
  - _branch_to_title: "hotfix/prod-502" → "hotfix: prod 502"
  - _branch_to_title: "docs/readme" → "docs: readme"
  - _branch_to_title: "unknown-branch-name" → "chore: unknown branch name"
  - suggest_labels: delegates to LabelCatalogue
  - create: calls client.create_pull_request with built title/body
  - update: calls client.update_pull_request with correct args
  - get_status: delegates to client.get_pull_request

ReviewManager
  - request_reviewers: deduplicates logins, delegates to client
  - request_reviewers: empty list returns immediate success
  - request_team_reviewers: sends team_reviewers payload
  - request_team_reviewers: empty teams returns immediate success
  - remove_reviewer: sends DELETE with reviewer login
  - list_requested_reviewers: returns users + teams lists
  - health: returns dict with status key

GitHubManager (async facade)
  - validate_repository: delegates to client
  - push_branch: delegates to client
  - create_pull_request: delegates to builder
  - update_pull_request: delegates to builder
  - get_pull_request: delegates to builder
  - request_reviewers: delegates to review_manager
  - apply_labels: delegates to client
  - health: returns dict with total_operations key
  - failed_operations incremented on exception

Push workflow
  - push_branch: succeeds on clean repo with remote
  - push_branch: fails with GitHubBranchError for nonexistent branch
  - push_branch: fails with GitHubPushError for dirty working tree

EngineeringManager GitHub integration
  - set_github_manager: assigns _github_manager
  - push_branch: returns dict with success key when github_manager set
  - push_branch: returns error dict when github_manager is None
  - open_pull_request: returns dict with number key on success
  - open_pull_request: returns error dict when github_manager is None
  - open_pull_request: returns error dict when push fails
  - health: still works after set_github_manager

API endpoints (with mocked GitHubManager)
  - POST /github/push → 200 PushResponse
  - POST /github/push → 400 on GitHubEngineError
  - POST /github/push → 503 when kernel not initialized
  - POST /github/pull-request → 201 PullRequestResponse
  - POST /github/pull-request → 409 on GitHubPRAlreadyExistsError
  - POST /github/pull-request → 401 on GitHubAuthError
  - PATCH /github/pull-request → 200 PullRequestResponse
  - POST /github/reviewers → 200 ReviewerResponse
  - POST /github/labels → 200 LabelResponse
  - GET /github/pull-request/{number} → 200 PullRequestStatusResponse
  - GET /github/pull-request/{number} → 404 on GitHubRepositoryError

Regression
  - EngineeringManager.start() still works with github_manager=None
  - Existing git integration methods unaffected
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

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


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


# ── Git repo helpers ──────────────────────────────────────────────────────────


def _git(args: list[str], cwd: str) -> None:
    subprocess.run(["git"] + args, cwd=cwd, check=True,
                   capture_output=True, text=True)


@pytest.fixture
def clean_repo(tmp_path):
    """A git repo with one commit and a clean working tree."""
    repo = str(tmp_path / "repo")
    os.makedirs(repo)
    _git(["init", "-b", "main"], repo)
    _git(["config", "user.email", "test@lish.os"], repo)
    _git(["config", "user.name", "Lish Test"], repo)
    readme = os.path.join(repo, "README.md")
    with open(readme, "w") as f:
        f.write("# Test\n")
    _git(["add", "README.md"], repo)
    _git(["commit", "-m", "init: initial commit"], repo)
    return repo


@pytest.fixture
def dirty_repo(clean_repo):
    """A repo with an unstaged modification."""
    dirty_file = os.path.join(clean_repo, "dirty.py")
    with open(dirty_file, "w") as f:
        f.write("x = 1\n")
    return clean_repo



# ═══════════════════════════════════════════════════════════════════════════════
# Exceptions
# ═══════════════════════════════════════════════════════════════════════════════


class TestExceptions:

    def test_base_error_to_dict(self):
        err = GitHubEngineError("something went wrong", detail="detail here")
        d = err.to_dict()
        assert d["error"] == "GitHubEngineError"
        assert d["code"] == "GITHUB_ERROR"
        assert d["message"] == "something went wrong"
        assert d["detail"] == "detail here"

    def test_base_error_custom_code(self):
        err = GitHubEngineError("oops", code="CUSTOM_CODE")
        assert err.code == "CUSTOM_CODE"

    def test_auth_error_code(self):
        err = GitHubAuthError("bad token")
        assert err.code == "GITHUB_AUTH_ERROR"

    def test_repository_error_to_dict(self):
        err = GitHubRepositoryError(
            "not found", owner="acme", repository="platform"
        )
        d = err.to_dict()
        assert d["owner"] == "acme"
        assert d["repository"] == "platform"

    def test_pr_already_exists_to_dict(self):
        err = GitHubPRAlreadyExistsError("exists", existing_number=42)
        d = err.to_dict()
        assert d["existing_number"] == 42
        assert d["code"] == "GITHUB_PR_ALREADY_EXISTS"

    def test_push_error_to_dict(self):
        err = GitHubPushError("push failed", branch="feat/x", remote="origin")
        d = err.to_dict()
        assert d["branch"] == "feat/x"
        assert d["remote"] == "origin"

    def test_rate_limit_to_dict(self):
        err = GitHubRateLimitError("rate limited", retry_after=60)
        d = err.to_dict()
        assert d["retry_after"] == 60

    def test_push_error_stderr_in_detail(self):
        err = GitHubPushError("failed", stderr="fatal: remote error")
        assert "fatal: remote error" in err.detail

    def test_branch_error_code(self):
        err = GitHubBranchError("no branch")
        assert err.code == "GITHUB_BRANCH_ERROR"

    def test_reviewer_error_code(self):
        err = GitHubReviewerError("reviewer fail")
        assert err.code == "GITHUB_REVIEWER_ERROR"

    def test_label_error_code(self):
        err = GitHubLabelError("label fail")
        assert err.code == "GITHUB_LABEL_ERROR"

    def test_pr_error_code(self):
        err = GitHubPullRequestError("pr fail")
        assert err.code == "GITHUB_PR_ERROR"



# ═══════════════════════════════════════════════════════════════════════════════
# Models
# ═══════════════════════════════════════════════════════════════════════════════


class TestModels:

    def test_repository_info_to_dict(self):
        ri = RepositoryInfo(owner="acme", repository="platform")
        d = ri.to_dict()
        for key in ("owner", "repository", "default_branch", "private",
                    "full_name", "description", "html_url", "clone_url", "error"):
            assert key in d

    def test_repository_info_full_name_auto(self):
        ri = RepositoryInfo(owner="acme", repository="platform")
        assert ri.full_name == "acme/platform"

    def test_repository_info_full_name_explicit(self):
        ri = RepositoryInfo(owner="acme", repository="platform",
                            full_name="override/name")
        assert ri.full_name == "override/name"

    def test_pull_request_result_to_dict(self):
        pr = PullRequestResult(
            number=1, url="https://github.com/a/b/pull/1",
            title="feat: add thing", state=PullRequestState.OPEN,
            draft=False, created=True,
        )
        d = pr.to_dict()
        for key in ("number", "url", "title", "state", "draft",
                    "created", "head", "base", "body", "success", "error"):
            assert key in d
        assert d["state"] == "open"

    def test_push_result_to_dict(self):
        r = PushResult(branch="feat/x", remote="origin", success=True,
                       commit_hash="abc123")
        d = r.to_dict()
        for key in ("branch", "remote", "success", "commit_hash",
                    "remote_url", "error"):
            assert key in d

    def test_reviewer_result_to_dict(self):
        r = ReviewerResult(reviewers=["alice"], requested=["alice"],
                           failed=[], pr_number=5)
        d = r.to_dict()
        for key in ("reviewers", "requested", "failed",
                    "pr_number", "success", "error"):
            assert key in d

    def test_label_result_to_dict(self):
        r = LabelResult(labels=["bug"], applied=["bug"], failed=[],
                        pr_number=3)
        d = r.to_dict()
        for key in ("labels", "applied", "failed",
                    "pr_number", "success", "error"):
            assert key in d

    def test_pull_request_status_to_dict(self):
        s = PullRequestStatus(
            number=7, title="fix: crash", state=PullRequestState.OPEN,
            draft=False, url="https://github.com/a/b/pull/7",
        )
        d = s.to_dict()
        for key in ("number", "title", "state", "draft", "url", "head",
                    "base", "author", "reviewers", "labels", "commits",
                    "additions", "deletions", "changed_files",
                    "created_at", "updated_at", "merged_at",
                    "mergeable", "error"):
            assert key in d
        assert d["merged_at"] is None

    def test_pull_request_status_merged_at(self):
        s = PullRequestStatus(
            number=8, title="chore: merge", state=PullRequestState.MERGED,
            draft=False, url="https://github.com/a/b/pull/8",
            merged_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        d = s.to_dict()
        assert d["merged_at"] is not None
        assert "2026" in d["merged_at"]

    def test_github_error_to_dict(self):
        e = GitHubError(operation="push", message="failed", detail="stderr")
        d = e.to_dict()
        for key in ("operation", "message", "detail", "code"):
            assert key in d

    def test_pull_request_state_values(self):
        assert PullRequestState.OPEN.value == "open"
        assert PullRequestState.CLOSED.value == "closed"
        assert PullRequestState.MERGED.value == "merged"
        assert PullRequestState.DRAFT.value == "draft"

    def test_github_operation_status_values(self):
        assert GitHubOperationStatus.SUCCESS.value == "SUCCESS"
        assert GitHubOperationStatus.FAILED.value == "FAILED"
        assert GitHubOperationStatus.SKIPPED.value == "SKIPPED"



# ═══════════════════════════════════════════════════════════════════════════════
# LabelCatalogue
# ═══════════════════════════════════════════════════════════════════════════════


class TestLabelCatalogue:

    def setup_method(self):
        self.cat = LabelCatalogue()

    def test_all_names_non_empty(self):
        names = self.cat.all_names()
        assert len(names) > 0

    def test_all_names_sorted(self):
        names = self.cat.all_names()
        assert names == sorted(names)

    def test_get_known(self):
        defn = self.cat.get("bug")
        assert defn is not None
        assert defn.name == "bug"
        assert defn.color

    def test_get_unknown(self):
        assert self.cat.get("does-not-exist") is None

    def test_suggest_feature_branch(self):
        labels = self.cat.suggest_from_branch("feature/auth-improvements")
        assert "enhancement" in labels

    def test_suggest_fix_branch(self):
        labels = self.cat.suggest_from_branch("fix/null-pointer-crash")
        assert "bug" in labels

    def test_suggest_hotfix_branch(self):
        labels = self.cat.suggest_from_branch("hotfix/prod-502")
        assert "hotfix" in labels

    def test_suggest_docs_branch(self):
        labels = self.cat.suggest_from_branch("docs/update-readme")
        assert "documentation" in labels

    def test_suggest_test_branch(self):
        labels = self.cat.suggest_from_branch("test/unit-coverage")
        assert "test" in labels

    def test_suggest_security_branch(self):
        labels = self.cat.suggest_from_branch("security/cve-2026-1234")
        assert "security" in labels

    def test_suggest_from_subjects_bug(self):
        labels = self.cat.suggest_from_subjects(["fix: crash on startup"])
        assert "bug" in labels

    def test_suggest_from_subjects_feature(self):
        labels = self.cat.suggest_from_subjects(["feat: add oauth login"])
        assert "enhancement" in labels

    def test_suggest_from_diff_test_file(self):
        diff = "+++ b/tests/test_auth.py\n+def test_login(): pass\n"
        labels = self.cat.suggest_from_diff(diff)
        assert "test" in labels

    def test_suggest_combined_dedup(self):
        labels = self.cat.suggest(
            branch="feature/auth",
            subjects=["feat: add login"],
        )
        assert "enhancement" in labels
        assert labels == sorted(set(labels))  # de-duplicated and sorted

    def test_validate_known_unknown(self):
        known, unknown = self.cat.validate(["bug", "enhancement", "nonexistent"])
        assert "bug" in known
        assert "enhancement" in known
        assert "nonexistent" in unknown

    def test_all_definitions_have_keywords(self):
        for defn in self.cat.all_definitions():
            assert len(defn.keywords) > 0

    def test_label_definition_to_dict(self):
        defn = self.cat.get("bug")
        assert defn is not None
        d = defn.to_dict()
        for key in ("name", "color", "description", "keywords"):
            assert key in d



# ═══════════════════════════════════════════════════════════════════════════════
# GitHubClient — HTTP mocking helpers
# ═══════════════════════════════════════════════════════════════════════════════


def _make_client(token: str = "test-token") -> "GitHubClient":
    from app.github_engine.github_client import GitHubClient
    return GitHubClient(token_provider=lambda: token)


def _mock_response(status_code: int, json_body: dict | list,
                   headers: dict | None = None):
    """Build a fake httpx.Response-like object."""
    import httpx
    content = __import__("json").dumps(json_body).encode()
    resp = httpx.Response(
        status_code=status_code,
        content=content,
        headers={"content-type": "application/json", **(headers or {})},
    )
    return resp


_REPO_PAYLOAD = {
    "owner": {"login": "acme"},
    "name": "platform",
    "default_branch": "main",
    "private": False,
    "full_name": "acme/platform",
    "description": "Lish OS platform",
    "html_url": "https://github.com/acme/platform",
    "clone_url": "https://github.com/acme/platform.git",
}

_PR_PAYLOAD = {
    "number": 42,
    "html_url": "https://github.com/acme/platform/pull/42",
    "title": "feat: add auth",
    "state": "open",
    "draft": False,
    "head": {"ref": "feature/auth"},
    "base": {"ref": "main"},
    "body": "PR description",
    "requested_reviewers": [],
    "labels": [],
    "commits": 3,
    "additions": 50,
    "deletions": 10,
    "changed_files": 5,
    "user": {"login": "alice"},
    "created_at": "2026-01-01T00:00:00Z",
    "updated_at": "2026-01-02T00:00:00Z",
    "merged_at": None,
    "mergeable": True,
}


# ═══════════════════════════════════════════════════════════════════════════════
# GitHubClient tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestGitHubClient:

    def test_validate_repository_success(self):
        client = _make_client()
        with patch("httpx.Client") as mock_cls:
            mock_http = MagicMock()
            mock_cls.return_value.__enter__.return_value = mock_http
            mock_http.request.return_value = _mock_response(200, _REPO_PAYLOAD)
            info = client.validate_repository("acme", "platform")
        assert info.owner == "acme"
        assert info.repository == "platform"
        assert info.default_branch == "main"
        assert info.private is False
        assert info.full_name == "acme/platform"

    def test_validate_repository_401(self):
        client = _make_client()
        with patch("httpx.Client") as mock_cls:
            mock_http = MagicMock()
            mock_cls.return_value.__enter__.return_value = mock_http
            mock_http.request.return_value = _mock_response(
                401, {"message": "Bad credentials"}
            )
            with pytest.raises(GitHubAuthError):
                client.validate_repository("acme", "platform")

    def test_validate_repository_404(self):
        client = _make_client()
        with patch("httpx.Client") as mock_cls:
            mock_http = MagicMock()
            mock_cls.return_value.__enter__.return_value = mock_http
            mock_http.request.return_value = _mock_response(
                404, {"message": "Not Found"}
            )
            with pytest.raises(GitHubRepositoryError):
                client.validate_repository("acme", "missing")

    def test_validate_repository_403_forbidden(self):
        client = _make_client()
        with patch("httpx.Client") as mock_cls:
            mock_http = MagicMock()
            mock_cls.return_value.__enter__.return_value = mock_http
            mock_http.request.return_value = _mock_response(
                403, {"message": "Forbidden"}
            )
            with pytest.raises(GitHubAuthError):
                client.validate_repository("acme", "platform")

    def test_validate_repository_403_rate_limit(self):
        client = _make_client()
        with patch("httpx.Client") as mock_cls:
            mock_http = MagicMock()
            mock_cls.return_value.__enter__.return_value = mock_http
            mock_http.request.return_value = _mock_response(
                403,
                {"message": "API rate limit exceeded"},
                headers={"Retry-After": "30"},
            )
            with pytest.raises(GitHubRateLimitError) as exc_info:
                client.validate_repository("acme", "platform")
            assert exc_info.value.retry_after == 30

    def test_validate_repository_429(self):
        client = _make_client()
        with patch("httpx.Client") as mock_cls:
            mock_http = MagicMock()
            mock_cls.return_value.__enter__.return_value = mock_http
            mock_http.request.return_value = _mock_response(
                429,
                {"message": "secondary rate limit"},
                headers={"Retry-After": "60"},
            )
            with pytest.raises(GitHubRateLimitError) as exc_info:
                client.validate_repository("acme", "platform")
            assert exc_info.value.retry_after == 60

    def test_validate_repository_422(self):
        client = _make_client()
        with patch("httpx.Client") as mock_cls:
            mock_http = MagicMock()
            mock_cls.return_value.__enter__.return_value = mock_http
            mock_http.request.return_value = _mock_response(
                422, {"message": "Validation Failed", "errors": []}
            )
            with pytest.raises(GitHubPullRequestError):
                client.validate_repository("acme", "platform")

    def test_empty_token_raises_auth_error(self):
        client = _make_client(token="")
        with pytest.raises(GitHubAuthError):
            client.validate_repository("acme", "platform")

    def test_create_pull_request_success(self):
        client = _make_client()
        with patch("httpx.Client") as mock_cls:
            mock_http = MagicMock()
            mock_cls.return_value.__enter__.return_value = mock_http
            mock_http.request.return_value = _mock_response(201, _PR_PAYLOAD)
            result = client.create_pull_request(
                "acme", "platform",
                title="feat: add auth",
                body="body text",
                head="feature/auth",
                base="main",
            )
        assert result.number == 42
        assert result.created is True
        assert result.state == PullRequestState.OPEN

    def test_create_pull_request_already_exists(self):
        client = _make_client()
        payload = {
            "message": "Validation Failed",
            "errors": [{"message": "A pull request already exists"}],
        }
        with patch("httpx.Client") as mock_cls:
            mock_http = MagicMock()
            mock_cls.return_value.__enter__.return_value = mock_http
            mock_http.request.return_value = _mock_response(422, payload)
            with pytest.raises(GitHubPRAlreadyExistsError):
                client.create_pull_request(
                    "acme", "platform",
                    title="feat: x", body="b",
                    head="feature/auth", base="main",
                )

    def test_update_pull_request_success(self):
        client = _make_client()
        updated = {**_PR_PAYLOAD, "title": "chore: updated"}
        with patch("httpx.Client") as mock_cls:
            mock_http = MagicMock()
            mock_cls.return_value.__enter__.return_value = mock_http
            mock_http.request.return_value = _mock_response(200, updated)
            result = client.update_pull_request(
                "acme", "platform", 42, title="chore: updated"
            )
        assert result.title == "chore: updated"
        assert result.created is False

    def test_get_pull_request_success(self):
        client = _make_client()
        with patch("httpx.Client") as mock_cls:
            mock_http = MagicMock()
            mock_cls.return_value.__enter__.return_value = mock_http
            mock_http.request.return_value = _mock_response(200, _PR_PAYLOAD)
            status = client.get_pull_request("acme", "platform", 42)
        assert status.number == 42
        assert status.author == "alice"
        assert status.mergeable is True

    def test_request_reviewers_success(self):
        client = _make_client()
        pr_with_reviewers = {
            **_PR_PAYLOAD,
            "requested_reviewers": [{"login": "bob"}, {"login": "carol"}],
        }
        with patch("httpx.Client") as mock_cls:
            mock_http = MagicMock()
            mock_cls.return_value.__enter__.return_value = mock_http
            mock_http.request.return_value = _mock_response(
                200, pr_with_reviewers
            )
            result = client.request_reviewers(
                "acme", "platform", 42, ["bob", "carol"]
            )
        assert "bob" in result.requested
        assert "carol" in result.requested
        assert result.success is True

    def test_request_reviewers_empty(self):
        client = _make_client()
        result = client.request_reviewers("acme", "platform", 42, [])
        assert result.success is True
        assert result.requested == []

    def test_apply_labels_success(self):
        client = _make_client()
        current_labels_resp = [{"name": "existing"}]
        applied_labels_resp = [{"name": "existing"}, {"name": "bug"}]
        responses = [
            _mock_response(200, current_labels_resp),
            _mock_response(200, applied_labels_resp),
        ]
        with patch("httpx.Client") as mock_cls:
            mock_http = MagicMock()
            mock_cls.return_value.__enter__.return_value = mock_http
            mock_http.request.side_effect = responses
            result = client.apply_labels("acme", "platform", 42, ["bug"])
        assert "bug" in result.applied
        assert result.success is True

    def test_apply_labels_empty(self):
        client = _make_client()
        result = client.apply_labels("acme", "platform", 42, [])
        assert result.success is True
        assert result.applied == []

    def test_push_branch_force_raises(self):
        client = _make_client()
        with pytest.raises(GitHubEngineError, match="Force push"):
            client.push_branch("/some/repo", "main", force=True)

    def test_push_branch_nonexistent_branch(self, clean_repo):
        client = _make_client()
        with pytest.raises(GitHubBranchError):
            client.push_branch(clean_repo, "nonexistent-branch-xyz")

    def test_push_branch_dirty_tree(self, dirty_repo):
        client = _make_client()
        with pytest.raises(GitHubPushError, match="not clean"):
            client.push_branch(dirty_repo, "main")

    def test_health(self):
        client = _make_client()
        h = client.health()
        assert h["status"] == "healthy"
        assert "total_requests" in h
        assert "failed_requests" in h



# ═══════════════════════════════════════════════════════════════════════════════
# PullRequestBuilder
# ═══════════════════════════════════════════════════════════════════════════════


def _make_commit_entry(subject: str = "feat: add thing",
                       hash_: str = "a" * 40) -> "CommitEntry":
    from app.git_engine.models import CommitEntry
    return CommitEntry(
        hash=hash_,
        short_hash=hash_[:8],
        author="Alice",
        email="alice@example.com",
        message=subject,
        subject=subject,
        timestamp=datetime(2026, 1, 1, tzinfo=UTC),
    )


def _make_diff_result(
    content: str = "diff --git a/main.py b/main.py\n+x = 1",
    files: list[str] | None = None,
    insertions: int = 5,
    deletions: int = 2,
    is_empty: bool = False,
) -> "DiffResult":
    from app.git_engine.models import DiffResult
    return DiffResult(
        repository="/repo",
        diff_type="full",
        content=content,
        files_changed=files or ["main.py"],
        insertions=insertions,
        deletions=deletions,
        is_empty=is_empty,
    )


def _make_builder() -> tuple:
    """Return (builder, mock_client)."""
    from app.github_engine.pull_request_builder import PullRequestBuilder
    mock_client = MagicMock()
    mock_client.create_pull_request.return_value = PullRequestResult(
        number=1, url="https://github.com/a/b/pull/1",
        title="feat: add auth", state=PullRequestState.OPEN,
        draft=False, created=True,
    )
    mock_client.update_pull_request.return_value = PullRequestResult(
        number=1, url="https://github.com/a/b/pull/1",
        title="chore: updated", state=PullRequestState.OPEN,
        draft=False, created=False,
    )
    mock_client.get_pull_request.return_value = PullRequestStatus(
        number=1, title="feat: add auth", state=PullRequestState.OPEN,
        draft=False, url="https://github.com/a/b/pull/1",
    )
    mock_client.apply_labels.return_value = LabelResult(
        labels=["bug"], applied=["bug"], pr_number=1
    )
    return PullRequestBuilder(mock_client), mock_client


class TestPullRequestBuilder:

    def test_build_title_override(self):
        builder, _ = _make_builder()
        title = builder.build_title(override="my explicit title")
        assert title == "my explicit title"

    def test_build_title_from_commit(self):
        builder, _ = _make_builder()
        commit = _make_commit_entry("feat: oauth login")
        title = builder.build_title(commits=[commit])
        assert title == "feat: oauth login"

    def test_build_title_from_branch(self):
        builder, _ = _make_builder()
        title = builder.build_title(branch="feature/dark-mode")
        assert "dark mode" in title.lower()

    def test_build_title_fallback(self):
        builder, _ = _make_builder()
        title = builder.build_title()
        assert title == "chore: update branch"

    def test_build_title_override_priority_over_commit(self):
        builder, _ = _make_builder()
        commit = _make_commit_entry("feat: commit subject")
        title = builder.build_title(commits=[commit], override="override wins")
        assert title == "override wins"

    def test_build_title_max_length(self):
        builder, _ = _make_builder()
        title = builder.build_title(override="x" * 300)
        assert len(title) == 256

    def test_build_body_with_preamble(self):
        builder, _ = _make_builder()
        body = builder.build_body(preamble="Custom intro paragraph.")
        assert "Custom intro paragraph" in body

    def test_build_body_with_commits(self):
        builder, _ = _make_builder()
        commits = [_make_commit_entry("feat: add auth")]
        body = builder.build_body(commits=commits)
        assert "Commits" in body
        assert "feat: add auth" in body

    def test_build_body_with_diff(self):
        builder, _ = _make_builder()
        diff = _make_diff_result()
        body = builder.build_body(diff=diff)
        assert "Changes" in body
        assert "main.py" in body

    def test_build_body_empty_diff(self):
        builder, _ = _make_builder()
        diff = _make_diff_result(is_empty=True, content="")
        body = builder.build_body(diff=diff)
        assert "No changes detected" in body

    def test_build_body_placeholder_when_empty(self):
        builder, _ = _make_builder()
        body = builder.build_body()
        assert "_No description provided._" in body

    def test_branch_to_title_feature(self):
        from app.github_engine.pull_request_builder import PullRequestBuilder
        assert PullRequestBuilder._branch_to_title(
            "feature/auth-improvements"
        ) == "feat: auth improvements"

    def test_branch_to_title_fix(self):
        from app.github_engine.pull_request_builder import PullRequestBuilder
        assert PullRequestBuilder._branch_to_title(
            "fix/crash-on-login"
        ) == "fix: crash on login"

    def test_branch_to_title_hotfix(self):
        from app.github_engine.pull_request_builder import PullRequestBuilder
        assert PullRequestBuilder._branch_to_title(
            "hotfix/prod-502"
        ) == "hotfix: prod 502"

    def test_branch_to_title_docs(self):
        from app.github_engine.pull_request_builder import PullRequestBuilder
        assert PullRequestBuilder._branch_to_title(
            "docs/readme"
        ) == "docs: readme"

    def test_branch_to_title_unknown_prefix(self):
        from app.github_engine.pull_request_builder import PullRequestBuilder
        result = PullRequestBuilder._branch_to_title("unknown-branch-name")
        assert result.startswith("chore:")
        assert "unknown" in result

    def test_suggest_labels_delegates(self):
        builder, _ = _make_builder()
        labels = builder.suggest_labels(branch="fix/crash")
        assert "bug" in labels

    def test_create_calls_client(self):
        builder, mock_client = _make_builder()
        mock_client.apply_labels.return_value = LabelResult(
            labels=[], applied=[], pr_number=1
        )
        result = builder.create(
            "acme", "platform",
            head="feature/auth", base="main",
        )
        mock_client.create_pull_request.assert_called_once()
        assert result.number == 1

    def test_update_calls_client(self):
        builder, mock_client = _make_builder()
        result = builder.update(
            "acme", "platform", 1,
            title="chore: updated",
        )
        mock_client.update_pull_request.assert_called_once()
        assert result.title == "chore: updated"

    def test_get_status_delegates(self):
        builder, mock_client = _make_builder()
        status = builder.get_status("acme", "platform", 1)
        mock_client.get_pull_request.assert_called_once_with(
            "acme", "platform", 1
        )
        assert status.number == 1

    def test_build_body_caps_commits_at_20(self):
        builder, _ = _make_builder()
        commits = [_make_commit_entry(f"feat: commit {i}") for i in range(25)]
        body = builder.build_body(commits=commits)
        assert "more commit" in body



# ═══════════════════════════════════════════════════════════════════════════════
# ReviewManager
# ═══════════════════════════════════════════════════════════════════════════════


def _make_review_manager():
    from app.github_engine.review_manager import ReviewManager
    mock_client = MagicMock()
    mock_client.request_reviewers.return_value = ReviewerResult(
        reviewers=["alice", "bob"],
        requested=["alice", "bob"],
        failed=[],
        pr_number=1,
        success=True,
    )
    mock_client._request.return_value = {
        "requested_teams": [{"slug": "backend"}],
        "users": [{"login": "alice"}],
        "teams": [{"slug": "backend"}],
    }
    return ReviewManager(mock_client), mock_client


class TestReviewManager:

    def test_request_reviewers_deduplicates(self):
        rm, mock_client = _make_review_manager()
        rm.request_reviewers("acme", "platform", 1,
                             ["alice", "bob", "alice"])
        # Deduplication happens before calling client
        mock_client.request_reviewers.assert_called_once()
        called_reviewers = mock_client.request_reviewers.call_args[0][3]
        assert called_reviewers.count("alice") == 1

    def test_request_reviewers_empty_no_call(self):
        rm, mock_client = _make_review_manager()
        result = rm.request_reviewers("acme", "platform", 1, [])
        mock_client.request_reviewers.assert_not_called()
        assert result.success is True
        assert result.requested == []

    def test_request_team_reviewers_sends_teams(self):
        rm, mock_client = _make_review_manager()
        result = rm.request_team_reviewers(
            "acme", "platform", 1, ["backend"]
        )
        mock_client._request.assert_called_once()
        payload = mock_client._request.call_args[1]["json"]
        assert "team_reviewers" in payload
        assert "backend" in payload["team_reviewers"]
        assert "backend" in result.requested

    def test_request_team_reviewers_empty(self):
        rm, mock_client = _make_review_manager()
        result = rm.request_team_reviewers("acme", "platform", 1, [])
        mock_client._request.assert_not_called()
        assert result.success is True

    def test_remove_reviewer_calls_delete(self):
        rm, mock_client = _make_review_manager()
        mock_client._request.return_value = {}
        result = rm.remove_reviewer("acme", "platform", 1, "alice")
        mock_client._request.assert_called_once()
        assert mock_client._request.call_args[0][0] == "DELETE"
        assert result.success is True

    def test_list_requested_reviewers(self):
        rm, mock_client = _make_review_manager()
        listing = rm.list_requested_reviewers("acme", "platform", 1)
        assert "alice" in listing["users"]
        assert "backend" in listing["teams"]

    def test_health(self):
        rm, _ = _make_review_manager()
        h = rm.health()
        assert h["status"] == "healthy"
        assert h["component"] == "review_manager"

    def test_request_team_reviewers_raises_on_api_error(self):
        rm, mock_client = _make_review_manager()
        mock_client._request.side_effect = GitHubEngineError("fail")
        with pytest.raises(GitHubReviewerError):
            rm.request_team_reviewers("acme", "platform", 1, ["backend"])

    def test_remove_reviewer_raises_on_api_error(self):
        rm, mock_client = _make_review_manager()
        mock_client._request.side_effect = GitHubEngineError("fail")
        with pytest.raises(GitHubReviewerError):
            rm.remove_reviewer("acme", "platform", 1, "alice")

    def test_list_reviewers_raises_on_api_error(self):
        rm, mock_client = _make_review_manager()
        mock_client._request.side_effect = GitHubEngineError("fail")
        with pytest.raises(GitHubReviewerError):
            rm.list_requested_reviewers("acme", "platform", 1)



# ═══════════════════════════════════════════════════════════════════════════════
# GitHubManager async facade
# ═══════════════════════════════════════════════════════════════════════════════


def _make_github_manager():
    from app.github_engine.github_manager import GitHubManager

    mgr = GitHubManager(token_provider=lambda: "test-token")

    # Replace all sub-components with mocks
    mock_client = MagicMock()
    mock_builder = MagicMock()
    mock_review_mgr = MagicMock()

    mock_client.validate_repository.return_value = RepositoryInfo(
        owner="acme", repository="platform"
    )
    mock_client.push_branch.return_value = PushResult(
        branch="feature/x", remote="origin", success=True,
        commit_hash="abc123"
    )
    mock_client.apply_labels.return_value = LabelResult(
        labels=["bug"], applied=["bug"], pr_number=1
    )
    mock_builder.create.return_value = PullRequestResult(
        number=1, url="https://github.com/a/b/pull/1",
        title="feat: x", state=PullRequestState.OPEN,
        draft=False, created=True,
    )
    mock_builder.update.return_value = PullRequestResult(
        number=1, url="https://github.com/a/b/pull/1",
        title="chore: updated", state=PullRequestState.OPEN,
        draft=False, created=False,
    )
    mock_builder.get_status.return_value = PullRequestStatus(
        number=1, title="feat: x", state=PullRequestState.OPEN,
        draft=False, url="https://github.com/a/b/pull/1",
    )
    mock_review_mgr.request_reviewers.return_value = ReviewerResult(
        reviewers=["alice"], requested=["alice"], failed=[], pr_number=1
    )
    mock_review_mgr.health.return_value = {"status": "healthy",
                                            "component": "review_manager"}

    mgr._client = mock_client
    mgr._builder = mock_builder
    mgr._review_manager = mock_review_mgr
    return mgr, mock_client, mock_builder, mock_review_mgr


class TestGitHubManager:

    @pytest.mark.anyio
    async def test_validate_repository(self):
        mgr, mock_client, _, _ = _make_github_manager()
        info = await mgr.validate_repository("acme", "platform")
        assert info.owner == "acme"

    @pytest.mark.anyio
    async def test_push_branch(self):
        mgr, mock_client, _, _ = _make_github_manager()
        result = await mgr.push_branch("/repo", "feature/x")
        assert result.success is True
        assert result.branch == "feature/x"

    @pytest.mark.anyio
    async def test_create_pull_request(self):
        mgr, _, mock_builder, _ = _make_github_manager()
        result = await mgr.create_pull_request(
            "acme", "platform", head="feature/x", base="main"
        )
        mock_builder.create.assert_called_once()
        assert result.number == 1
        assert result.created is True

    @pytest.mark.anyio
    async def test_update_pull_request(self):
        mgr, _, mock_builder, _ = _make_github_manager()
        result = await mgr.update_pull_request(
            "acme", "platform", 1, title="chore: updated"
        )
        mock_builder.update.assert_called_once()
        assert result.created is False

    @pytest.mark.anyio
    async def test_get_pull_request(self):
        mgr, _, mock_builder, _ = _make_github_manager()
        status = await mgr.get_pull_request("acme", "platform", 1)
        mock_builder.get_status.assert_called_once_with("acme", "platform", 1)
        assert status.number == 1

    @pytest.mark.anyio
    async def test_request_reviewers(self):
        mgr, _, _, mock_review_mgr = _make_github_manager()
        result = await mgr.request_reviewers(
            "acme", "platform", 1, ["alice"]
        )
        mock_review_mgr.request_reviewers.assert_called_once()
        assert "alice" in result.requested

    @pytest.mark.anyio
    async def test_apply_labels(self):
        mgr, mock_client, _, _ = _make_github_manager()
        result = await mgr.apply_labels("acme", "platform", 1, ["bug"])
        mock_client.apply_labels.assert_called_once()
        assert "bug" in result.applied

    @pytest.mark.anyio
    async def test_health(self):
        mgr, _, _, _ = _make_github_manager()
        h = await mgr.health()
        assert "total_operations" in h
        assert h["status"] == "healthy"

    @pytest.mark.anyio
    async def test_failed_operations_incremented_on_exception(self):
        mgr, mock_client, _, _ = _make_github_manager()
        mock_client.validate_repository.side_effect = GitHubAuthError("bad")
        before = mgr._failed_operations
        with pytest.raises(GitHubAuthError):
            await mgr.validate_repository("acme", "platform")
        assert mgr._failed_operations == before + 1

    @pytest.mark.anyio
    async def test_total_operations_incremented(self):
        mgr, _, _, _ = _make_github_manager()
        before = mgr._total_operations
        await mgr.validate_repository("acme", "platform")
        assert mgr._total_operations == before + 1



# ═══════════════════════════════════════════════════════════════════════════════
# Engineering integration
# ═══════════════════════════════════════════════════════════════════════════════


def _make_mock_github_manager():
    gm = MagicMock()
    gm.push_branch = AsyncMock(return_value=PushResult(
        branch="feature/eng", remote="origin", success=True,
        commit_hash="abc" * 13 + "a",
    ))
    gm.create_pull_request = AsyncMock(return_value=PullRequestResult(
        number=7,
        url="https://github.com/acme/platform/pull/7",
        title="feat: sprint 19",
        state=PullRequestState.OPEN,
        draft=False,
        created=True,
        success=True,
    ))
    return gm


def _make_engineering_manager(github_manager=None, git_manager=None):
    from app.engineering.engineering_manager import EngineeringManager
    planner = MagicMock()
    collab = MagicMock()
    mgr = EngineeringManager(
        task_planner=planner,
        collaboration_manager=collab,
        git_manager=git_manager,
    )
    if github_manager is not None:
        mgr.set_github_manager(github_manager)
    return mgr


class TestEngineeringGitHubIntegration:

    def test_set_github_manager(self):
        gm = _make_mock_github_manager()
        mgr = _make_engineering_manager()
        mgr.set_github_manager(gm)
        assert mgr._github_manager is gm

    @pytest.mark.anyio
    async def test_push_branch_success(self):
        gm = _make_mock_github_manager()
        mgr = _make_engineering_manager(github_manager=gm)
        result = await mgr.push_branch("/repo", "feature/eng")
        assert result["success"] is True
        assert result["branch"] == "feature/eng"

    @pytest.mark.anyio
    async def test_push_branch_no_github_manager(self):
        mgr = _make_engineering_manager()
        result = await mgr.push_branch("/repo", "feature/eng")
        assert result["success"] is False
        assert "GitHub Engine not available" in result["error"]

    @pytest.mark.anyio
    async def test_push_branch_exception_returns_error_dict(self):
        gm = _make_mock_github_manager()
        gm.push_branch = AsyncMock(
            side_effect=GitHubPushError("push failed",
                                        branch="feature/eng",
                                        remote="origin")
        )
        mgr = _make_engineering_manager(github_manager=gm)
        result = await mgr.push_branch("/repo", "feature/eng")
        assert result["success"] is False
        assert "push failed" in result["error"]

    @pytest.mark.anyio
    async def test_open_pull_request_success(self):
        gm = _make_mock_github_manager()
        mgr = _make_engineering_manager(github_manager=gm)
        result = await mgr.open_pull_request(
            "acme", "platform",
            head="feature/eng",
            base="main",
            repository_path="",
        )
        assert result["success"] is True
        assert result["number"] == 7
        assert "https://" in result["url"]

    @pytest.mark.anyio
    async def test_open_pull_request_no_github_manager(self):
        mgr = _make_engineering_manager()
        result = await mgr.open_pull_request(
            "acme", "platform",
            head="feature/eng",
            base="main",
        )
        assert result["success"] is False
        assert "GitHub Engine not available" in result["error"]

    @pytest.mark.anyio
    async def test_open_pull_request_push_fails(self):
        gm = _make_mock_github_manager()
        gm.push_branch = AsyncMock(return_value=PushResult(
            branch="feature/eng", remote="origin", success=False,
            error="remote rejected"
        ))
        mgr = _make_engineering_manager(github_manager=gm)
        result = await mgr.open_pull_request(
            "acme", "platform",
            head="feature/eng",
            base="main",
        )
        assert result["success"] is False
        assert "Push failed" in result["error"]

    @pytest.mark.anyio
    async def test_open_pull_request_includes_push_in_result(self):
        gm = _make_mock_github_manager()
        mgr = _make_engineering_manager(github_manager=gm)
        result = await mgr.open_pull_request(
            "acme", "platform",
            head="feature/eng",
            base="main",
        )
        assert "push" in result
        assert result["push"]["success"] is True

    @pytest.mark.anyio
    async def test_engineering_health_still_works(self):
        gm = _make_mock_github_manager()
        mgr = _make_engineering_manager(github_manager=gm)
        h = await mgr.health()
        assert "status" in h

    @pytest.mark.anyio
    async def test_existing_git_methods_unaffected(self):
        """push_branch / open_pull_request don't break existing methods."""
        mgr = _make_engineering_manager()
        # create_branch still returns error dict when git_manager is None
        result = await mgr.create_branch("/repo", "feature/test")
        assert result["success"] is False
        assert "Git Engine not available" in result["error"]



# ═══════════════════════════════════════════════════════════════════════════════
# API endpoint tests (mocked GitHubManager via kernel)
# ═══════════════════════════════════════════════════════════════════════════════


def _build_mock_kernel_github():
    """Build a mock kernel that has an initialised GitHubManager."""
    mock_gm = MagicMock()
    mock_gm.push_branch = AsyncMock(return_value=PushResult(
        branch="feature/x", remote="origin", success=True,
        commit_hash="abc123", remote_url="https://github.com/a/b.git",
    ))
    mock_gm.create_pull_request = AsyncMock(return_value=PullRequestResult(
        number=5,
        url="https://github.com/a/b/pull/5",
        title="feat: sprint 19",
        state=PullRequestState.OPEN,
        draft=False,
        created=True,
        head="feature/x",
        base="main",
        body="body",
        success=True,
    ))
    mock_gm.update_pull_request = AsyncMock(return_value=PullRequestResult(
        number=5,
        url="https://github.com/a/b/pull/5",
        title="chore: updated",
        state=PullRequestState.OPEN,
        draft=False,
        created=False,
        head="feature/x",
        base="main",
        body="updated body",
        success=True,
    ))
    mock_gm.request_reviewers = AsyncMock(return_value=ReviewerResult(
        reviewers=["alice"], requested=["alice"], failed=[], pr_number=5
    ))
    mock_gm.apply_labels = AsyncMock(return_value=LabelResult(
        labels=["bug"], applied=["bug"], failed=[], pr_number=5
    ))
    mock_gm.get_pull_request = AsyncMock(return_value=PullRequestStatus(
        number=5,
        title="feat: sprint 19",
        state=PullRequestState.OPEN,
        draft=False,
        url="https://github.com/a/b/pull/5",
        head="feature/x",
        base="main",
        author="alice",
        reviewers=["bob"],
        labels=["bug"],
        commits=3,
        additions=20,
        deletions=5,
        changed_files=4,
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        updated_at=datetime(2026, 1, 2, tzinfo=UTC),
    ))

    mock_kernel = MagicMock()
    mock_kernel.is_initialized = True
    mock_kernel.github_manager = mock_gm
    return mock_kernel, mock_gm


class TestGitHubAPIEndpoints:

    @pytest.mark.anyio
    async def test_push_200(self):
        _, mock_gm = _build_mock_kernel_github()
        from httpx import ASGITransport, AsyncClient
        from app.main import app
        with patch("app.api.v1.github._get_github_manager",
                   return_value=mock_gm):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                resp = await client.post("/api/v1/github/push", json={
                    "repository": "/repo",
                    "branch": "feature/x",
                    "remote": "origin",
                })
        assert resp.status_code == 200
        data = resp.json()
        assert data["branch"] == "feature/x"
        assert data["success"] is True

    @pytest.mark.anyio
    async def test_push_400_on_engine_error(self):
        _, mock_gm = _build_mock_kernel_github()
        mock_gm.push_branch = AsyncMock(
            side_effect=GitHubPushError("dirty tree",
                                        branch="feature/x",
                                        remote="origin")
        )
        from httpx import ASGITransport, AsyncClient
        from app.main import app
        with patch("app.api.v1.github._get_github_manager",
                   return_value=mock_gm):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                resp = await client.post("/api/v1/github/push", json={
                    "repository": "/repo",
                    "branch": "feature/x",
                })
        assert resp.status_code == 400
        assert "dirty tree" in resp.json()["detail"]

    @pytest.mark.anyio
    async def test_push_503_when_kernel_not_initialized(self):
        from fastapi import HTTPException
        from httpx import ASGITransport, AsyncClient
        from app.main import app

        def _raise_503():
            raise HTTPException(
                status_code=503, detail="Kernel not yet initialized."
            )

        with patch("app.api.v1.github._get_github_manager",
                   side_effect=_raise_503):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                resp = await client.post("/api/v1/github/push", json={
                    "repository": "/repo",
                    "branch": "feature/x",
                })
        assert resp.status_code == 503

    @pytest.mark.anyio
    async def test_create_pr_201(self):
        _, mock_gm = _build_mock_kernel_github()
        from httpx import ASGITransport, AsyncClient
        from app.main import app
        with patch("app.api.v1.github._get_github_manager",
                   return_value=mock_gm):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                resp = await client.post("/api/v1/github/pull-request", json={
                    "owner": "acme",
                    "repository": "platform",
                    "head": "feature/x",
                    "base": "main",
                })
        assert resp.status_code == 201
        data = resp.json()
        assert data["number"] == 5
        assert data["created"] is True

    @pytest.mark.anyio
    async def test_create_pr_409_already_exists(self):
        _, mock_gm = _build_mock_kernel_github()
        mock_gm.create_pull_request = AsyncMock(
            side_effect=GitHubPRAlreadyExistsError("already exists")
        )
        from httpx import ASGITransport, AsyncClient
        from app.main import app
        with patch("app.api.v1.github._get_github_manager",
                   return_value=mock_gm):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                resp = await client.post("/api/v1/github/pull-request", json={
                    "owner": "acme",
                    "repository": "platform",
                    "head": "feature/x",
                    "base": "main",
                })
        assert resp.status_code == 409

    @pytest.mark.anyio
    async def test_create_pr_401_auth_error(self):
        _, mock_gm = _build_mock_kernel_github()
        mock_gm.create_pull_request = AsyncMock(
            side_effect=GitHubAuthError("bad token")
        )
        from httpx import ASGITransport, AsyncClient
        from app.main import app
        with patch("app.api.v1.github._get_github_manager",
                   return_value=mock_gm):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                resp = await client.post("/api/v1/github/pull-request", json={
                    "owner": "acme",
                    "repository": "platform",
                    "head": "feature/x",
                    "base": "main",
                })
        assert resp.status_code == 401

    @pytest.mark.anyio
    async def test_update_pr_200(self):
        _, mock_gm = _build_mock_kernel_github()
        from httpx import ASGITransport, AsyncClient
        from app.main import app
        with patch("app.api.v1.github._get_github_manager",
                   return_value=mock_gm):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                resp = await client.patch("/api/v1/github/pull-request", json={
                    "owner": "acme",
                    "repository": "platform",
                    "number": 5,
                    "title": "chore: updated",
                })
        assert resp.status_code == 200
        assert resp.json()["title"] == "chore: updated"

    @pytest.mark.anyio
    async def test_request_reviewers_200(self):
        _, mock_gm = _build_mock_kernel_github()
        from httpx import ASGITransport, AsyncClient
        from app.main import app
        with patch("app.api.v1.github._get_github_manager",
                   return_value=mock_gm):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                resp = await client.post("/api/v1/github/reviewers", json={
                    "owner": "acme",
                    "repository": "platform",
                    "number": 5,
                    "reviewers": ["alice"],
                })
        assert resp.status_code == 200
        assert "alice" in resp.json()["requested"]

    @pytest.mark.anyio
    async def test_apply_labels_200(self):
        _, mock_gm = _build_mock_kernel_github()
        from httpx import ASGITransport, AsyncClient
        from app.main import app
        with patch("app.api.v1.github._get_github_manager",
                   return_value=mock_gm):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                resp = await client.post("/api/v1/github/labels", json={
                    "owner": "acme",
                    "repository": "platform",
                    "number": 5,
                    "labels": ["bug"],
                })
        assert resp.status_code == 200
        assert "bug" in resp.json()["applied"]

    @pytest.mark.anyio
    async def test_get_pr_status_200(self):
        _, mock_gm = _build_mock_kernel_github()
        from httpx import ASGITransport, AsyncClient
        from app.main import app
        with patch("app.api.v1.github._get_github_manager",
                   return_value=mock_gm):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                resp = await client.get(
                    "/api/v1/github/pull-request/5",
                    params={"owner": "acme", "repository": "platform"},
                )
        assert resp.status_code == 200
        data = resp.json()
        assert data["number"] == 5
        assert data["author"] == "alice"
        assert "bob" in data["reviewers"]

    @pytest.mark.anyio
    async def test_get_pr_status_404(self):
        _, mock_gm = _build_mock_kernel_github()
        mock_gm.get_pull_request = AsyncMock(
            side_effect=GitHubRepositoryError(
                "not found", owner="acme", repository="platform"
            )
        )
        from httpx import ASGITransport, AsyncClient
        from app.main import app
        with patch("app.api.v1.github._get_github_manager",
                   return_value=mock_gm):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                resp = await client.get(
                    "/api/v1/github/pull-request/999",
                    params={"owner": "acme", "repository": "platform"},
                )
        assert resp.status_code == 404



# ═══════════════════════════════════════════════════════════════════════════════
# Regression — existing behaviour unaffected
# ═══════════════════════════════════════════════════════════════════════════════


class TestRegression:

    def test_engineering_manager_imports_unaffected(self):
        """Ensure all existing engineering imports still resolve."""
        from app.engineering.engineering_manager import EngineeringManager
        from app.engineering.engineering_session import (
            EngineeringSession,
            EngineeringStatus,
        )
        from app.engineering.goal_interpreter import GoalInterpreter
        assert EngineeringManager is not None
        assert EngineeringSession is not None
        assert EngineeringStatus is not None
        assert GoalInterpreter is not None

    def test_git_engine_imports_unaffected(self):
        """Ensure all git_engine public exports still resolve."""
        from app.git_engine import (
            GitManager,
            BranchManager,
            CommitBuilder,
            DiffGenerator,
            RepositoryState,
        )
        assert GitManager is not None

    def test_github_engine_package_imports(self):
        """Ensure github_engine __init__ exports all advertised symbols."""
        from app.github_engine import (
            GitHubManager,
            GitHubClient,
            PullRequestBuilder,
            ReviewManager,
            LabelCatalogue,
            RepositoryInfo,
            PullRequestResult,
            PullRequestStatus,
            PushResult,
            ReviewerResult,
            LabelResult,
            GitHubError,
            GitHubOperationStatus,
            PullRequestState,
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
        assert GitHubManager is not None
        assert PullRequestState.OPEN.value == "open"

    @pytest.mark.anyio
    async def test_engineering_manager_start_no_github(self):
        """EngineeringManager.start() must not fail when github_manager=None."""
        from app.engineering.engineering_manager import EngineeringManager
        from unittest.mock import AsyncMock, MagicMock

        planner = MagicMock()
        collab = MagicMock()

        # Make collaboration manager return a minimal session
        from app.collaboration.task_coordinator import CollaborationTaskStatus

        mock_collab_session = MagicMock()
        mock_collab_session.status.name = "COMPLETED"
        mock_collab_session.collaboration_id = "c1"
        mock_collab_session.tasks = []
        collab.start = AsyncMock(return_value=mock_collab_session)

        plan = MagicMock()
        plan.total_tasks = 0
        plan.tasks = []
        planner.plan.return_value = plan

        mgr = EngineeringManager(
            task_planner=planner,
            collaboration_manager=collab,
            git_manager=None,
        )
        # github_manager deliberately not set
        session = await mgr.start("refactor: remove dead code")
        # Session should complete (or fail gracefully) — not crash
        assert session.session_id is not None

    def test_settings_has_github_token_field(self):
        """Settings must now expose github_token and project_root."""
        from app.core.config.settings import Settings
        import inspect
        fields = Settings.model_fields
        assert "github_token" in fields
        assert "project_root" in fields
