"""EngineeringReporter — generates the final engineering report.

The EngineeringReporter is the last stage of the Autonomous Engineering
Pipeline.  It receives the fully populated :class:`EngineeringSession` and
produces a structured :class:`EngineeringReport` containing:

- Goal and execution summary
- Execution plan steps
- Workers and their outputs
- Files modified
- Validation results
- Tests executed
- Warnings and risks
- Strategic recommendations
- Chronological execution timeline
- Final status with pass/fail determination
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from app.core.logging import get_logger

if TYPE_CHECKING:
    from app.engineering.engineering_session import EngineeringSession

logger = get_logger(__name__)


# ── EngineeringReport ─────────────────────────────────────────────────────────


@dataclass
class EngineeringReport:
    """Final report for an autonomous engineering session.

    Attributes:
        session_id:          Back-reference to the engineering session.
        goal:                The original goal string.
        final_status:        PASSED / FAILED / PARTIAL.
        execution_summary:   One-paragraph narrative of what happened.
        plan_steps:          Ordered list of plan step summaries.
        workers_used:        Summary of each worker and their contribution.
        files_modified:      Paths of all files the engine touched.
        validation_summary:  Summary from the ValidationEngine.
        tests_executed:      Names/IDs of tests run.
        test_passed:         Number of passing tests.
        test_failed:         Number of failing tests.
        warnings:            Non-fatal warning messages.
        risks:               Potential risks identified.
        recommendations:     Strategic recommendations for follow-up.
        timeline:            Chronological execution timeline.
        wall_duration_ms:    Total wall-clock time.
        generated_at:        When this report was generated.
        metadata:            Arbitrary extra fields.
    """

    session_id: str
    goal: str
    final_status: str
    execution_summary: str
    plan_steps: list[dict[str, Any]] = field(default_factory=list)
    workers_used: list[dict[str, Any]] = field(default_factory=list)
    files_modified: list[str] = field(default_factory=list)
    validation_summary: str = ""
    tests_executed: list[str] = field(default_factory=list)
    test_passed: int = 0
    test_failed: int = 0
    warnings: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    recommendations: list[str] = field(default_factory=list)
    timeline: list[dict[str, Any]] = field(default_factory=list)
    wall_duration_ms: float = 0.0
    generated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "goal": self.goal,
            "final_status": self.final_status,
            "execution_summary": self.execution_summary,
            "plan_steps": self.plan_steps,
            "workers_used": self.workers_used,
            "files_modified": self.files_modified,
            "validation_summary": self.validation_summary,
            "tests_executed": self.tests_executed,
            "test_passed": self.test_passed,
            "test_failed": self.test_failed,
            "warnings": self.warnings,
            "risks": self.risks,
            "recommendations": self.recommendations,
            "timeline": self.timeline,
            "wall_duration_ms": round(self.wall_duration_ms, 1),
            "generated_at": self.generated_at.isoformat(),
            "metadata": self.metadata,
        }


# ── EngineeringReporter ───────────────────────────────────────────────────────


class EngineeringReporter:
    """Generates a structured :class:`EngineeringReport` from a finished session.

    Stateless — each call to :meth:`generate` is independent.
    """

    def generate(self, session: EngineeringSession) -> EngineeringReport:
        """Produce a final report for the engineering session.

        Args:
            session: A fully (or partially) completed :class:`EngineeringSession`.

        Returns:
            A :class:`EngineeringReport` with all sections populated.
        """
        # ── Determine final status ────────────────────────────────────────────
        final_status = self._determine_status(session)

        # ── Execution summary ─────────────────────────────────────────────────
        execution_summary = self._build_execution_summary(session, final_status)

        # ── Plan steps ────────────────────────────────────────────────────────
        plan_steps = self._extract_plan_steps(session)

        # ── Workers ───────────────────────────────────────────────────────────
        workers_used = self._extract_workers(session)

        # ── Validation ───────────────────────────────────────────────────────
        validation_summary = ""
        test_passed = 0
        test_failed = 0
        tests_executed: list[str] = list(session.tests_executed)
        if session.validation_result:
            vr = session.validation_result
            validation_summary = vr.summary
            test_passed = vr.test_passed
            test_failed = vr.test_failed

        # ── Warnings ─────────────────────────────────────────────────────────
        warnings = self._collect_warnings(session)

        # ── Risks ─────────────────────────────────────────────────────────────
        risks = self._assess_risks(session)

        # ── Recommendations ───────────────────────────────────────────────────
        recommendations = self._build_recommendations(session, final_status)

        report = EngineeringReport(
            session_id=session.session_id,
            goal=session.goal,
            final_status=final_status,
            execution_summary=execution_summary,
            plan_steps=plan_steps,
            workers_used=workers_used,
            files_modified=list(session.files_modified),
            validation_summary=validation_summary,
            tests_executed=tests_executed,
            test_passed=test_passed,
            test_failed=test_failed,
            warnings=warnings,
            risks=risks,
            recommendations=recommendations,
            timeline=list(session.timeline),
            wall_duration_ms=session.wall_duration_ms,
            metadata={
                "category": session.interpretation.category.value
                if session.interpretation
                else "",
                "complexity": session.interpretation.complexity.value
                if session.interpretation
                else "",
                "total_stages": len(session.stages),
                "total_retries": session.retries,
            },
        )

        logger.info(
            "engineering_reporter: report generated",
            session_id=session.session_id,
            final_status=final_status,
            workers=len(workers_used),
            files=len(session.files_modified),
            warnings=len(warnings),
            risks=len(risks),
        )
        return report

    # ── Private helpers ───────────────────────────────────────────────────────

    def _determine_status(self, session: EngineeringSession) -> str:
        """Determine PASSED / FAILED / PARTIAL based on session state."""
        from app.engineering.engineering_session import EngineeringStatus

        if session.status == EngineeringStatus.FAILED:
            return "FAILED"
        if session.status != EngineeringStatus.COMPLETED:
            return "PARTIAL"

        # Check validation
        if session.validation_result and not session.validation_result.is_passing:
            return "PARTIAL"

        # Check failed tasks
        if session.failed_tasks:
            completed = len(session.completed_tasks)
            failed = len(session.failed_tasks)
            if failed > completed:
                return "FAILED"
            return "PARTIAL"

        return "PASSED"

    def _build_execution_summary(
        self, session: EngineeringSession, final_status: str
    ) -> str:
        """Compose a narrative execution summary paragraph."""
        duration_s = session.wall_duration_ms / 1000
        category = (
            session.interpretation.category.value
            if session.interpretation
            else "unknown"
        )
        complexity = (
            session.interpretation.complexity.value
            if session.interpretation
            else "unknown"
        )
        completed = len(session.completed_tasks)
        failed = len(session.failed_tasks)
        files = len(session.files_modified)
        stages = len(session.stages)

        parts = [
            f"Engineering session '{session.session_id[:8]}' for goal: "
            f'"{session.goal[:120]}".',
            f"Category: {category}. Complexity: {complexity}.",
            f"Completed {stages} pipeline stage(s) in {duration_s:.1f}s.",
        ]

        if completed > 0 or failed > 0:
            parts.append(
                f"Tasks: {completed} completed, {failed} failed"
                + (
                    f" (with {session.retries} retry attempt(s))"
                    if session.retries
                    else ""
                )
                + "."
            )

        if files:
            parts.append(f"Modified {files} file(s).")

        if session.validation_result:
            vr = session.validation_result
            verdict = "passed" if vr.is_passing else "did not pass"
            parts.append(
                f"Validation {verdict} "
                f"({vr.passed_checks}/{vr.total_checks} checks passing)."
            )

        parts.append(f"Final status: {final_status}.")

        if session.error:
            parts.append(f"Error: {session.error}")

        return " ".join(parts)

    def _extract_plan_steps(self, session: EngineeringSession) -> list[dict[str, Any]]:
        """Extract plan steps from the stage records."""
        steps = []
        for i, stage_record in enumerate(session.stages):
            steps.append(
                {
                    "index": i + 1,
                    "stage": stage_record.stage.value,
                    "success": stage_record.success,
                    "summary": stage_record.summary,
                    "duration_ms": round(stage_record.duration_ms, 1),
                    "error": stage_record.error,
                }
            )
        return steps

    def _extract_workers(self, session: EngineeringSession) -> list[dict[str, Any]]:
        """Summarise worker contributions from the supervisor snapshot."""
        if not session.workers:
            return []
        return [w.to_dict() for w in session.workers.values()]

    def _collect_warnings(self, session: EngineeringSession) -> list[str]:
        """Collect all warning-level messages from the session."""
        warnings: list[str] = []

        # Validation warnings
        if session.validation_result:
            for check in session.validation_result.checks:
                from app.engineering.validation_engine import CheckStatus

                if check.status == CheckStatus.WARNING:
                    warnings.append(f"[{check.name}] {check.message}")

        # Failed tasks
        for ft in session.failed_tasks:
            title = ft.get("title", ft.get("task_id", "unknown"))
            err = ft.get("error", "no error detail")
            warnings.append(f"Task failed: {title} — {err}")

        # Retries
        if session.retries > 0:
            warnings.append(f"{session.retries} task retry attempt(s) were required.")

        return warnings

    def _assess_risks(self, session: EngineeringSession) -> list[str]:
        """Identify potential risks based on session data."""
        risks: list[str] = []

        # Validation failures
        if session.validation_result and not session.validation_result.is_passing:
            risks.append(
                "Validation did not pass — review failed checks before deploying."
            )

        # Test failures
        if session.validation_result and session.validation_result.test_failed > 0:
            n = session.validation_result.test_failed
            risks.append(f"{n} test(s) failed — regression risk.")

        # No files modified
        if not session.files_modified and session.status.name == "COMPLETED":
            risks.append(
                "No files were modified — the goal may not have been fully executed."
            )

        # High failure rate
        total = len(session.completed_tasks) + len(session.failed_tasks)
        if total > 0 and len(session.failed_tasks) / total > 0.5:
            risks.append(
                "More than half of tasks failed — "
                "consider re-running with a clearer goal."
            )

        # Validation regressions
        if session.validation_result:
            from app.engineering.validation_engine import CheckStatus

            for check in session.validation_result.checks:
                if check.name == "REGRESSION" and check.status == CheckStatus.FAILED:
                    risks.append(
                        "Repository health score regressed after engineering execution."
                    )
                    break

        return risks

    def _build_recommendations(
        self, session: EngineeringSession, final_status: str
    ) -> list[str]:
        """Generate follow-up recommendations."""
        recs: list[str] = []

        if final_status == "FAILED":
            recs.append("Review the error details and retry with a more specific goal.")

        if final_status == "PARTIAL":
            recs.append(
                "Some tasks did not complete — consider running a follow-up "
                "session for the remaining work."
            )

        # Category-specific recommendations
        category = (
            session.interpretation.category.value if session.interpretation else ""
        )
        if category == "BUG":
            recs.append("Add a regression test to prevent this bug from recurring.")
        elif category == "FEATURE":
            recs.append("Write or update integration tests to cover the new feature.")
        elif category == "SECURITY":
            recs.append(
                "Perform a security review and run a vulnerability scan "
                "after deployment."
            )
        elif category == "PERFORMANCE":
            recs.append(
                "Profile in a staging environment to confirm performance gains."
            )
        elif category == "TESTING":
            recs.append(
                "Update the CI/CD pipeline to enforce the new coverage threshold."
            )
        elif category == "DOCUMENTATION":
            recs.append(
                "Review generated documentation for accuracy before publishing."
            )
        elif category == "MAINTENANCE":
            recs.append(
                "Run the full test suite after dependency upgrades to catch breakages."
            )

        # Validation-driven recommendations
        if session.validation_result:
            from app.engineering.validation_engine import CheckStatus

            for check in session.validation_result.checks:
                if (
                    check.name == "STATIC_ANALYSIS"
                    and check.status == CheckStatus.WARNING
                ):
                    recs.append(
                        "Address static analysis findings: remove debug "
                        "prints and TODO markers."
                    )
                if check.name == "LINTING" and check.status in (
                    CheckStatus.WARNING,
                    CheckStatus.FAILED,
                ):
                    recs.append(
                        "Fix linting issues (line length, trailing whitespace) "
                        "before merging."
                    )

        # Generic
        if not recs:
            recs.append("Run the full test suite and review the diff before merging.")

        return recs
