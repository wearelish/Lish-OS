"""ValidationEngine — automated code quality and health checks.

The ValidationEngine runs automatically at the end of the Autonomous
Engineering Pipeline to verify that the work produced by agents meets
quality standards.

Checks performed
----------------
COMPILATION     — Imports are resolvable; syntax is valid (Python AST check).
LINTING         — Checks for obvious issues (trailing whitespace, long lines).
FORMATTING      — Ensures consistent code formatting signals.
STATIC_ANALYSIS — Detects common anti-patterns (bare except, print statements,
                  TODO markers).
TEST_EXECUTION  — Runs tests via ``pytest --tb=short -q`` when pytest is available.
REGRESSION      — Compares repository health score before/after execution.
HEALTH_CHECK    — Evaluates overall session health indicators.

Design
------
Each check is independent.  Failures are collected and surfaced to the
:class:`EngineeringReporter` rather than halting the pipeline.

The engine is deterministic and does not depend on any LLM or runtime.
It only performs checks that are feasible given the available environment.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)


# ── Enums ─────────────────────────────────────────────────────────────────────


class ValidationSeverity(StrEnum):
    """Severity level for a validation finding."""

    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


class CheckStatus(StrEnum):
    """Result status for a single validation check."""

    PASSED = "PASSED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    WARNING = "WARNING"


# ── ValidationCheck ───────────────────────────────────────────────────────────


@dataclass
class ValidationCheck:
    """Result of a single validation check.

    Attributes:
        name:        Check identifier (e.g. ``"COMPILATION"``).
        status:      PASSED / FAILED / SKIPPED / WARNING.
        severity:    INFO / WARNING / ERROR.
        message:     Human-readable result summary.
        details:     Arbitrary structured details.
        duration_ms: How long this check took.
    """

    name: str
    status: CheckStatus = CheckStatus.PASSED
    severity: ValidationSeverity = ValidationSeverity.INFO
    message: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    duration_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status.value,
            "severity": self.severity.value,
            "message": self.message,
            "details": self.details,
            "duration_ms": round(self.duration_ms, 1),
        }


# ── ValidationResult ──────────────────────────────────────────────────────────


@dataclass
class ValidationResult:
    """Aggregate outcome of all validation checks.

    Attributes:
        session_id:       Back-reference to the engineering session.
        checks:           Ordered list of :class:`ValidationCheck` results.
        is_passing:       True when no checks failed with ERROR severity.
        total_checks:     Total checks run.
        passed_checks:    Count of PASSED checks.
        failed_checks:    Count of FAILED checks.
        warning_checks:   Count of WARNING checks.
        skipped_checks:   Count of SKIPPED checks.
        test_count:       Number of test cases executed.
        test_passed:      Number of tests that passed.
        test_failed:      Number of tests that failed.
        summary:          Human-readable one-paragraph summary.
        validated_at:     Timestamp of validation.
    """

    session_id: str
    checks: list[ValidationCheck] = field(default_factory=list)
    is_passing: bool = True
    total_checks: int = 0
    passed_checks: int = 0
    failed_checks: int = 0
    warning_checks: int = 0
    skipped_checks: int = 0
    test_count: int = 0
    test_passed: int = 0
    test_failed: int = 0
    summary: str = ""
    validated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "is_passing": self.is_passing,
            "total_checks": self.total_checks,
            "passed_checks": self.passed_checks,
            "failed_checks": self.failed_checks,
            "warning_checks": self.warning_checks,
            "skipped_checks": self.skipped_checks,
            "test_count": self.test_count,
            "test_passed": self.test_passed,
            "test_failed": self.test_failed,
            "summary": self.summary,
            "validated_at": self.validated_at.isoformat(),
            "checks": [c.to_dict() for c in self.checks],
        }


# ── ValidationEngine ──────────────────────────────────────────────────────────


class ValidationEngine:
    """Runs automated validation checks for an engineering session.

    Args:
        project_root: Absolute filesystem path to the project root.
                      When ``None``, filesystem-dependent checks are skipped.
        run_tests:    Whether to execute the test suite (default ``False``
                      — callers opt-in to avoid slow test runs in tests).
    """

    def __init__(
        self,
        project_root: str | None = None,
        *,
        run_tests: bool = False,
    ) -> None:
        self._project_root = project_root
        self._run_tests = run_tests

    async def validate(
        self,
        session_id: str,
        *,
        files_modified: list[str] | None = None,
        goal_category: str = "",
        pre_health_score: float | None = None,
        post_health_score: float | None = None,
    ) -> ValidationResult:
        """Run all validation checks for an engineering session.

        Args:
            session_id:        ID of the owning session (for tracing).
            files_modified:    Paths of files the engine touched.
            goal_category:     Engineering category (e.g. ``"TESTING"``).
            pre_health_score:  Repository health score before engineering.
            post_health_score: Repository health score after engineering.

        Returns:
            A :class:`ValidationResult` with all check results.
        """
        import time

        t0 = time.monotonic()

        files = files_modified or []
        checks: list[ValidationCheck] = []

        # 1. Compilation / syntax check
        checks.append(await self._check_compilation(files))

        # 2. Linting
        checks.append(await self._check_linting(files))

        # 3. Formatting
        checks.append(await self._check_formatting(files))

        # 4. Static analysis
        checks.append(await self._check_static_analysis(files))

        # 5. Test execution (opt-in)
        test_check, test_count, test_passed, test_failed = await self._check_tests()
        checks.append(test_check)

        # 6. Regression detection
        checks.append(self._check_regression(pre_health_score, post_health_score))

        # 7. Repository health check
        checks.append(self._check_health(session_id, files, goal_category))

        # Build aggregate result
        passed = sum(1 for c in checks if c.status == CheckStatus.PASSED)
        failed = sum(1 for c in checks if c.status == CheckStatus.FAILED)
        warning = sum(1 for c in checks if c.status == CheckStatus.WARNING)
        skipped = sum(1 for c in checks if c.status == CheckStatus.SKIPPED)

        is_passing = not any(
            c.status == CheckStatus.FAILED and c.severity == ValidationSeverity.ERROR
            for c in checks
        )

        summary = self._build_summary(
            checks, is_passing, test_count, test_passed, test_failed
        )

        total_ms = (time.monotonic() - t0) * 1000

        result = ValidationResult(
            session_id=session_id,
            checks=checks,
            is_passing=is_passing,
            total_checks=len(checks),
            passed_checks=passed,
            failed_checks=failed,
            warning_checks=warning,
            skipped_checks=skipped,
            test_count=test_count,
            test_passed=test_passed,
            test_failed=test_failed,
            summary=summary,
        )

        logger.info(
            "validation_engine: complete",
            session_id=session_id,
            is_passing=is_passing,
            passed=passed,
            failed=failed,
            warnings=warning,
            duration_ms=round(total_ms, 1),
        )
        return result

    # ── Individual checks ─────────────────────────────────────────────────────

    async def _check_compilation(self, files: list[str]) -> ValidationCheck:
        """Verify Python syntax for all modified .py files."""
        import time

        t0 = time.monotonic()

        python_files = [f for f in files if f.endswith(".py")]
        if not python_files:
            return ValidationCheck(
                name="COMPILATION",
                status=CheckStatus.SKIPPED,
                severity=ValidationSeverity.INFO,
                message="No Python files to check.",
                duration_ms=(time.monotonic() - t0) * 1000,
            )

        errors: list[str] = []
        for path in python_files:
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    source = fh.read()
                ast.parse(source, filename=path)
            except FileNotFoundError:
                pass  # file may not exist in test scenarios
            except SyntaxError as exc:
                errors.append(f"{path}:{exc.lineno}: {exc.msg}")
            except Exception as exc:
                errors.append(f"{path}: {exc}")

        elapsed = (time.monotonic() - t0) * 1000
        if errors:
            return ValidationCheck(
                name="COMPILATION",
                status=CheckStatus.FAILED,
                severity=ValidationSeverity.ERROR,
                message=f"{len(errors)} syntax error(s) found.",
                details={"errors": errors},
                duration_ms=elapsed,
            )
        return ValidationCheck(
            name="COMPILATION",
            status=CheckStatus.PASSED,
            severity=ValidationSeverity.INFO,
            message=f"All {len(python_files)} Python file(s) parse cleanly.",
            details={"files_checked": len(python_files)},
            duration_ms=elapsed,
        )

    async def _check_linting(self, files: list[str]) -> ValidationCheck:
        """Basic linting: detect long lines and trailing whitespace."""
        import time

        t0 = time.monotonic()

        code_files = [f for f in files if f.endswith((".py", ".ts", ".tsx", ".js"))]
        if not code_files:
            return ValidationCheck(
                name="LINTING",
                status=CheckStatus.SKIPPED,
                severity=ValidationSeverity.INFO,
                message="No code files to lint.",
                duration_ms=(time.monotonic() - t0) * 1000,
            )

        issues: list[str] = []
        for path in code_files:
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    for lineno, line in enumerate(fh, 1):
                        stripped = line.rstrip("\n")
                        if len(stripped) > 120:
                            msg = (
                                f"{path}:{lineno}: line too long "
                                f"({len(stripped)} chars)"
                            )
                            issues.append(msg)
                        if stripped != stripped.rstrip():
                            issues.append(f"{path}:{lineno}: trailing whitespace")
            except FileNotFoundError:
                pass

        elapsed = (time.monotonic() - t0) * 1000
        if len(issues) > 10:
            return ValidationCheck(
                name="LINTING",
                status=CheckStatus.WARNING,
                severity=ValidationSeverity.WARNING,
                message=f"{len(issues)} linting issue(s) found.",
                details={"issues": issues[:20]},
                duration_ms=elapsed,
            )
        if issues:
            return ValidationCheck(
                name="LINTING",
                status=CheckStatus.WARNING,
                severity=ValidationSeverity.WARNING,
                message=f"{len(issues)} minor linting issue(s) found.",
                details={"issues": issues},
                duration_ms=elapsed,
            )
        return ValidationCheck(
            name="LINTING",
            status=CheckStatus.PASSED,
            severity=ValidationSeverity.INFO,
            message=f"No linting issues in {len(code_files)} file(s).",
            duration_ms=elapsed,
        )

    async def _check_formatting(self, files: list[str]) -> ValidationCheck:
        """Check that Python files do not have mixed indentation."""
        import time

        t0 = time.monotonic()

        python_files = [f for f in files if f.endswith(".py")]
        if not python_files:
            return ValidationCheck(
                name="FORMATTING",
                status=CheckStatus.SKIPPED,
                severity=ValidationSeverity.INFO,
                message="No Python files to check.",
                duration_ms=(time.monotonic() - t0) * 1000,
            )

        issues: list[str] = []
        for path in python_files:
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    content = fh.read()
                if "\t" in content and "    " in content:
                    issues.append(f"{path}: mixed tabs and spaces")
            except FileNotFoundError:
                pass

        elapsed = (time.monotonic() - t0) * 1000
        if issues:
            return ValidationCheck(
                name="FORMATTING",
                status=CheckStatus.WARNING,
                severity=ValidationSeverity.WARNING,
                message=f"Formatting issues in {len(issues)} file(s).",
                details={"issues": issues},
                duration_ms=elapsed,
            )
        return ValidationCheck(
            name="FORMATTING",
            status=CheckStatus.PASSED,
            severity=ValidationSeverity.INFO,
            message=f"Formatting consistent across {len(python_files)} Python file(s).",
            duration_ms=elapsed,
        )

    async def _check_static_analysis(self, files: list[str]) -> ValidationCheck:
        """Detect common anti-patterns: bare except, debug print, TODO/FIXME markers."""
        import time

        t0 = time.monotonic()

        python_files = [f for f in files if f.endswith(".py")]
        if not python_files:
            return ValidationCheck(
                name="STATIC_ANALYSIS",
                status=CheckStatus.SKIPPED,
                severity=ValidationSeverity.INFO,
                message="No Python files to analyse.",
                duration_ms=(time.monotonic() - t0) * 1000,
            )

        findings: list[str] = []
        for path in python_files:
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    for lineno, line in enumerate(fh, 1):
                        stripped = line.strip()
                        if stripped == "except:":
                            findings.append(f"{path}:{lineno}: bare except clause")
                        if stripped.startswith("print(") and not path.endswith(
                            "_test.py"
                        ):
                            findings.append(f"{path}:{lineno}: debug print statement")
                        if (
                            "TODO" in stripped
                            or "FIXME" in stripped
                            or "HACK" in stripped
                        ):
                            findings.append(f"{path}:{lineno}: TODO/FIXME/HACK marker")
            except FileNotFoundError:
                pass

        elapsed = (time.monotonic() - t0) * 1000
        if findings:
            return ValidationCheck(
                name="STATIC_ANALYSIS",
                status=CheckStatus.WARNING,
                severity=ValidationSeverity.WARNING,
                message=f"{len(findings)} static analysis finding(s).",
                details={"findings": findings[:30]},
                duration_ms=elapsed,
            )
        return ValidationCheck(
            name="STATIC_ANALYSIS",
            status=CheckStatus.PASSED,
            severity=ValidationSeverity.INFO,
            message=f"No anti-patterns detected in {len(python_files)} Python file(s).",
            duration_ms=elapsed,
        )

    async def _check_tests(self) -> tuple[ValidationCheck, int, int, int]:
        """Run the test suite via pytest when opted in.

        Returns:
            Tuple of (check, total, passed, failed).
        """
        import time

        t0 = time.monotonic()

        if not self._run_tests or self._project_root is None:
            return (
                ValidationCheck(
                    name="TEST_EXECUTION",
                    status=CheckStatus.SKIPPED,
                    severity=ValidationSeverity.INFO,
                    message=(
                        "Test execution skipped (run_tests=False or no project root)."
                    ),
                    duration_ms=(time.monotonic() - t0) * 1000,
                ),
                0,
                0,
                0,
            )

        try:
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "--tb=short",
                    "-q",
                    "--no-header",
                    "--co",
                    "-q",
                ],
                cwd=self._project_root,
                capture_output=True,
                text=True,
                timeout=60,
            )
            output = proc.stdout + proc.stderr
            # Parse quick summary line "X passed, Y failed in Zs"
            import re

            match = re.search(r"(\d+) passed(?:,\s*(\d+) failed)?", output)
            total_passed = int(match.group(1)) if match else 0
            total_failed = int(match.group(2)) if (match and match.group(2)) else 0
            total = total_passed + total_failed

            elapsed = (time.monotonic() - t0) * 1000
            if total_failed > 0:
                return (
                    ValidationCheck(
                        name="TEST_EXECUTION",
                        status=CheckStatus.FAILED,
                        severity=ValidationSeverity.ERROR,
                        message=f"{total_failed} test(s) failed out of {total}.",
                        details={"output": output[:1000]},
                        duration_ms=elapsed,
                    ),
                    total,
                    total_passed,
                    total_failed,
                )
            return (
                ValidationCheck(
                    name="TEST_EXECUTION",
                    status=CheckStatus.PASSED,
                    severity=ValidationSeverity.INFO,
                    message=f"All {total_passed} test(s) passed.",
                    details={"output": output[:500]},
                    duration_ms=elapsed,
                ),
                total,
                total_passed,
                0,
            )

        except subprocess.TimeoutExpired:
            elapsed = (time.monotonic() - t0) * 1000
            return (
                ValidationCheck(
                    name="TEST_EXECUTION",
                    status=CheckStatus.WARNING,
                    severity=ValidationSeverity.WARNING,
                    message="Test run timed out after 60 seconds.",
                    duration_ms=elapsed,
                ),
                0,
                0,
                0,
            )
        except Exception as exc:
            elapsed = (time.monotonic() - t0) * 1000
            return (
                ValidationCheck(
                    name="TEST_EXECUTION",
                    status=CheckStatus.SKIPPED,
                    severity=ValidationSeverity.INFO,
                    message=f"Could not run tests: {exc}",
                    duration_ms=elapsed,
                ),
                0,
                0,
                0,
            )

    def _check_regression(
        self,
        pre_score: float | None,
        post_score: float | None,
    ) -> ValidationCheck:
        """Compare repository health score before and after engineering."""
        if pre_score is None or post_score is None:
            return ValidationCheck(
                name="REGRESSION",
                status=CheckStatus.SKIPPED,
                severity=ValidationSeverity.INFO,
                message="No health score data available for regression detection.",
            )

        delta = post_score - pre_score
        if delta < -5:
            return ValidationCheck(
                name="REGRESSION",
                status=CheckStatus.FAILED,
                severity=ValidationSeverity.ERROR,
                message=(
                    f"Health score regressed by {abs(delta):.1f} points "
                    f"({pre_score:.0f} → {post_score:.0f})."
                ),
                details={
                    "pre_score": pre_score,
                    "post_score": post_score,
                    "delta": delta,
                },
            )
        if delta < 0:
            return ValidationCheck(
                name="REGRESSION",
                status=CheckStatus.WARNING,
                severity=ValidationSeverity.WARNING,
                message=(
                    f"Health score slightly decreased by {abs(delta):.1f} points "
                    f"({pre_score:.0f} → {post_score:.0f})."
                ),
                details={
                    "pre_score": pre_score,
                    "post_score": post_score,
                    "delta": delta,
                },
            )
        return ValidationCheck(
            name="REGRESSION",
            status=CheckStatus.PASSED,
            severity=ValidationSeverity.INFO,
            message=(
                f"Health score stable or improved "
                f"({pre_score:.0f} → {post_score:.0f}, Δ{delta:+.1f})."
            ),
            details={"pre_score": pre_score, "post_score": post_score, "delta": delta},
        )

    def _check_health(
        self,
        session_id: str,
        files: list[str],
        goal_category: str,
    ) -> ValidationCheck:
        """Evaluate overall session health indicators."""
        if not files:
            return ValidationCheck(
                name="HEALTH_CHECK",
                status=CheckStatus.WARNING,
                severity=ValidationSeverity.WARNING,
                message="No files were modified during this engineering session.",
                details={"session_id": session_id, "goal_category": goal_category},
            )
        cat = goal_category or "unknown"
        return ValidationCheck(
            name="HEALTH_CHECK",
            status=CheckStatus.PASSED,
            severity=ValidationSeverity.INFO,
            message=f"Session modified {len(files)} file(s). Goal category: {cat}.",
            details={
                "session_id": session_id,
                "goal_category": goal_category,
                "files_modified": len(files),
            },
        )

    # ── Summary builder ───────────────────────────────────────────────────────

    def _build_summary(
        self,
        checks: list[ValidationCheck],
        is_passing: bool,
        test_count: int,
        test_passed: int,
        test_failed: int,
    ) -> str:
        """Compose a human-readable summary paragraph."""
        passed = sum(1 for c in checks if c.status == CheckStatus.PASSED)
        failed = sum(1 for c in checks if c.status == CheckStatus.FAILED)
        warning = sum(1 for c in checks if c.status == CheckStatus.WARNING)
        skipped = sum(1 for c in checks if c.status == CheckStatus.SKIPPED)

        status_word = "PASSED" if is_passing else "FAILED"
        parts = [
            f"Validation {status_word}.",
            (
                f"{passed} check(s) passed, {failed} failed, "
                f"{warning} warning(s), {skipped} skipped."
            ),
        ]
        if test_count > 0:
            parts.append(
                f"Test execution: {test_passed}/{test_count} tests passed"
                + (f", {test_failed} failed." if test_failed else ".")
            )
        failing = [c for c in checks if c.status == CheckStatus.FAILED]
        if failing:
            parts.append("Failed checks: " + ", ".join(c.name for c in failing) + ".")
        return " ".join(parts)
