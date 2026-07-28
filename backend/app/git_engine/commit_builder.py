"""CommitBuilder — generate commit messages and execute commits safely.

Safety guarantees
-----------------
- Refuses to commit with an empty message.
- Refuses to commit when there is nothing staged (clean index).
- Never rewrites history (no ``--amend``, no ``--force``).
- Never executes ``git push``.

Commit message generation
--------------------------
When no explicit message is provided, :meth:`generate_message` analyses
the staged diff to produce a conventional-commit-style summary.  The
generated message is deterministic and rule-based — no LLM is required.

Supported operations
--------------------
- :meth:`generate_message` — suggest a commit message from staged changes.
- :meth:`commit`           — execute ``git commit -m <message>``.
- :meth:`history`          — return recent commits from ``git log``.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from app.core.logging import get_logger
from app.git_engine.models import CommitEntry, CommitResult, GitError
from app.git_engine.repository_state import RepositoryState, _run

if TYPE_CHECKING:
    from app.git_engine.diff_generator import DiffGenerator

logger = get_logger(__name__)

# Separator used in ``git log --format`` to split fields safely
_GIT_LOG_SEP = "\x1f"  # ASCII unit separator


class CommitBuilder:
    """Builds and executes Git commits.

    Args:
        repository_state: Shared :class:`RepositoryState` for validation.
        diff_generator:   :class:`DiffGenerator` used by
                          :meth:`generate_message`.
    """

    def __init__(
        self,
        repository_state: RepositoryState,
        diff_generator: "DiffGenerator",
    ) -> None:
        self._state = repository_state
        self._diff = diff_generator

    # ── Public API ────────────────────────────────────────────────────────────

    def generate_message(self, repository: str) -> str:
        """Suggest a commit message based on staged changes.

        The generated message follows the Conventional Commits format
        (``<type>: <subject>``).  It is entirely rule-based; no AI model
        is required.

        Args:
            repository: Absolute path to the repository root.

        Returns:
            A suggested commit message string.  Falls back to a generic
            message when the diff cannot be analysed.
        """
        diff = self._diff.staged_diff(repository)
        if diff.is_empty or not diff.files_changed:
            return "chore: update repository"

        commit_type = self._infer_type(diff.files_changed, diff.content)
        subject = self._infer_subject(diff.files_changed, diff.content)
        return f"{commit_type}: {subject}"

    def commit(
        self,
        repository: str,
        message: str,
        *,
        author_name: str = "",
        author_email: str = "",
    ) -> CommitResult:
        """Execute a Git commit with the provided message.

        Args:
            repository:   Absolute path to the repository root.
            message:      Non-empty commit message.
            author_name:  Override author name (uses git config when empty).
            author_email: Override author email (uses git config when empty).

        Returns:
            :class:`CommitResult` describing the outcome.
        """
        # ── Validate repository ───────────────────────────────────────────────
        repo_err = self._state.validate(repository)
        if repo_err:
            return CommitResult(
                hash="",
                message=message,
                author="",
                timestamp=datetime.now(UTC),
                success=False,
                error=repo_err.message,
            )

        # ── Validate message ──────────────────────────────────────────────────
        clean_message = message.strip()
        if not clean_message:
            return CommitResult(
                hash="",
                message=message,
                author="",
                timestamp=datetime.now(UTC),
                success=False,
                error="Commit message cannot be empty.",
            )

        # ── Validate there is something to commit ─────────────────────────────
        status = self._state.get_status(repository)
        if not status.staged_files:
            return CommitResult(
                hash="",
                message=clean_message,
                author="",
                timestamp=datetime.now(UTC),
                success=False,
                error="Nothing staged for commit. Stage files before committing.",
            )

        # ── Build git commit args ─────────────────────────────────────────────
        args = ["git", "commit", "-m", clean_message]
        env_override: dict[str, str] | None = None

        if author_name or author_email:
            name = author_name or "Lish OS"
            email = author_email or "lish@localhost"
            args += ["--author", f"{name} <{email}>"]

        rc, _out, stderr = _run(args, cwd=repository)
        if rc != 0:
            return CommitResult(
                hash="",
                message=clean_message,
                author=self._get_author(repository, author_name, author_email),
                timestamp=datetime.now(UTC),
                success=False,
                error=stderr or "git commit failed.",
            )

        # ── Read the new commit hash ──────────────────────────────────────────
        hash_ = self._read_head_hash(repository)
        author = self._get_author(repository, author_name, author_email)

        result = CommitResult(
            hash=hash_,
            message=clean_message,
            author=author,
            timestamp=datetime.now(UTC),
            success=True,
            files_committed=list(status.staged_files),
        )

        logger.info(
            "commit created",
            repository=repository,
            short_hash=result.short_hash,
            message=clean_message[:60],
            files=len(result.files_committed),
        )
        return result

    def history(
        self,
        repository: str,
        *,
        limit: int = 20,
        branch: str = "",
    ) -> list[CommitEntry]:
        """Return recent commits from ``git log``.

        Args:
            repository: Absolute path to the repository root.
            limit:      Maximum number of commits to return (default 20).
            branch:     Branch to read history from.  Defaults to HEAD.

        Returns:
            Ordered list of :class:`CommitEntry` objects, newest first.
            Returns an empty list if the repository has no commits or on error.
        """
        err = self._state.validate(repository)
        if err:
            return []

        # Format: hash SEP short_hash SEP author SEP email SEP subject SEP timestamp
        fmt = (
            f"%H{_GIT_LOG_SEP}"
            f"%h{_GIT_LOG_SEP}"
            f"%an{_GIT_LOG_SEP}"
            f"%ae{_GIT_LOG_SEP}"
            f"%s{_GIT_LOG_SEP}"
            f"%B{_GIT_LOG_SEP}"
            f"%cI"   # ISO 8601 committer date
        )

        args = ["git", "log", f"--format={fmt}", f"-n{max(1, limit)}"]
        if branch:
            args.append(branch)

        rc, out, _err = _run(args, cwd=repository)
        if rc != 0 or not out:
            return []

        entries: list[CommitEntry] = []
        # Each commit record is delimited by a blank line (because %B may contain
        # newlines).  We split on the last SEP in each group.
        for block in out.split(f"{_GIT_LOG_SEP}\n\n"):
            block = block.strip()
            if not block:
                continue
            parts = block.split(_GIT_LOG_SEP, 6)
            if len(parts) < 5:
                continue
            try:
                hash_ = parts[0].strip()
                short_hash = parts[1].strip()
                author = parts[2].strip()
                email = parts[3].strip()
                subject = parts[4].strip()
                body = parts[5].strip() if len(parts) > 5 else subject
                ts_raw = parts[6].strip() if len(parts) > 6 else ""
                timestamp = self._parse_iso(ts_raw)
                entries.append(
                    CommitEntry(
                        hash=hash_,
                        short_hash=short_hash,
                        author=author,
                        email=email,
                        message=body or subject,
                        subject=subject,
                        timestamp=timestamp,
                    )
                )
            except Exception:
                continue

        return entries

    # ── Private helpers ───────────────────────────────────────────────────────

    def _read_head_hash(self, repository: str) -> str:
        rc, out, _err = _run(["git", "rev-parse", "HEAD"], cwd=repository)
        return out if rc == 0 else ""

    def _get_author(
        self, repository: str, name: str, email: str
    ) -> str:
        if name and email:
            return f"{name} <{email}>"
        rc_n, out_n, _ = _run(
            ["git", "config", "user.name"], cwd=repository
        )
        rc_e, out_e, _ = _run(
            ["git", "config", "user.email"], cwd=repository
        )
        cfg_name = out_n if rc_n == 0 else (name or "Lish OS")
        cfg_email = out_e if rc_e == 0 else (email or "lish@localhost")
        return f"{cfg_name} <{cfg_email}>"

    @staticmethod
    def _infer_type(files: list[str], diff_content: str) -> str:
        """Guess a Conventional Commits type from the changed files."""
        lower = [f.lower() for f in files]
        combined = " ".join(lower) + diff_content.lower()

        if any("test" in f or "spec" in f for f in lower):
            return "test"
        if any(
            f.endswith((".md", ".rst", ".txt", "readme"))
            or "doc" in f
            for f in lower
        ):
            return "docs"
        if any(kw in combined for kw in ("fix", "bug", "error")):
            return "fix"
        if any(kw in combined for kw in ("refactor", "cleanup", "clean")):
            return "refactor"
        if any(kw in combined for kw in ("perf", "optim", "speed")):
            return "perf"
        if any("ci" in f or "workflow" in f or ".github" in f for f in lower):
            return "ci"
        if any(
            "config" in f
            or "setting" in f
            or ".env" in f
            or "docker" in f
            or "require" in f
            for f in lower
        ):
            return "chore"
        return "feat"

    @staticmethod
    def _infer_subject(files: list[str], diff_content: str) -> str:
        """Build a short subject line from the changed files."""
        if not files:
            return "update repository"
        if len(files) == 1:
            name = files[0].split("/")[-1]
            # Strip common extensions for readability
            for ext in (".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs"):
                if name.endswith(ext):
                    name = name[: -len(ext)]
            return f"update {name}"
        # Multiple files — name the common directory prefix
        dirs = [f.rsplit("/", 1)[0] if "/" in f else "" for f in files]
        common = dirs[0]
        for d in dirs[1:]:
            while common and not d.startswith(common):
                common = common.rsplit("/", 1)[0] if "/" in common else ""
        if common:
            return f"update {common}"
        return f"update {len(files)} files"

    @staticmethod
    def _parse_iso(ts: str) -> datetime:
        """Parse an ISO 8601 timestamp; fallback to UTC now on error."""
        try:
            return datetime.fromisoformat(ts).astimezone(UTC)
        except (ValueError, TypeError):
            return datetime.now(UTC)
