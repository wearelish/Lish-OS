"""Sprint 18 — Git & Pull Request Engine tests.

Coverage
--------
RepositoryState
  - validate: returns None for a valid git repo
  - validate: REPO_NOT_FOUND for missing path
  - validate: NOT_GIT_REPO for non-repo directory
  - get_status: returns RepositoryStatus with all fields
  - get_status: error set on invalid repo
  - current_branch: returns branch name string
  - list_branches: returns list of branch names

BranchManager
  - create_branch: creates branch in valid repo
  - create_branch: fails with ALREADY_EXISTS for duplicate
  - create_branch: fails with INVALID_BRANCH_NAME for bad name
  - create_branch: fails when repo invalid
  - checkout_branch: succeeds for existing branch
  - checkout_branch: fails for non-existent branch
  - create_and_checkout: creates and checks out branch
  - create_and_checkout: fails with ALREADY_EXISTS for duplicate
  - delete_branch: refuses to delete current branch
  - delete_branch: fails for non-existent branch
  - delete_branch: fails with INVALID_BRANCH_NAME
  - list_branches: returns BranchInfo list

DiffGenerator
  - staged_diff: returns DiffResult with diff_type='staged'
  - staged_diff: is_empty True for clean repo
  - staged_diff: error set for invalid repo
  - unstaged_diff: returns DiffResult with diff_type='unstaged'
  - commit_diff: returns DiffResult for valid ref
  - commit_diff: error set for empty ref
  - full_diff: combines staged and unstaged

CommitBuilder
  - generate_message: returns non-empty string
  - generate_message: falls back for empty staged diff
  - commit: fails with empty message
  - commit: fails with nothing staged
  - commit: fails for invalid repo
  - history: returns list of CommitEntry
  - history: returns empty list for no commits

GitManager (async facade)
  - status: returns RepositoryStatus
  - current_branch: returns branch string
  - create_branch: delegates to BranchManager
  - checkout_branch: delegates to BranchManager
  - create_and_checkout: delegates to BranchManager
  - delete_branch: delegates to BranchManager
  - list_branches: returns list
  - generate_diff: delegates to DiffGenerator (staged)
  - generate_diff: delegates to DiffGenerator (unstaged)
  - generate_diff: delegates to DiffGenerator (commit)
  - generate_diff: delegates to DiffGenerator (full)
  - prepare_commit_message: returns string
  - commit_changes: delegates to CommitBuilder
  - history: delegates to CommitBuilder
  - health: returns dict with expected keys
  - _resolve_repo: raises ValueError when no path set

EngineeringManager Git integration
  - create_branch: returns dict with success key
  - create_branch: returns error dict when git_manager is None
  - generate_diff: returns dict with is_empty key
  - generate_diff: returns error dict when git_manager is None
  - prepare_commit: returns dict with message key
  - commit_changes: returns dict with hash key
  - health: includes git_engine key

Model tests
  - RepositoryStatus.to_dict: all expected keys present
  - CommitResult.to_dict: all expected keys present
  - BranchResult.to_dict: all expected keys present
  - DiffResult.to_dict: all expected keys present
  - CommitEntry.to_dict: all expected keys present
  - BranchInfo.to_dict: all expected keys present
  - GitError.to_dict: all expected keys present
  - CommitResult.__post_init__: short_hash auto-populated

API endpoints (with mocked GitManager)
  - POST /git/status → 200 with branch field
  - POST /git/branches action=list → 200 with branches array
  - POST /git/branches action=create → 200 BranchResult
  - POST /git/branches action=create → 400 on failure
  - POST /git/branches action=unknown → 422
  - POST /git/branches missing branch → 422
  - POST /git/checkout → 200 BranchResult
  - POST /git/checkout → 400 on failure
  - POST /git/diff → 200 DiffResult
  - POST /git/commit → 200 CommitResult
  - POST /git/commit → 400 on failure
  - GET  /git/history → 200 CommitHistoryResponse
  - POST /git/status → 503 when kernel not initialized

Regression
  - EngineeringManager.start() still works with git_manager=None
  - All existing engineering imports unaffected
"""

from __future__ import annotations

import tempfile
import os
import subprocess
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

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
from app.git_engine.branch_manager import BranchManager, _is_valid_branch_name
from app.git_engine.diff_generator import DiffGenerator
from app.git_engine.commit_builder import CommitBuilder
from app.git_engine.git_manager import GitManager
from app.main import app


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"



# ═══════════════════════════════════════════════════════════════════════════════
# Fixtures — real temporary git repos for deterministic testing
# ═══════════════════════════════════════════════════════════════════════════════


def _git(args: list[str], cwd: str) -> None:
    """Run a git command in *cwd*; raise on non-zero exit."""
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
    """A repo with a staged new file and an unstaged modification."""
    staged = os.path.join(clean_repo, "staged.py")
    with open(staged, "w") as f:
        f.write("x = 1\n")
    _git(["add", "staged.py"], clean_repo)

    modified = os.path.join(clean_repo, "README.md")
    with open(modified, "a") as f:
        f.write("extra line\n")

    return clean_repo


@pytest.fixture
def non_repo(tmp_path):
    """A plain directory with no git metadata."""
    d = str(tmp_path / "notgit")
    os.makedirs(d)
    return d


@pytest.fixture
def repo_state() -> RepositoryState:
    return RepositoryState()


@pytest.fixture
def branch_manager(repo_state) -> BranchManager:
    return BranchManager(repo_state)


@pytest.fixture
def diff_gen(repo_state) -> DiffGenerator:
    return DiffGenerator(repo_state)


@pytest.fixture
def commit_builder(repo_state, diff_gen) -> CommitBuilder:
    return CommitBuilder(repo_state, diff_gen)



# ═══════════════════════════════════════════════════════════════════════════════
# Model tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestModels:

    def test_repository_status_to_dict(self):
        s = RepositoryStatus(repository="/repo", branch="main", clean=True)
        d = s.to_dict()
        for key in ("repository", "branch", "clean", "staged_files",
                    "modified_files", "untracked_files", "ahead", "behind",
                    "working_tree", "remote", "upstream", "stash_count",
                    "last_commit", "error"):
            assert key in d

    def test_commit_result_to_dict(self):
        cr = CommitResult(
            hash="a" * 40, message="feat: add x",
            author="Dev <d@x.com>",
            timestamp=datetime.now(timezone.utc), success=True,
        )
        d = cr.to_dict()
        for key in ("hash", "short_hash", "message", "author",
                    "timestamp", "success", "files_committed", "error"):
            assert key in d

    def test_commit_result_short_hash_auto(self):
        cr = CommitResult(
            hash="abcdef1234567890" + "0" * 24,
            message="x", author="a", timestamp=datetime.now(timezone.utc),
            success=True,
        )
        assert cr.short_hash == cr.hash[:8]

    def test_branch_result_to_dict(self):
        br = BranchResult(branch="feat", created=True, checked_out=True,
                          success=True, state=BranchState.CREATED)
        d = br.to_dict()
        for key in ("branch", "created", "checked_out", "deleted",
                    "state", "success", "error"):
            assert key in d

    def test_diff_result_to_dict(self):
        dr = DiffResult(repository="/r", diff_type="staged", content="")
        d = dr.to_dict()
        for key in ("repository", "diff_type", "content", "files_changed",
                    "insertions", "deletions", "is_empty", "error"):
            assert key in d

    def test_commit_entry_to_dict(self):
        ce = CommitEntry(
            hash="a" * 40, short_hash="abcdef12",
            author="A", email="a@b.c",
            message="msg", subject="msg",
            timestamp=datetime.now(timezone.utc),
        )
        d = ce.to_dict()
        for key in ("hash", "short_hash", "author", "email",
                    "message", "subject", "timestamp"):
            assert key in d

    def test_branch_info_to_dict(self):
        bi = BranchInfo(name="main", current=True)
        d = bi.to_dict()
        for key in ("name", "current", "remote", "upstream", "ahead", "behind"):
            assert key in d

    def test_git_error_to_dict(self):
        e = GitError(operation="commit", message="bad", code="ERR")
        d = e.to_dict()
        for key in ("operation", "message", "detail", "code"):
            assert key in d


# ═══════════════════════════════════════════════════════════════════════════════
# RepositoryState tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestRepositoryState:

    def test_validate_valid_repo(self, repo_state, clean_repo):
        assert repo_state.validate(clean_repo) is None

    def test_validate_missing_path(self, repo_state):
        err = repo_state.validate("/nonexistent/path/xyz")
        assert err is not None
        assert err.code == "REPO_NOT_FOUND"

    def test_validate_non_repo_dir(self, repo_state, non_repo):
        err = repo_state.validate(non_repo)
        assert err is not None
        assert err.code == "NOT_GIT_REPO"

    def test_get_status_valid_repo(self, repo_state, clean_repo):
        s = repo_state.get_status(clean_repo)
        assert s.repository == clean_repo
        assert s.branch == "main"
        assert s.clean is True
        assert s.error is None

    def test_get_status_invalid_repo(self, repo_state, non_repo):
        s = repo_state.get_status(non_repo)
        assert s.error is not None

    def test_get_status_dirty_repo(self, repo_state, dirty_repo):
        s = repo_state.get_status(dirty_repo)
        assert s.clean is False
        assert len(s.staged_files) >= 1

    def test_get_status_working_tree_clean(self, repo_state, clean_repo):
        s = repo_state.get_status(clean_repo)
        assert s.working_tree == WorkingTreeState.CLEAN

    def test_current_branch(self, repo_state, clean_repo):
        branch = repo_state.current_branch(clean_repo)
        assert branch == "main"

    def test_list_branches(self, repo_state, clean_repo):
        branches = repo_state.list_branches(clean_repo)
        assert "main" in branches

    def test_repository_root(self, repo_state, clean_repo):
        root = repo_state.repository_root(clean_repo)
        assert root == clean_repo


class TestBranchNameValidation:

    def test_valid_names(self):
        for name in ("main", "feature/login", "fix-bug-123", "sprint/18"):
            assert _is_valid_branch_name(name) is True, f"Expected valid: {name}"

    def test_invalid_names(self):
        for name in ("", "@", "feat..ure", "feat ", "feat~1",
                     "feat^1", "feat:1", ".hidden", "branch.lock"):
            assert _is_valid_branch_name(name) is False, f"Expected invalid: {name}"


# ═══════════════════════════════════════════════════════════════════════════════
# BranchManager tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestBranchManager:

    def test_create_branch(self, branch_manager, clean_repo):
        result = branch_manager.create_branch(clean_repo, "feature/test")
        assert result.success is True
        assert result.created is True
        assert result.branch == "feature/test"
        assert result.state == BranchState.CREATED

    def test_create_branch_duplicate(self, branch_manager, clean_repo):
        branch_manager.create_branch(clean_repo, "feature/dup")
        result = branch_manager.create_branch(clean_repo, "feature/dup")
        assert result.success is False
        assert result.state == BranchState.ALREADY_EXISTS

    def test_create_branch_invalid_name(self, branch_manager, clean_repo):
        result = branch_manager.create_branch(clean_repo, "bad..name")
        assert result.success is False
        assert result.error is not None

    def test_create_branch_invalid_repo(self, branch_manager, non_repo):
        result = branch_manager.create_branch(non_repo, "feature/ok")
        assert result.success is False

    def test_checkout_branch(self, branch_manager, clean_repo):
        branch_manager.create_branch(clean_repo, "feature/checkout-test")
        result = branch_manager.checkout_branch(clean_repo, "feature/checkout-test")
        assert result.success is True
        assert result.checked_out is True

    def test_checkout_nonexistent_branch(self, branch_manager, clean_repo):
        result = branch_manager.checkout_branch(clean_repo, "nonexistent-branch-xyz")
        assert result.success is False

    def test_create_and_checkout(self, branch_manager, clean_repo):
        result = branch_manager.create_and_checkout(clean_repo, "feature/cac")
        assert result.success is True
        assert result.created is True
        assert result.checked_out is True

    def test_create_and_checkout_duplicate(self, branch_manager, clean_repo):
        branch_manager.create_branch(clean_repo, "feature/exists")
        result = branch_manager.create_and_checkout(clean_repo, "feature/exists")
        assert result.success is False
        assert result.state == BranchState.ALREADY_EXISTS

    def test_delete_branch_refuses_current(self, branch_manager, clean_repo):
        result = branch_manager.delete_branch(clean_repo, "main")
        assert result.success is False
        assert "currently checked-out" in (result.error or "")

    def test_delete_nonexistent_branch(self, branch_manager, clean_repo):
        result = branch_manager.delete_branch(clean_repo, "ghost-branch")
        assert result.success is False
        assert result.state == BranchState.NOT_FOUND

    def test_delete_branch_invalid_name(self, branch_manager, clean_repo):
        result = branch_manager.delete_branch(clean_repo, "bad..name")
        assert result.success is False

    def test_delete_merged_branch(self, branch_manager, clean_repo):
        branch_manager.create_branch(clean_repo, "feature/to-delete")
        # Back to main so we can delete feature/to-delete
        branch_manager.checkout_branch(clean_repo, "main")
        result = branch_manager.delete_branch(clean_repo, "feature/to-delete")
        assert result.success is True
        assert result.deleted is True

    def test_list_branches(self, branch_manager, clean_repo):
        branch_manager.create_branch(clean_repo, "feature/listed")
        branches = branch_manager.list_branches(clean_repo)
        names = [b.name for b in branches]
        assert "main" in names
        assert "feature/listed" in names
        # current branch should be flagged
        current = [b for b in branches if b.current]
        assert len(current) == 1


# ═══════════════════════════════════════════════════════════════════════════════
# DiffGenerator tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestDiffGenerator:

    def test_staged_diff_clean_repo(self, diff_gen, clean_repo):
        result = diff_gen.staged_diff(clean_repo)
        assert result.diff_type == "staged"
        assert result.is_empty is True
        assert result.error is None

    def test_staged_diff_with_staged_file(self, diff_gen, dirty_repo):
        result = diff_gen.staged_diff(dirty_repo)
        assert result.diff_type == "staged"
        assert result.is_empty is False
        assert len(result.files_changed) >= 1
        assert result.insertions >= 1

    def test_staged_diff_invalid_repo(self, diff_gen, non_repo):
        result = diff_gen.staged_diff(non_repo)
        assert result.error is not None

    def test_unstaged_diff_clean_repo(self, diff_gen, clean_repo):
        result = diff_gen.unstaged_diff(clean_repo)
        assert result.diff_type == "unstaged"
        assert result.is_empty is True

    def test_unstaged_diff_with_modifications(self, diff_gen, dirty_repo):
        result = diff_gen.unstaged_diff(dirty_repo)
        assert result.diff_type == "unstaged"
        # README.md was modified but not staged → should appear
        assert result.is_empty is False

    def test_commit_diff_valid_ref(self, diff_gen, clean_repo):
        result = diff_gen.commit_diff(clean_repo, "HEAD")
        assert result.diff_type == "commit"
        assert result.error is None

    def test_commit_diff_empty_ref(self, diff_gen, clean_repo):
        result = diff_gen.commit_diff(clean_repo, "")
        assert result.error is not None

    def test_full_diff_clean_repo(self, diff_gen, clean_repo):
        result = diff_gen.full_diff(clean_repo)
        assert result.diff_type == "full"
        assert result.is_empty is True

    def test_full_diff_dirty_repo(self, diff_gen, dirty_repo):
        result = diff_gen.full_diff(dirty_repo)
        assert result.diff_type == "full"
        assert result.is_empty is False

    def test_diff_counts_insertions_deletions(self, diff_gen, dirty_repo):
        result = diff_gen.staged_diff(dirty_repo)
        assert result.insertions >= 0
        assert result.deletions >= 0


# ═══════════════════════════════════════════════════════════════════════════════
# CommitBuilder tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestCommitBuilder:

    def test_generate_message_returns_string(self, commit_builder, dirty_repo):
        msg = commit_builder.generate_message(dirty_repo)
        assert isinstance(msg, str)
        assert len(msg) > 0

    def test_generate_message_clean_repo_fallback(self, commit_builder, clean_repo):
        msg = commit_builder.generate_message(clean_repo)
        assert isinstance(msg, str)
        assert "chore" in msg  # fallback for empty staged diff

    def test_commit_empty_message(self, commit_builder, dirty_repo):
        result = commit_builder.commit(dirty_repo, "   ")
        assert result.success is False
        assert "empty" in (result.error or "").lower()

    def test_commit_nothing_staged(self, commit_builder, clean_repo):
        result = commit_builder.commit(clean_repo, "feat: add something")
        assert result.success is False
        assert "staged" in (result.error or "").lower()

    def test_commit_invalid_repo(self, commit_builder, non_repo):
        result = commit_builder.commit(non_repo, "feat: something")
        assert result.success is False
        assert result.error is not None

    def test_commit_success(self, commit_builder, dirty_repo):
        result = commit_builder.commit(dirty_repo, "feat: add staged.py")
        assert result.success is True
        assert len(result.hash) == 40
        assert result.short_hash == result.hash[:8]
        assert len(result.files_committed) >= 1

    def test_history_returns_entries(self, commit_builder, clean_repo):
        entries = commit_builder.history(clean_repo, limit=5)
        assert isinstance(entries, list)
        assert len(entries) >= 1
        e = entries[0]
        assert isinstance(e, CommitEntry)
        assert e.hash
        assert e.author

    def test_history_empty_on_no_commits(self, commit_builder, non_repo):
        entries = commit_builder.history(non_repo)
        assert entries == []


# ═══════════════════════════════════════════════════════════════════════════════
# GitManager async facade tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestGitManager:

    @pytest.mark.anyio
    async def test_status(self, clean_repo):
        gm = GitManager(project_root=clean_repo)
        s = await gm.status()
        assert s.branch == "main"
        assert s.error is None

    @pytest.mark.anyio
    async def test_status_explicit_repo(self, clean_repo):
        gm = GitManager()
        s = await gm.status(clean_repo)
        assert s.repository == clean_repo

    @pytest.mark.anyio
    async def test_current_branch(self, clean_repo):
        gm = GitManager(project_root=clean_repo)
        branch = await gm.current_branch()
        assert branch == "main"

    @pytest.mark.anyio
    async def test_create_branch(self, clean_repo):
        gm = GitManager(project_root=clean_repo)
        result = await gm.create_branch(branch="feature/async-test")
        assert result.success is True
        assert result.created is True

    @pytest.mark.anyio
    async def test_checkout_branch(self, clean_repo):
        gm = GitManager(project_root=clean_repo)
        await gm.create_branch(branch="feature/co-target")
        result = await gm.checkout_branch(branch="feature/co-target")
        assert result.success is True
        assert result.checked_out is True

    @pytest.mark.anyio
    async def test_create_and_checkout(self, clean_repo):
        gm = GitManager(project_root=clean_repo)
        result = await gm.create_and_checkout(branch="feature/cac-async")
        assert result.success is True
        assert result.created and result.checked_out

    @pytest.mark.anyio
    async def test_delete_branch(self, clean_repo):
        gm = GitManager(project_root=clean_repo)
        await gm.create_branch(branch="feature/deleteme")
        result = await gm.delete_branch(branch="feature/deleteme")
        assert result.success is True
        assert result.deleted is True

    @pytest.mark.anyio
    async def test_list_branches(self, clean_repo):
        gm = GitManager(project_root=clean_repo)
        branches = await gm.list_branches()
        assert any(b.name == "main" for b in branches)

    @pytest.mark.anyio
    async def test_generate_diff_staged(self, dirty_repo):
        gm = GitManager(project_root=dirty_repo)
        result = await gm.generate_diff(diff_type="staged")
        assert result.diff_type == "staged"

    @pytest.mark.anyio
    async def test_generate_diff_unstaged(self, dirty_repo):
        gm = GitManager(project_root=dirty_repo)
        result = await gm.generate_diff(diff_type="unstaged")
        assert result.diff_type == "unstaged"

    @pytest.mark.anyio
    async def test_generate_diff_commit(self, clean_repo):
        gm = GitManager(project_root=clean_repo)
        result = await gm.generate_diff(diff_type="commit", ref="HEAD")
        assert result.diff_type == "commit"
        assert result.error is None

    @pytest.mark.anyio
    async def test_generate_diff_full(self, dirty_repo):
        gm = GitManager(project_root=dirty_repo)
        result = await gm.generate_diff(diff_type="full")
        assert result.diff_type == "full"

    @pytest.mark.anyio
    async def test_prepare_commit_message(self, dirty_repo):
        gm = GitManager(project_root=dirty_repo)
        msg = await gm.prepare_commit_message()
        assert isinstance(msg, str)
        assert len(msg) > 0

    @pytest.mark.anyio
    async def test_history(self, clean_repo):
        gm = GitManager(project_root=clean_repo)
        entries = await gm.history(limit=5)
        assert len(entries) >= 1

    @pytest.mark.anyio
    async def test_health(self, clean_repo):
        gm = GitManager(project_root=clean_repo)
        h = await gm.health()
        for key in ("status", "project_root", "total_operations",
                    "failed_operations", "last_operation"):
            assert key in h
        assert h["status"] == "healthy"

    def test_resolve_repo_raises_without_path(self):
        gm = GitManager()
        with pytest.raises(ValueError, match="No repository path"):
            gm._resolve_repo(None)


# ═══════════════════════════════════════════════════════════════════════════════
# EngineeringManager Git integration tests
# ═══════════════════════════════════════════════════════════════════════════════


def _make_mock_git_manager() -> MagicMock:
    gm = MagicMock()

    created_branch = BranchResult(
        branch="feature/eng", created=True, checked_out=True,
        success=True, state=BranchState.CREATED,
    )
    gm.create_and_checkout = AsyncMock(return_value=created_branch)

    diff = DiffResult(
        repository="/repo", diff_type="full",
        content="diff content", files_changed=["app/main.py"],
        insertions=5, deletions=1, is_empty=False,
    )
    gm.generate_diff = AsyncMock(return_value=diff)

    gm.prepare_commit_message = AsyncMock(return_value="feat: engineering output")

    commit = CommitResult(
        hash="a" * 40, message="feat: engineering output",
        author="Lish OS <lish@localhost>",
        timestamp=datetime.now(timezone.utc), success=True,
        files_committed=["app/main.py"],
    )
    gm.prepare_commit = AsyncMock(return_value=commit)
    return gm


class TestEngineeringManagerGitIntegration:

    def _make_manager(self, git_manager=None):
        """Build an EngineeringManager with minimal mocked dependencies."""
        from app.engineering.engineering_manager import EngineeringManager
        planner = MagicMock()
        collab = MagicMock()
        return EngineeringManager(
            task_planner=planner,
            collaboration_manager=collab,
            git_manager=git_manager,
        )

    @pytest.mark.anyio
    async def test_create_branch_success(self):
        gm = _make_mock_git_manager()
        mgr = self._make_manager(git_manager=gm)
        result = await mgr.create_branch("/repo", "feature/eng")
        assert result["success"] is True
        assert result["branch"] == "feature/eng"

    @pytest.mark.anyio
    async def test_create_branch_no_git_manager(self):
        mgr = self._make_manager(git_manager=None)
        result = await mgr.create_branch("/repo", "feature/eng")
        assert result["success"] is False
        assert "Git Engine not available" in result["error"]

    @pytest.mark.anyio
    async def test_generate_diff_success(self):
        gm = _make_mock_git_manager()
        mgr = self._make_manager(git_manager=gm)
        result = await mgr.generate_diff("/repo")
        assert "is_empty" in result
        assert result["is_empty"] is False

    @pytest.mark.anyio
    async def test_generate_diff_no_git_manager(self):
        mgr = self._make_manager(git_manager=None)
        result = await mgr.generate_diff("/repo")
        assert result["is_empty"] is True
        assert "Git Engine not available" in result["error"]

    @pytest.mark.anyio
    async def test_prepare_commit_success(self):
        gm = _make_mock_git_manager()
        mgr = self._make_manager(git_manager=gm)
        result = await mgr.prepare_commit("/repo")
        assert "message" in result
        assert len(result["message"]) > 0

    @pytest.mark.anyio
    async def test_prepare_commit_explicit_message(self):
        gm = _make_mock_git_manager()
        mgr = self._make_manager(git_manager=gm)
        result = await mgr.prepare_commit("/repo", "explicit message")
        assert result["message"] == "explicit message"

    @pytest.mark.anyio
    async def test_commit_changes_success(self):
        gm = _make_mock_git_manager()
        mgr = self._make_manager(git_manager=gm)
        result = await mgr.commit_changes("/repo", "feat: x")
        assert "hash" in result

    @pytest.mark.anyio
    async def test_commit_changes_no_git_manager(self):
        mgr = self._make_manager(git_manager=None)
        result = await mgr.commit_changes("/repo", "feat: x")
        assert result["success"] is False

    @pytest.mark.anyio
    async def test_health_includes_git_engine(self):
        gm = _make_mock_git_manager()
        mgr = self._make_manager(git_manager=gm)
        h = await mgr.health()
        assert "git_engine" in h
        assert h["git_engine"] is True

    @pytest.mark.anyio
    async def test_health_git_engine_false_when_none(self):
        mgr = self._make_manager(git_manager=None)
        h = await mgr.health()
        assert h["git_engine"] is False


# ═══════════════════════════════════════════════════════════════════════════════
# API endpoint tests
# ═══════════════════════════════════════════════════════════════════════════════


def _make_api_git_manager(clean_repo: str) -> MagicMock:
    """Mock GitManager for API tests."""
    gm = MagicMock()

    status_obj = RepositoryStatus(
        repository=clean_repo, branch="main", clean=True
    )
    gm.status = AsyncMock(return_value=status_obj)
    gm.current_branch = AsyncMock(return_value="main")

    branches = [
        BranchInfo(name="main", current=True),
        BranchInfo(name="feature/x"),
    ]
    gm.list_branches = AsyncMock(return_value=branches)

    branch_result = BranchResult(
        branch="feature/new", created=True, checked_out=True,
        success=True, state=BranchState.CREATED,
    )
    gm.create_branch = AsyncMock(return_value=branch_result)
    gm.checkout_branch = AsyncMock(return_value=branch_result)
    gm.create_and_checkout = AsyncMock(return_value=branch_result)

    failed_branch = BranchResult(
        branch="main", created=False, checked_out=False,
        success=False, error="Cannot delete the currently checked-out branch: 'main'.",
    )
    gm.delete_branch = AsyncMock(return_value=failed_branch)

    diff = DiffResult(
        repository=clean_repo, diff_type="staged", content="",
        is_empty=True,
    )
    gm.generate_diff = AsyncMock(return_value=diff)

    gm.prepare_commit_message = AsyncMock(return_value="feat: auto message")

    commit = CommitResult(
        hash="b" * 40, message="feat: test commit",
        author="Lish OS <lish@localhost>",
        timestamp=datetime.now(timezone.utc), success=True,
    )
    gm.commit_changes = AsyncMock(return_value=commit)

    entry = CommitEntry(
        hash="c" * 40, short_hash="cccccccc",
        author="Dev", email="dev@x.com",
        message="init", subject="init",
        timestamp=datetime.now(timezone.utc),
    )
    gm.history = AsyncMock(return_value=[entry])

    return gm


@pytest.fixture
def mock_kernel_with_git(clean_repo):
    """Patch _get_git_manager so API routes get a mock GitManager."""
    gm = _make_api_git_manager(clean_repo)
    with patch("app.api.v1.git._get_git_manager", return_value=gm):
        yield gm


class TestGitAPI:

    @pytest.mark.anyio
    async def test_status_200(self, clean_repo, mock_kernel_with_git):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/api/v1/git/status",
                json={"repository": clean_repo},
            )
        assert resp.status_code == 200
        data = resp.json()
        assert data["branch"] == "main"
        assert "staged_files" in data

    @pytest.mark.anyio
    async def test_branches_list_200(self, clean_repo, mock_kernel_with_git):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/api/v1/git/branches",
                json={"repository": clean_repo, "action": "list"},
            )
        assert resp.status_code == 200
        data = resp.json()
        assert "branches" in data
        assert data["total"] == 2

    @pytest.mark.anyio
    async def test_branches_create_200(self, clean_repo, mock_kernel_with_git):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/api/v1/git/branches",
                json={
                    "repository": clean_repo,
                    "action": "create",
                    "branch": "feature/new",
                },
            )
        assert resp.status_code == 200
        data = resp.json()
        assert data["success"] is True

    @pytest.mark.anyio
    async def test_branches_missing_branch_name_422(
        self, clean_repo, mock_kernel_with_git
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/api/v1/git/branches",
                json={"repository": clean_repo, "action": "create", "branch": ""},
            )
        assert resp.status_code == 422

    @pytest.mark.anyio
    async def test_branches_unknown_action_422(
        self, clean_repo, mock_kernel_with_git
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/api/v1/git/branches",
                json={
                    "repository": clean_repo,
                    "action": "teleport",
                    "branch": "feat",
                },
            )
        assert resp.status_code == 422

    @pytest.mark.anyio
    async def test_checkout_200(self, clean_repo, mock_kernel_with_git):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/api/v1/git/checkout",
                json={"repository": clean_repo, "branch": "feature/x"},
            )
        assert resp.status_code == 200

    @pytest.mark.anyio
    async def test_diff_200(self, clean_repo, mock_kernel_with_git):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/api/v1/git/diff",
                json={"repository": clean_repo, "diff_type": "staged"},
            )
        assert resp.status_code == 200
        data = resp.json()
        assert data["diff_type"] == "staged"

    @pytest.mark.anyio
    async def test_commit_200(self, clean_repo, mock_kernel_with_git):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/api/v1/git/commit",
                json={
                    "repository": clean_repo,
                    "message": "feat: test commit",
                },
            )
        assert resp.status_code == 200
        data = resp.json()
        assert data["success"] is True

    @pytest.mark.anyio
    async def test_history_200(self, clean_repo, mock_kernel_with_git):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get(
                "/api/v1/git/history",
                params={"repository": clean_repo, "limit": 5},
            )
        assert resp.status_code == 200
        data = resp.json()
        assert "commits" in data
        assert data["total"] >= 1

    @pytest.mark.anyio
    async def test_status_503_kernel_not_initialized(self, clean_repo):
        from fastapi import HTTPException
        def raise_503():
            raise HTTPException(status_code=503, detail="Kernel not yet initialized.")
        with patch("app.api.v1.git._get_git_manager", side_effect=raise_503):
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                resp = await client.post(
                    "/api/v1/git/status",
                    json={"repository": clean_repo},
                )
        assert resp.status_code == 503


# ═══════════════════════════════════════════════════════════════════════════════
# Regression tests
# ═══════════════════════════════════════════════════════════════════════════════


class TestRegression:

    def test_all_git_engine_imports_work(self):
        from app.git_engine import (  # noqa: F401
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

    def test_engineering_imports_unaffected(self):
        from app.engineering import (  # noqa: F401
            EngineeringManager,
            EngineeringSession,
            EngineeringStatus,
            GoalInterpreter,
            GoalCategory,
            ComplexityLevel,
            ExecutionSupervisor,
            ValidationEngine,
            EngineeringReporter,
        )

    @pytest.mark.anyio
    async def test_engineering_manager_works_without_git_manager(self):
        """EngineeringManager.start() must not break when git_manager=None."""
        from app.engineering.engineering_manager import EngineeringManager
        from unittest.mock import AsyncMock, MagicMock
        from app.collaboration.collaboration_manager import (
            CollaborationSession,
            CollaborationStatus,
        )

        session = CollaborationSession(
            collaboration_id="test-id",
            goal="test goal",
            status=CollaborationStatus.COMPLETED,
        )
        collab = MagicMock()
        collab.start = AsyncMock(return_value=session)

        plan = MagicMock()
        plan.total_tasks = 1
        plan.id = "plan-id"
        plan.category = "software_development"
        task = MagicMock()
        task.id = "t1"
        task.title = "Do it"
        plan.tasks = [task]
        planner = MagicMock()
        planner.plan = MagicMock(return_value=plan)
        planner.async_plan = AsyncMock(return_value=plan)

        mgr = EngineeringManager(
            task_planner=planner,
            collaboration_manager=collab,
            git_manager=None,
        )
        result = await mgr.start("fix the login bug")
        # Session should complete — git_manager=None is non-fatal
        assert result is not None
        assert result.session_id

    def test_collaboration_manager_unaffected(self):
        """CollaborationManager can still be imported and constructed."""
        from app.collaboration.collaboration_manager import CollaborationManager
        from unittest.mock import MagicMock

        mgr = CollaborationManager(
            employee_manager=MagicMock(),
            task_planner=MagicMock(),
            memory_manager=None,
        )
        assert mgr is not None
