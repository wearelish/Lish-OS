"""Review Engine CI analyzer — Sprint 20.

:class:`CIAnalyzer` fetches CI workflow run data for a pull request,
parses job outcomes, and classifies failures by type and severity.

Supported failure categories
-----------------------------
- **Lint failures** — detected by job names containing ``lint``, ``ruff``,
  ``flake8``, ``eslint``, ``pylint``, or ``style``.
- **Test failures** — job names containing ``test``, ``pytest``,
  ``jest``, ``vitest``, ``coverage``, or ``spec``.
- **Type-check failures** — job names containing ``mypy``, ``pyright``,
  ``tsc``, ``typecheck``, or ``type-check``.
- **Build failures** — everything else that fails in a CI workflow.
- **Security failures** — job names containing ``bandit``, ``snyk``,
  ``trivy``, ``security``, or ``audit``.

Safety contract
---------------
The CI analyzer is **read-only**.  It will never:
- Re-run CI jobs.
- Cancel CI runs.
- Modify workflow files.
- Push commits to fix CI.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from app.core.logging import get_logger
from app.review_engine.exceptions import CIDataError
from app.review_engine.models import (
    CIJob,
    CIResult,
    CIStatus,
    FailureCategory,
    FailureClassification,
    Severity,
)

if TYPE_CHECKING:
    pass

logger = get_logger(__name__)

# Maximum characters kept from a job log excerpt.
_MAX_LOG_EXCERPT = 2_000

# ── Keyword → category mapping ────────────────────────────────────────────────

_JOB_CATEGORY_PATTERNS: list[tuple[re.Pattern[str], FailureCategory]] = [
    # Security scanners — checked first (highest priority)
    (
        re.compile(
            r"bandit|snyk|trivy|security|audit|dependabot|ossf|sast",
            re.IGNORECASE,
        ),
        FailureCategory.SECURITY,
    ),
    # Linters
    (
        re.compile(
            r"lint|ruff|flake8|eslint|pylint|style|prettier|black|isort",
            re.IGNORECASE,
        ),
        FailureCategory.LINT,
    ),
    # Type checkers
    (
        re.compile(
            r"mypy|pyright|tsc|typecheck|type.check|type_check",
            re.IGNORECASE,
        ),
        FailureCategory.TYPE_CHECK,
    ),
    # Test runners
    (
        re.compile(
            r"test|pytest|jest|vitest|coverage|spec|unittest|mocha|cypress",
            re.IGNORECASE,
        ),
        FailureCategory.TEST,
    ),
    # Performance benchmarks
    (
        re.compile(r"bench|benchmark|perf|performance", re.IGNORECASE),
        FailureCategory.PERFORMANCE,
    ),
]

# ── Severity rules ────────────────────────────────────────────────────────────

_SEVERITY_MAP: dict[FailureCategory, Severity] = {
    FailureCategory.SECURITY: Severity.CRITICAL,
    FailureCategory.TEST: Severity.HIGH,
    FailureCategory.TYPE_CHECK: Severity.HIGH,
    FailureCategory.LINT: Severity.MEDIUM,
    FailureCategory.BUILD: Severity.HIGH,
    FailureCategory.PERFORMANCE: Severity.LOW,
    FailureCategory.COVERAGE: Severity.MEDIUM,
    FailureCategory.OTHER: Severity.MEDIUM,
}

# Regex patterns that upgrade severity within a log excerpt.
_CRITICAL_LOG_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"CVE-\d{4}-\d+", re.IGNORECASE),
    re.compile(r"critical\s+vuln", re.IGNORECASE),
    re.compile(r"secret\s+detect", re.IGNORECASE),
    re.compile(r"hardcoded.{0,20}(password|token|key|secret)", re.IGNORECASE),
]

# Patterns that suggest a warning rather than a failure.
_WARNING_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"deprecat(ed|ion)", re.IGNORECASE),
    re.compile(r"warning[:\s]", re.IGNORECASE),
    re.compile(r"W\d{3,4}:", re.IGNORECASE),  # e.g. W0611:
]

# Lint rule extraction — e.g. "E501 line too long" or "ruff: ANN001"
_LINT_RULE_RE = re.compile(
    r"(?:^|\s)([A-Z]\d{3,4}|[A-Z]+\d{3,4}(?:\s+[A-Za-z])?)",
    re.MULTILINE,
)

# File path extraction from log output (common format: "path/to/file.py:42:")
_FILE_LINE_RE = re.compile(
    r"(?P<path>[^\s]+\.[a-zA-Z0-9]+):(?P<line>\d+)(?::\d+)?[:\s]"
)


class CIAnalyzer:
    """Fetches and analyses CI results for a pull request.

    This component is **stateless**: every method accepts all required
    context as arguments and returns new result objects.  It never caches
    state between calls.

    Args:
        github_client: Authenticated :class:`~app.github_engine.github_client.GitHubClient`
                       instance used for read-only GitHub API calls.
    """

    def __init__(self, github_client: Any) -> None:
        self._client = github_client

    # ── Public API ─────────────────────────────────────────────────────────

    def fetch_ci_result(
        self,
        owner: str,
        repository: str,
        pr_number: int,
        *,
        commit_sha: str = "",
        branch: str = "",
    ) -> CIResult:
        """Fetch CI workflow runs for a pull request and return a :class:`CIResult`.

        Attempts to read check-runs from the GitHub Checks API.  Falls back
        to commit status when checks are unavailable.

        Args:
            owner:      Repository owner.
            repository: Repository name.
            pr_number:  Pull request number (used for logging).
            commit_sha: Head commit SHA.  When supplied the checks API is
                        queried against this specific commit.
            branch:     Branch name (for logging context).

        Returns:
            :class:`CIResult` — never raises; errors are recorded in
            ``CIResult.error``.
        """
        logger.info(
            "ci_analyzer.fetch_ci_result",
            owner=owner,
            repository=repository,
            pr_number=pr_number,
            commit_sha=commit_sha[:12] if commit_sha else "",
        )

        if not commit_sha:
            return CIResult(
                status=CIStatus.UNKNOWN,
                branch=branch,
                error="No commit SHA provided; cannot query CI checks.",
            )

        try:
            raw = self._client._request(
                "GET",
                f"/repos/{owner}/{repository}/commits/{commit_sha}/check-runs",
            )
        except Exception as exc:
            logger.warning(
                "ci_analyzer.fetch_ci_result failed",
                error=str(exc),
            )
            return CIResult(
                status=CIStatus.UNKNOWN,
                commit_sha=commit_sha,
                branch=branch,
                error=str(exc),
            )

        return self._parse_check_runs(raw, commit_sha=commit_sha, branch=branch)

    def classify_failures(
        self,
        ci_result: CIResult,
    ) -> list[FailureClassification]:
        """Classify all failed jobs in a :class:`CIResult`.

        Returns one :class:`FailureClassification` per failed job, plus
        additional classifications for individual failed steps.

        Args:
            ci_result: A previously fetched :class:`CIResult`.

        Returns:
            List of :class:`FailureClassification` objects (may be empty).
        """
        classifications: list[FailureClassification] = []

        for job in ci_result.failed_jobs:
            category = self._categorise_job(job.name)
            severity = self._compute_severity(category, job.log_excerpt)
            rule = self._extract_rule(job.log_excerpt)
            file_path, line = self._extract_file_line(job.log_excerpt)

            classifications.append(
                FailureClassification(
                    category=category,
                    severity=severity,
                    source=job.name,
                    message=self._build_message(job),
                    file_path=file_path,
                    line=line,
                    rule=rule,
                    raw_output=job.log_excerpt[:_MAX_LOG_EXCERPT],
                )
            )

            # Additional per-step classifications
            for step_name in job.failed_steps:
                step_category = self._categorise_job(step_name)
                if step_category != category:
                    classifications.append(
                        FailureClassification(
                            category=step_category,
                            severity=self._compute_severity(
                                step_category, step_name
                            ),
                            source=f"{job.name} / {step_name}",
                            message=f"Step '{step_name}' failed in job '{job.name}'.",
                            file_path="",
                            line=0,
                        )
                    )

        # Sort: CRITICAL first, then HIGH, MEDIUM, LOW, INFO
        _order = [s.value for s in Severity]
        classifications.sort(key=lambda c: _order.index(c.severity.value))
        return classifications

    def parse_lint_failures(self, log_output: str, source: str = "") -> list[FailureClassification]:
        """Parse lint failure output into :class:`FailureClassification` objects.

        Recognises common lint output formats:
        - ``path/to/file.py:42:8: E501 line too long``
        - ``ruff: ANN001 Missing type annotation``
        - ``flake8 path/to/file.py:10: W0401``

        Args:
            log_output: Raw log output from a lint job.
            source:     Job name for attribution.

        Returns:
            List of :class:`FailureClassification` with category=LINT.
        """
        results: list[FailureClassification] = []
        for line in log_output.splitlines():
            line = line.strip()
            if not line:
                continue

            # Extract file:line references
            m = _FILE_LINE_RE.search(line)
            file_path = m.group("path") if m else ""
            line_no = int(m.group("line")) if m else 0

            # Extract rule ID
            rule_m = _LINT_RULE_RE.search(line)
            rule = rule_m.group(1).strip() if rule_m else ""

            # Check for warnings vs errors
            is_warning = any(p.search(line) for p in _WARNING_PATTERNS)
            severity = Severity.LOW if is_warning else Severity.MEDIUM

            if file_path or rule:
                results.append(
                    FailureClassification(
                        category=FailureCategory.LINT,
                        severity=severity,
                        source=source,
                        message=line[:200],
                        file_path=file_path,
                        line=line_no,
                        rule=rule,
                        raw_output=line,
                    )
                )

        return results

    def parse_test_failures(self, log_output: str, source: str = "") -> list[FailureClassification]:
        """Parse test runner output into :class:`FailureClassification` objects.

        Recognises pytest / jest / vitest / unittest output patterns.

        Args:
            log_output: Raw log output from a test job.
            source:     Job name for attribution.

        Returns:
            List of :class:`FailureClassification` with category=TEST.
        """
        results: list[FailureClassification] = []
        # Pytest FAILED lines: "FAILED tests/test_foo.py::test_bar - AssertionError"
        pytest_re = re.compile(r"^FAILED\s+(?P<path>[^\s:]+)(?:::(?P<test>\S+))?", re.MULTILINE)
        for m in pytest_re.finditer(log_output):
            results.append(
                FailureClassification(
                    category=FailureCategory.TEST,
                    severity=Severity.HIGH,
                    source=source,
                    message=f"Test failed: {m.group(0).strip()[:200]}",
                    file_path=m.group("path"),
                    rule=m.group("test") or "",
                    raw_output=m.group(0),
                )
            )

        # Jest / vitest: "✕ test name" or "× test name" or "FAIL path/to/test"
        jest_re = re.compile(r"^(?:✕|×|✗|FAIL)\s+(?P<test>.+)$", re.MULTILINE)
        for m in jest_re.finditer(log_output):
            results.append(
                FailureClassification(
                    category=FailureCategory.TEST,
                    severity=Severity.HIGH,
                    source=source,
                    message=f"Test failed: {m.group('test').strip()[:200]}",
                    raw_output=m.group(0),
                )
            )

        # Generic "X failed" summary
        if not results:
            summary_re = re.compile(r"(\d+)\s+failed", re.IGNORECASE)
            sm = summary_re.search(log_output)
            if sm:
                results.append(
                    FailureClassification(
                        category=FailureCategory.TEST,
                        severity=Severity.HIGH,
                        source=source,
                        message=f"{sm.group(1)} test(s) failed.",
                        raw_output=sm.group(0),
                    )
                )

        return results

    def parse_type_check_failures(self, log_output: str, source: str = "") -> list[FailureClassification]:
        """Parse type-checker output into :class:`FailureClassification` objects.

        Recognises mypy and pyright output patterns.

        Args:
            log_output: Raw log output from a type-check job.
            source:     Job name for attribution.

        Returns:
            List of :class:`FailureClassification` with category=TYPE_CHECK.
        """
        results: list[FailureClassification] = []

        # mypy: "path/to/file.py:42: error: Some message  [error-code]"
        mypy_re = re.compile(
            r"^(?P<path>[^\s]+\.py):(?P<line>\d+):\s+(?P<lvl>error|warning|note):\s+(?P<msg>.+?)(?:\s+\[(?P<code>[^\]]+)\])?\s*$",
            re.MULTILINE,
        )
        for m in mypy_re.finditer(log_output):
            lvl = m.group("lvl")
            severity = (
                Severity.HIGH if lvl == "error"
                else Severity.LOW if lvl == "note"
                else Severity.MEDIUM
            )
            results.append(
                FailureClassification(
                    category=FailureCategory.TYPE_CHECK,
                    severity=severity,
                    source=source,
                    message=m.group("msg").strip()[:200],
                    file_path=m.group("path"),
                    line=int(m.group("line")),
                    rule=m.group("code") or "",
                    raw_output=m.group(0),
                )
            )

        # pyright: "  /path/file.py:5:10 - error: message (reportXxx)"
        if not results:
            pyright_re = re.compile(
                r"(?P<path>[^\s]+\.[a-zA-Z]+):(?P<line>\d+):\d+\s+-\s+(?P<lvl>error|warning|information):\s+(?P<msg>.+?)(?:\s+\((?P<code>\w+)\))?\s*$",
                re.MULTILINE,
            )
            for m in pyright_re.finditer(log_output):
                lvl = m.group("lvl")
                severity = (
                    Severity.HIGH if lvl == "error" else Severity.MEDIUM
                )
                results.append(
                    FailureClassification(
                        category=FailureCategory.TYPE_CHECK,
                        severity=severity,
                        source=source,
                        message=m.group("msg").strip()[:200],
                        file_path=m.group("path"),
                        line=int(m.group("line")),
                        rule=m.group("code") or "",
                        raw_output=m.group(0),
                    )
                )

        return results

    # ── Internal helpers ───────────────────────────────────────────────────

    def _parse_check_runs(
        self,
        raw: Any,
        *,
        commit_sha: str = "",
        branch: str = "",
    ) -> CIResult:
        """Parse a GitHub check-runs API response into a :class:`CIResult`."""
        check_runs: list[dict[str, Any]] = []

        if isinstance(raw, dict):
            check_runs = raw.get("check_runs", [])
        elif isinstance(raw, list):
            check_runs = raw

        if not check_runs:
            return CIResult(
                status=CIStatus.PENDING,
                commit_sha=commit_sha,
                branch=branch,
            )

        jobs: list[CIJob] = []
        failed_jobs: list[CIJob] = []
        warnings: list[str] = []
        total_duration = 0.0

        for run in check_runs:
            job = self._parse_single_check_run(run)
            jobs.append(job)
            if job.is_failed:
                failed_jobs.append(job)
            total_duration += job.duration_ms

        # Determine overall status
        conclusions = {j.conclusion for j in jobs}
        if "failure" in conclusions or "timed_out" in conclusions:
            overall = CIStatus.FAILURE
        elif all(j.conclusion in ("success", "skipped", "neutral") for j in jobs):
            overall = CIStatus.SUCCESS
        elif any(j.status in ("queued", "in_progress") for j in jobs):
            overall = CIStatus.PENDING
        elif "cancelled" in conclusions:
            overall = CIStatus.CANCELLED
        else:
            overall = CIStatus.UNKNOWN

        # Collect warnings from job names
        for job in jobs:
            if job.conclusion == "skipped":
                warnings.append(f"Job '{job.name}' was skipped.")
            elif job.conclusion == "neutral":
                warnings.append(f"Job '{job.name}' returned a neutral result.")

        passing_jobs = sum(
            1 for j in jobs if j.conclusion in ("success", "neutral")
        )

        return CIResult(
            status=overall,
            failed_jobs=failed_jobs,
            warnings=warnings,
            duration_ms=total_duration,
            total_jobs=len(jobs),
            passing_jobs=passing_jobs,
            commit_sha=commit_sha,
            branch=branch,
        )

    @staticmethod
    def _parse_single_check_run(run: dict[str, Any]) -> CIJob:
        """Convert a raw check-run dict into a :class:`CIJob`."""
        from datetime import datetime

        name = run.get("name", "unknown")
        check_status = run.get("status", "")
        conclusion = run.get("conclusion") or ""

        started_at: datetime | None = None
        completed_at: datetime | None = None
        duration_ms = 0.0

        raw_started = run.get("started_at")
        raw_completed = run.get("completed_at")

        try:
            if raw_started:
                started_at = datetime.fromisoformat(
                    raw_started.replace("Z", "+00:00")
                )
            if raw_completed:
                completed_at = datetime.fromisoformat(
                    raw_completed.replace("Z", "+00:00")
                )
            if started_at and completed_at:
                duration_ms = (
                    (completed_at - started_at).total_seconds() * 1000
                )
        except (ValueError, TypeError):
            pass

        output = run.get("output") or {}
        log_excerpt = (output.get("text") or output.get("summary") or "")[:_MAX_LOG_EXCERPT]
        url = run.get("html_url") or run.get("details_url") or ""

        return CIJob(
            name=name,
            status=check_status,
            conclusion=conclusion,
            started_at=started_at,
            completed_at=completed_at,
            duration_ms=duration_ms,
            url=url,
            log_excerpt=log_excerpt,
        )

    @staticmethod
    def _categorise_job(name: str) -> FailureCategory:
        """Map a job name to the most appropriate :class:`FailureCategory`."""
        for pattern, category in _JOB_CATEGORY_PATTERNS:
            if pattern.search(name):
                return category
        return FailureCategory.BUILD

    @staticmethod
    def _compute_severity(category: FailureCategory, log_excerpt: str) -> Severity:
        """Derive failure severity from category and optional log content."""
        base = _SEVERITY_MAP.get(category, Severity.MEDIUM)

        # Upgrade to CRITICAL when dangerous patterns appear in logs
        if any(p.search(log_excerpt) for p in _CRITICAL_LOG_PATTERNS):
            return Severity.CRITICAL

        return base

    @staticmethod
    def _extract_rule(log_excerpt: str) -> str:
        """Extract the first lint/type rule ID found in a log excerpt."""
        m = _LINT_RULE_RE.search(log_excerpt)
        return m.group(1).strip() if m else ""

    @staticmethod
    def _extract_file_line(log_excerpt: str) -> tuple[str, int]:
        """Extract the first ``file:line`` reference from a log excerpt."""
        m = _FILE_LINE_RE.search(log_excerpt)
        if m:
            return m.group("path"), int(m.group("line"))
        return "", 0

    @staticmethod
    def _build_message(job: CIJob) -> str:
        """Build a human-readable failure message for a job."""
        if job.failed_steps:
            steps = ", ".join(f"'{s}'" for s in job.failed_steps[:3])
            suffix = (
                f" (and {len(job.failed_steps) - 3} more)"
                if len(job.failed_steps) > 3
                else ""
            )
            return f"Job '{job.name}' failed at step(s): {steps}{suffix}."
        return f"Job '{job.name}' failed (conclusion: {job.conclusion or 'unknown'})."
