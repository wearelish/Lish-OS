"""Review Engine exceptions — Sprint 20.

All Review-Engine-specific errors are rooted at :class:`ReviewEngineError`
so callers can catch the whole family with a single ``except`` clause.

Hierarchy::

    ReviewEngineError                   ← base
    ├── ReviewNotFoundError             ← PR number not found / inaccessible
    ├── ReviewDataError                 ← malformed or missing review data
    ├── CIDataError                     ← CI results unavailable or malformed
    │   └── CITimeoutError              ← CI check timed out before completion
    ├── ReviewAnalysisError             ← analysis pipeline failed mid-run
    └── ReviewEngineUnavailableError    ← engine dependency not initialised

Design notes
------------
- Every exception carries a ``detail`` field for low-level context
  (raw API body, subprocess output) that callers can surface in logs.
- All exceptions are serialisable via :meth:`to_dict` for structured
  logging and API error responses.
- The Review Engine is **read-only**.  No exception in this hierarchy
  may be raised by a write operation, because no write operations exist.
"""

from __future__ import annotations

from typing import Any


class ReviewEngineError(Exception):
    """Base exception for all Review Engine failures.

    Args:
        message: Human-readable description of the failure.
        detail:  Optional low-level detail (API body, raw log excerpt).
        code:    Application-level error code string.
    """

    code: str = "REVIEW_ENGINE_ERROR"

    def __init__(
        self,
        message: str,
        *,
        detail: str = "",
        code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail
        if code is not None:
            self.code = code

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "error": self.__class__.__name__,
            "code": self.code,
            "message": self.message,
            "detail": self.detail,
        }

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"{self.__class__.__name__}("
            f"code={self.code!r}, message={self.message!r})"
        )


# ── Not found ─────────────────────────────────────────────────────────────────


class ReviewNotFoundError(ReviewEngineError):
    """Raised when the requested pull request cannot be found or accessed.

    Args:
        pr_number:  The PR number that was not found.
        owner:      Repository owner (optional context).
        repository: Repository name (optional context).
    """

    code = "REVIEW_NOT_FOUND"

    def __init__(
        self,
        message: str,
        *,
        pr_number: int = 0,
        owner: str = "",
        repository: str = "",
        detail: str = "",
        code: str | None = None,
    ) -> None:
        super().__init__(message, detail=detail, code=code)
        self.pr_number = pr_number
        self.owner = owner
        self.repository = repository

    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        d.update(
            {
                "pr_number": self.pr_number,
                "owner": self.owner,
                "repository": self.repository,
            }
        )
        return d


# ── Data errors ───────────────────────────────────────────────────────────────


class ReviewDataError(ReviewEngineError):
    """Raised when review data is missing, malformed, or unparseable.

    This covers cases such as an empty response from the GitHub reviews
    endpoint, or unexpected JSON structure.
    """

    code = "REVIEW_DATA_ERROR"


class CIDataError(ReviewEngineError):
    """Raised when CI result data is unavailable or malformed.

    Args:
        run_id: GitHub Actions workflow run ID (0 if unknown).
    """

    code = "CI_DATA_ERROR"

    def __init__(
        self,
        message: str,
        *,
        run_id: int = 0,
        detail: str = "",
        code: str | None = None,
    ) -> None:
        super().__init__(message, detail=detail, code=code)
        self.run_id = run_id

    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        d["run_id"] = self.run_id
        return d


class CITimeoutError(CIDataError):
    """Raised when CI checks have not completed within the expected window.

    Args:
        elapsed_seconds: Seconds elapsed while waiting for CI to complete.
    """

    code = "CI_TIMEOUT"

    def __init__(
        self,
        message: str,
        *,
        run_id: int = 0,
        elapsed_seconds: float = 0.0,
        detail: str = "",
        code: str | None = None,
    ) -> None:
        super().__init__(message, run_id=run_id, detail=detail, code=code)
        self.elapsed_seconds = elapsed_seconds

    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        d["elapsed_seconds"] = self.elapsed_seconds
        return d


# ── Analysis errors ───────────────────────────────────────────────────────────


class ReviewAnalysisError(ReviewEngineError):
    """Raised when the analysis pipeline fails during processing.

    This covers failures in the CI analyser, review parser, recommendation
    engine, or report builder that are not covered by more specific
    exception types.

    Args:
        stage: The pipeline stage that failed (e.g. ``"ci_analysis"``).
    """

    code = "REVIEW_ANALYSIS_ERROR"

    def __init__(
        self,
        message: str,
        *,
        stage: str = "",
        detail: str = "",
        code: str | None = None,
    ) -> None:
        super().__init__(message, detail=detail, code=code)
        self.stage = stage

    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        d["stage"] = self.stage
        return d


# ── Availability errors ───────────────────────────────────────────────────────


class ReviewEngineUnavailableError(ReviewEngineError):
    """Raised when a required engine dependency is not yet initialised.

    Examples:
    - GitHubManager not wired into the Kernel.
    - ReviewManager accessed before the Kernel has started.
    """

    code = "REVIEW_ENGINE_UNAVAILABLE"
