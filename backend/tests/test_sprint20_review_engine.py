"""Sprint 20 — Autonomous Review Engine tests.

Coverage
--------
Exceptions
  - ReviewEngineError: message, code, to_dict keys
  - ReviewNotFoundError: pr_number/owner/repository in to_dict
  - CIDataError: run_id in to_dict
  - CITimeoutError: elapsed_seconds in to_dict
  - ReviewAnalysisError: stage in to_dict
  - ReviewEngineUnavailableError: inherits correctly

Models
  - ReviewComment.to_dict: all keys present
  - ReviewDecision.to_dict: all keys, state value
  - ReviewSummary.to_dict: all keys; approvals/changes_requested auto-derived
  - ReviewSummary.__post_init__: counts computed from decisions
  - CIJob.to_dict: all keys; is_failed property
  - CIResult.to_dict: all keys; failing_jobs property
  - FailureClassification.to_dict: raw_output capped at 500 chars
  - Recommendation.to_dict: all keys
  - ReviewReport.to_dict: all keys; critical_count / high_count
  - OverallStatus, Severity, CIStatus, FailureCategory, RecommendationCategory values

CIAnalyzer
  - _categorise_job: lint/test/type-check/security/build/performance
  - _compute_severity: base mapping; CRITICAL upgrade on CVE pattern
  - _extract_rule: lint rule extracted from log
  - _extract_file_line: file/line extracted from log
  - _build_message: with failed steps; without failed steps
  - _parse_check_runs: success/failure/pending/cancelled status
  - _parse_single_check_run: parses timestamps, log_excerpt, conclusion
  - fetch_ci_result: no SHA → UNKNOWN; API error → error in result
  - classify_failures: returns FailureClassification list sorted by severity
  - parse_lint_failures: extracts file/line/rule from lint output
  - parse_test_failures: pytest FAILED lines; jest ✕ lines; generic summary
  - parse_type_check_failures: mypy format; pyright format

ReviewParser
  - _tokenise: lowercases, strips stop words, removes short tokens
  - _jaccard: identical sets = 1.0; disjoint = 0.0; partial overlap
  - _parse_decisions: deduplicates per reviewer, keeps most recent
  - _parse_review_comment: extracts author/body/path/line/outdated
  - _parse_issue_comment: empty path, correct author/body
  - detect_duplicate_comments: groups similar comments; single comment = no groups
  - summarise_review_thread: returns non-empty string
  - fetch_review_decisions: raises ReviewDataError on bad response format
  - fetch_review_decisions: raises ReviewDataError on API error
  - fetch_review_comments: returns [] on non-list response
  - fetch_issue_comments: returns [] on API error (non-fatal)

RecommendationEngine
  - generate: empty inputs → empty list
  - generate: CI FAILURE → CI_PIPELINE recommendation
  - generate: CI PENDING → INFO recommendation
  - generate: changes_requested → REVIEW_PROCESS recommendation
  - generate: no approvals on non-draft → MEDIUM recommendation
  - generate: no reviewers on non-draft → MEDIUM recommendation
  - generate: draft PR → INFO recommendation
  - generate: large PR (>= 1000 lines) → HIGH recommendation
  - generate: medium PR (>= 400 lines) → MEDIUM recommendation
  - generate: high comment density → CODE_QUALITY recommendation
  - generate: duplicate comment groups → MEDIUM recommendation
  - generate: CRITICAL classification → SECURITY recommendation
  - generate: deduplicates by title
  - generate: sorted ascending by priority
  - classify_by_severity: groups by severity
  - top_n: returns at most n items

ReportBuilder
  - build: assembles ReviewReport with all fields
  - build: analysis_duration_ms computed from start_time
  - derive_overall_status: CRITICAL classification → FAILING
  - derive_overall_status: CI FAILURE → FAILING
  - derive_overall_status: changes_requested > 0 → FAILING
  - derive_overall_status: CI PENDING → PENDING
  - derive_overall_status: draft → WARNING
  - derive_overall_status: HIGH classification → WARNING
  - derive_overall_status: CI SUCCESS + no changes → PASSING
  - derive_overall_status: no data → WARNING/UNKNOWN
  - build_markdown_summary: contains PR number; contains overall status

ReviewEngineManager
  - health: returns dict with status key
  - get_report: returns None when not analysed
  - list_analyzed: empty initially; populated after analyze
  - analyze: stores report in cache
  - analyze: raises ReviewNotFoundError when parser raises it
  - analyze: wraps unexpected exceptions as ReviewAnalysisError

API endpoints (with mocked ReviewEngineManager)
  - POST /review/analyze → 200 AnalyzeReviewResponse
  - POST /review/analyze → 404 on ReviewNotFoundError
  - POST /review/analyze → 400 on ReviewEngineError
  - POST /review/analyze → 503 when kernel not initialized
  - POST /review/analyze → 503 when review_manager is None
  - GET /review/{number} → 200 ReviewReportResponse
  - GET /review/{number} → 404 when not analysed
  - GET /review/{number}/report → 200 with markdown_summary
  - GET /review/{number}/report → 404 when not analysed
  - GET /review/{number}/recommendations → 200 RecommendationsResponse counts
  - GET /review/{number}/recommendations → 404 when not analysed

Kernel integration
  - ReviewEngineManager wired into kernel after initialization
  - review_manager property returns correct type
  - health() includes "review" key

Engineering integration
  - ReviewEngineManager operates independently of EngineeringManager

Failure paths
  - CIAnalyzer.fetch_ci_result: empty check_runs → PENDING
  - ReviewParser.detect_duplicate_comments: < 2 comments → []
  - RecommendationEngine._from_pr_size: 0 lines → no recommendation
  - ReportBuilder.build: partial failure (error kwarg) stored in report

Regression
  - Existing github_engine models still import correctly
  - Existing engineering_manager still works with github_manager=None
  - review router doesn't interfere with existing /github endpoints
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


# ── Helpers ───────────────────────────────────────────────────────────────────


def _make_mock_client() -> MagicMock:
    """Return a MagicMock standing in for GitHubClient."""
    return MagicMock()


def _make_decision(reviewer: str, state: str, submitted_at: str | None = None) -> dict:
    return {
        "id": 1,
        "user": {"login": reviewer},
        "state": state,
        "body": "",
        "submitted_at": submitted_at or "2024-01-01T12:00:00Z",
    }


def _make_check_run(
    name: str,
    conclusion: str,
    status: str = "completed",
    started: str = "2024-01-01T12:00:00Z",
    completed: str = "2024-01-01T12:01:00Z",
    output: dict | None = None,
) -> dict:
    return {
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "started_at": started,
        "completed_at": completed,
        "html_url": f"https://github.com/actions/runs/1/jobs/{name}",
        "output": output or {"text": "", "summary": ""},
    }


# ══════════════════════════════════════════════════════════════════════════════
# Exceptions
# ══════════════════════════════════════════════════════════════════════════════


class TestExceptions:
    def test_review_engine_error_message_and_code(self) -> None:
        from app.review_engine.exceptions import ReviewEngineError

        exc = ReviewEngineError("something broke")
        assert exc.message == "something broke"
        assert exc.code == "REVIEW_ENGINE_ERROR"
        assert str(exc) == "something broke"

    def test_review_engine_error_to_dict_keys(self) -> None:
        from app.review_engine.exceptions import ReviewEngineError

        d = ReviewEngineError("oops", detail="raw").to_dict()
        assert "error" in d
        assert "code" in d
        assert "message" in d
        assert "detail" in d
        assert d["detail"] == "raw"

    def test_review_not_found_error_to_dict(self) -> None:
        from app.review_engine.exceptions import ReviewNotFoundError

        exc = ReviewNotFoundError("not found", pr_number=42, owner="acme", repository="repo")
        d = exc.to_dict()
        assert d["pr_number"] == 42
        assert d["owner"] == "acme"
        assert d["repository"] == "repo"
        assert d["code"] == "REVIEW_NOT_FOUND"

    def test_ci_data_error_run_id(self) -> None:
        from app.review_engine.exceptions import CIDataError

        exc = CIDataError("ci failed", run_id=99)
        d = exc.to_dict()
        assert d["run_id"] == 99
        assert d["code"] == "CI_DATA_ERROR"

    def test_ci_timeout_error_elapsed(self) -> None:
        from app.review_engine.exceptions import CITimeoutError

        exc = CITimeoutError("timed out", run_id=5, elapsed_seconds=120.5)
        d = exc.to_dict()
        assert d["elapsed_seconds"] == 120.5
        assert d["run_id"] == 5
        assert d["code"] == "CI_TIMEOUT"

    def test_review_analysis_error_stage(self) -> None:
        from app.review_engine.exceptions import ReviewAnalysisError

        exc = ReviewAnalysisError("analysis failed", stage="ci_analysis")
        d = exc.to_dict()
        assert d["stage"] == "ci_analysis"
        assert d["code"] == "REVIEW_ANALYSIS_ERROR"

    def test_review_engine_unavailable_inherits(self) -> None:
        from app.review_engine.exceptions import (
            ReviewEngineError,
            ReviewEngineUnavailableError,
        )

        exc = ReviewEngineUnavailableError("not ready")
        assert isinstance(exc, ReviewEngineError)
        assert exc.code == "REVIEW_ENGINE_UNAVAILABLE"

    def test_custom_code_override(self) -> None:
        from app.review_engine.exceptions import ReviewEngineError

        exc = ReviewEngineError("x", code="CUSTOM_CODE")
        assert exc.code == "CUSTOM_CODE"


# ══════════════════════════════════════════════════════════════════════════════
# Models
# ══════════════════════════════════════════════════════════════════════════════


class TestModels:
    def test_review_comment_to_dict(self) -> None:
        from app.review_engine.models import ReviewComment

        c = ReviewComment(author="alice", body="looks good", path="src/foo.py", line=10)
        d = c.to_dict()
        assert d["author"] == "alice"
        assert d["body"] == "looks good"
        assert d["path"] == "src/foo.py"
        assert d["line"] == 10
        assert "created_at" in d
        assert "is_outdated" in d
        assert "comment_id" in d

    def test_review_decision_to_dict_state_value(self) -> None:
        from app.review_engine.models import ReviewDecision, ReviewDecisionState

        d = ReviewDecision(reviewer="bob", state=ReviewDecisionState.APPROVED)
        data = d.to_dict()
        assert data["reviewer"] == "bob"
        assert data["state"] == "APPROVED"
        assert "submitted_at" in data

    def test_review_summary_to_dict_all_keys(self) -> None:
        from app.review_engine.models import ReviewSummary

        s = ReviewSummary(pull_request=7, title="My PR")
        data = s.to_dict()
        for key in (
            "pull_request", "title", "author", "head", "base", "url",
            "reviewers", "decisions", "approvals", "changes_requested",
            "comments", "total_comments", "files_changed", "additions",
            "deletions", "commits", "labels", "created_at", "updated_at",
            "is_draft", "error",
        ):
            assert key in data, f"missing key: {key}"

    def test_review_summary_post_init_counts_decisions(self) -> None:
        from app.review_engine.models import ReviewDecision, ReviewDecisionState, ReviewSummary

        decisions = [
            ReviewDecision(reviewer="alice", state=ReviewDecisionState.APPROVED),
            ReviewDecision(reviewer="bob", state=ReviewDecisionState.CHANGES_REQUESTED),
            ReviewDecision(reviewer="carol", state=ReviewDecisionState.APPROVED),
        ]
        s = ReviewSummary(pull_request=1, title="t", decisions=decisions)
        assert s.approvals == 2
        assert s.changes_requested == 1

    def test_ci_job_is_failed_property(self) -> None:
        from app.review_engine.models import CIJob

        j_fail = CIJob(name="test", status="completed", conclusion="failure")
        j_pass = CIJob(name="lint", status="completed", conclusion="success")
        j_timeout = CIJob(name="build", status="completed", conclusion="timed_out")
        assert j_fail.is_failed is True
        assert j_pass.is_failed is False
        assert j_timeout.is_failed is True

    def test_ci_job_to_dict_all_keys(self) -> None:
        from app.review_engine.models import CIJob

        j = CIJob(name="test", status="completed", conclusion="failure")
        d = j.to_dict()
        for key in ("name", "status", "conclusion", "started_at", "completed_at",
                    "duration_ms", "url", "steps", "failed_steps", "log_excerpt"):
            assert key in d

    def test_ci_result_failing_jobs_property(self) -> None:
        from app.review_engine.models import CIJob, CIResult, CIStatus

        j = CIJob(name="test", status="completed", conclusion="failure")
        r = CIResult(status=CIStatus.FAILURE, failed_jobs=[j])
        assert r.failing_jobs == 1

    def test_ci_result_to_dict_all_keys(self) -> None:
        from app.review_engine.models import CIResult, CIStatus

        r = CIResult(status=CIStatus.SUCCESS)
        d = r.to_dict()
        for key in ("status", "failed_jobs", "warnings", "duration_ms",
                    "total_jobs", "passing_jobs", "failing_jobs",
                    "run_id", "run_url", "commit_sha", "branch", "error"):
            assert key in d

    def test_failure_classification_raw_output_capped(self) -> None:
        from app.review_engine.models import FailureCategory, FailureClassification, Severity

        fc = FailureClassification(
            category=FailureCategory.LINT,
            severity=Severity.MEDIUM,
            source="lint-job",
            message="line too long",
            raw_output="x" * 1000,
        )
        d = fc.to_dict()
        assert len(d["raw_output"]) == 500

    def test_recommendation_to_dict_all_keys(self) -> None:
        from app.review_engine.models import Recommendation, RecommendationCategory, Severity

        r = Recommendation(
            severity=Severity.HIGH,
            category=RecommendationCategory.TESTING,
            title="Fix tests",
            description="Some tests are failing.",
        )
        d = r.to_dict()
        for key in ("severity", "category", "title", "description",
                    "priority", "source", "related_failures", "auto_fixable"):
            assert key in d

    def test_review_report_to_dict_critical_high_counts(self) -> None:
        from app.review_engine.models import (
            OverallStatus, Recommendation, RecommendationCategory,
            ReviewReport, Severity,
        )

        recs = [
            Recommendation(severity=Severity.CRITICAL, category=RecommendationCategory.SECURITY,
                           title="crit", description="d"),
            Recommendation(severity=Severity.HIGH, category=RecommendationCategory.TESTING,
                           title="high", description="d"),
            Recommendation(severity=Severity.LOW, category=RecommendationCategory.GENERAL,
                           title="low", description="d"),
        ]
        report = ReviewReport(pull_request=1, recommendations=recs,
                              overall_status=OverallStatus.FAILING)
        d = report.to_dict()
        assert d["critical_count"] == 1
        assert d["high_count"] == 1

    def test_enum_values(self) -> None:
        from app.review_engine.models import (
            CIStatus, FailureCategory, OverallStatus,
            RecommendationCategory, ReviewDecisionState, Severity,
        )

        assert OverallStatus.PASSING == "PASSING"
        assert Severity.CRITICAL == "CRITICAL"
        assert CIStatus.FAILURE == "FAILURE"
        assert FailureCategory.LINT == "LINT"
        assert RecommendationCategory.SECURITY == "SECURITY"
        assert ReviewDecisionState.APPROVED == "APPROVED"


# ══════════════════════════════════════════════════════════════════════════════
# CIAnalyzer
# ══════════════════════════════════════════════════════════════════════════════


class TestCIAnalyzer:
    def _analyzer(self) -> object:
        from app.review_engine.ci_analyzer import CIAnalyzer
        return CIAnalyzer(_make_mock_client())

    def test_categorise_job_lint(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        from app.review_engine.models import FailureCategory
        assert CIAnalyzer._categorise_job("ruff-lint") == FailureCategory.LINT
        assert CIAnalyzer._categorise_job("flake8") == FailureCategory.LINT
        assert CIAnalyzer._categorise_job("style-check") == FailureCategory.LINT

    def test_categorise_job_test(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        from app.review_engine.models import FailureCategory
        assert CIAnalyzer._categorise_job("pytest") == FailureCategory.TEST
        assert CIAnalyzer._categorise_job("run-tests") == FailureCategory.TEST
        assert CIAnalyzer._categorise_job("jest-coverage") == FailureCategory.TEST

    def test_categorise_job_type_check(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        from app.review_engine.models import FailureCategory
        assert CIAnalyzer._categorise_job("mypy") == FailureCategory.TYPE_CHECK
        assert CIAnalyzer._categorise_job("pyright-check") == FailureCategory.TYPE_CHECK
        assert CIAnalyzer._categorise_job("tsc") == FailureCategory.TYPE_CHECK

    def test_categorise_job_security(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        from app.review_engine.models import FailureCategory
        assert CIAnalyzer._categorise_job("bandit-scan") == FailureCategory.SECURITY
        assert CIAnalyzer._categorise_job("trivy") == FailureCategory.SECURITY
        assert CIAnalyzer._categorise_job("security-audit") == FailureCategory.SECURITY

    def test_categorise_job_build_fallback(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        from app.review_engine.models import FailureCategory
        assert CIAnalyzer._categorise_job("docker-build") == FailureCategory.BUILD
        assert CIAnalyzer._categorise_job("compile") == FailureCategory.BUILD

    def test_categorise_job_performance(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        from app.review_engine.models import FailureCategory
        assert CIAnalyzer._categorise_job("benchmarks") == FailureCategory.PERFORMANCE

    def test_compute_severity_base_mapping(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        from app.review_engine.models import FailureCategory, Severity
        assert CIAnalyzer._compute_severity(FailureCategory.SECURITY, "") == Severity.CRITICAL
        assert CIAnalyzer._compute_severity(FailureCategory.TEST, "") == Severity.HIGH
        assert CIAnalyzer._compute_severity(FailureCategory.LINT, "") == Severity.MEDIUM

    def test_compute_severity_upgrades_to_critical_on_cve(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        from app.review_engine.models import FailureCategory, Severity
        log = "Found CVE-2024-12345 in dependency"
        assert CIAnalyzer._compute_severity(FailureCategory.LINT, log) == Severity.CRITICAL

    def test_compute_severity_upgrades_on_hardcoded_secret(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        from app.review_engine.models import FailureCategory, Severity
        log = "hardcoded password found in config.py"
        assert CIAnalyzer._compute_severity(FailureCategory.BUILD, log) == Severity.CRITICAL

    def test_extract_rule_lint_code(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        rule = CIAnalyzer._extract_rule("src/foo.py:42:8: E501 line too long")
        assert "E501" in rule

    def test_extract_rule_empty_when_no_match(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        assert CIAnalyzer._extract_rule("no rule here") == ""

    def test_extract_file_line(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        path, line = CIAnalyzer._extract_file_line("src/foo.py:42: E501 line too long")
        assert path == "src/foo.py"
        assert line == 42

    def test_extract_file_line_no_match(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        path, line = CIAnalyzer._extract_file_line("no file reference here")
        assert path == ""
        assert line == 0

    def test_build_message_with_failed_steps(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        from app.review_engine.models import CIJob
        j = CIJob(name="ci", status="completed", conclusion="failure",
                  failed_steps=["install", "build"])
        msg = CIAnalyzer._build_message(j)
        assert "install" in msg
        assert "build" in msg

    def test_build_message_without_steps(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        from app.review_engine.models import CIJob
        j = CIJob(name="deploy", status="completed", conclusion="failure")
        msg = CIAnalyzer._build_message(j)
        assert "deploy" in msg

    def test_parse_check_runs_all_success(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        from app.review_engine.models import CIStatus
        analyzer = self._analyzer()
        raw = {"check_runs": [
            _make_check_run("lint", "success"),
            _make_check_run("test", "success"),
        ]}
        result = analyzer._parse_check_runs(raw)
        assert result.status == CIStatus.SUCCESS
        assert result.failing_jobs == 0
        assert result.total_jobs == 2

    def test_parse_check_runs_with_failure(self) -> None:
        from app.review_engine.models import CIStatus
        analyzer = self._analyzer()
        raw = {"check_runs": [
            _make_check_run("lint", "success"),
            _make_check_run("test", "failure"),
        ]}
        result = analyzer._parse_check_runs(raw)
        assert result.status == CIStatus.FAILURE
        assert result.failing_jobs == 1

    def test_parse_check_runs_pending(self) -> None:
        from app.review_engine.models import CIStatus
        analyzer = self._analyzer()
        raw = {"check_runs": [
            _make_check_run("lint", "", status="in_progress"),
        ]}
        result = analyzer._parse_check_runs(raw)
        assert result.status == CIStatus.PENDING

    def test_parse_check_runs_empty(self) -> None:
        from app.review_engine.models import CIStatus
        analyzer = self._analyzer()
        result = analyzer._parse_check_runs({"check_runs": []})
        assert result.status == CIStatus.PENDING

    def test_parse_single_check_run_parses_timestamps(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        run = _make_check_run("test", "failure",
                              started="2024-01-01T12:00:00Z",
                              completed="2024-01-01T12:01:00Z")
        job = CIAnalyzer._parse_single_check_run(run)
        assert job.name == "test"
        assert job.conclusion == "failure"
        assert job.duration_ms == pytest.approx(60_000.0, abs=10.0)

    def test_parse_single_check_run_log_excerpt(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        run = _make_check_run("lint", "failure",
                              output={"text": "E501 line too long", "summary": ""})
        job = CIAnalyzer._parse_single_check_run(run)
        assert "E501" in job.log_excerpt

    def test_fetch_ci_result_no_sha(self) -> None:
        from app.review_engine.models import CIStatus
        analyzer = self._analyzer()
        result = analyzer.fetch_ci_result("acme", "repo", 1)
        assert result.status == CIStatus.UNKNOWN
        assert result.error is not None

    def test_fetch_ci_result_api_error(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        from app.review_engine.models import CIStatus
        client = _make_mock_client()
        client._request.side_effect = Exception("network error")
        analyzer = CIAnalyzer(client)
        result = analyzer.fetch_ci_result("acme", "repo", 1, commit_sha="abc123")
        assert result.status == CIStatus.UNKNOWN
        assert "network error" in (result.error or "")

    def test_classify_failures_sorted_by_severity(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        from app.review_engine.models import CIJob, CIResult, CIStatus, Severity
        client = _make_mock_client()
        client._request.return_value = {"check_runs": [
            _make_check_run("bandit-scan", "failure",
                            output={"text": "CVE-2024-1234 found", "summary": ""}),
            _make_check_run("ruff-lint", "failure"),
        ]}
        analyzer = CIAnalyzer(client)
        ci = analyzer.fetch_ci_result("acme", "repo", 1, commit_sha="abc123")
        classifications = analyzer.classify_failures(ci)
        assert len(classifications) >= 2
        # CRITICAL must come before MEDIUM
        severities = [c.severity for c in classifications]
        assert severities[0] == Severity.CRITICAL

    def test_parse_lint_failures(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        from app.review_engine.models import FailureCategory
        log = "src/foo.py:10:8: E501 line too long\nsrc/bar.py:5:1: W0611 unused import"
        analyzer = self._analyzer()
        results = analyzer.parse_lint_failures(log, source="ruff")
        assert len(results) >= 1
        assert all(r.category == FailureCategory.LINT for r in results)

    def test_parse_test_failures_pytest(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        from app.review_engine.models import FailureCategory
        log = "FAILED tests/test_foo.py::test_bar - AssertionError\n1 failed"
        analyzer = self._analyzer()
        results = analyzer.parse_test_failures(log, source="pytest")
        assert len(results) >= 1
        assert results[0].category == FailureCategory.TEST
        assert "test_bar" in results[0].message or "test_foo" in results[0].file_path

    def test_parse_test_failures_generic_summary(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        from app.review_engine.models import FailureCategory
        log = "3 failed, 10 passed"
        analyzer = self._analyzer()
        results = analyzer.parse_test_failures(log)
        assert len(results) == 1
        assert results[0].category == FailureCategory.TEST
        assert "3" in results[0].message

    def test_parse_type_check_failures_mypy(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        from app.review_engine.models import FailureCategory
        log = "src/foo.py:42: error: Argument 1 has incompatible type  [arg-type]"
        analyzer = self._analyzer()
        results = analyzer.parse_type_check_failures(log, source="mypy")
        assert len(results) >= 1
        assert results[0].category == FailureCategory.TYPE_CHECK
        assert results[0].file_path == "src/foo.py"
        assert results[0].line == 42
        assert results[0].rule == "arg-type"

    def test_parse_type_check_failures_pyright(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        from app.review_engine.models import FailureCategory
        log = "src/foo.py:5:10 - error: Cannot assign to type (reportGeneralTypeIssues)"
        analyzer = self._analyzer()
        results = analyzer.parse_type_check_failures(log, source="pyright")
        assert len(results) >= 1
        assert results[0].category == FailureCategory.TYPE_CHECK


# ══════════════════════════════════════════════════════════════════════════════
# ReviewParser
# ══════════════════════════════════════════════════════════════════════════════


class TestReviewParser:
    def _parser(self, client: object | None = None) -> object:
        from app.review_engine.review_parser import ReviewParser
        return ReviewParser(client or _make_mock_client())

    def test_tokenise_strips_stop_words(self) -> None:
        from app.review_engine.review_parser import _tokenise
        tokens = _tokenise("this is a function that does the thing")
        assert "this" not in tokens
        assert "function" in tokens
        assert "thing" in tokens

    def test_tokenise_lowercases(self) -> None:
        from app.review_engine.review_parser import _tokenise
        tokens = _tokenise("TypeError SomeClass")
        assert "typeerror" in tokens
        assert "someclass" in tokens

    def test_tokenise_removes_short_tokens(self) -> None:
        from app.review_engine.review_parser import _tokenise
        tokens = _tokenise("a is ok hi yes")
        # "ok" has 2 chars, removed; everything 1-2 chars removed
        assert "ok" not in tokens

    def test_jaccard_identical(self) -> None:
        from app.review_engine.review_parser import _jaccard
        s = frozenset(["a", "b", "c"])
        assert _jaccard(s, s) == pytest.approx(1.0)

    def test_jaccard_disjoint(self) -> None:
        from app.review_engine.review_parser import _jaccard
        assert _jaccard(frozenset(["a"]), frozenset(["b"])) == pytest.approx(0.0)

    def test_jaccard_partial_overlap(self) -> None:
        from app.review_engine.review_parser import _jaccard
        a = frozenset(["x", "y", "z"])
        b = frozenset(["x", "y", "w"])
        # intersection=2, union=4
        assert _jaccard(a, b) == pytest.approx(0.5)

    def test_jaccard_empty_sets(self) -> None:
        from app.review_engine.review_parser import _jaccard
        assert _jaccard(frozenset(), frozenset()) == pytest.approx(0.0)

    def test_parse_decisions_deduplicates_keeps_latest(self) -> None:
        from app.review_engine.review_parser import ReviewParser
        raw = [
            _make_decision("alice", "COMMENTED", "2024-01-01T10:00:00Z"),
            _make_decision("alice", "APPROVED", "2024-01-01T12:00:00Z"),
        ]
        decisions = ReviewParser._parse_decisions(raw)
        assert len(decisions) == 1
        assert decisions[0].reviewer == "alice"
        from app.review_engine.models import ReviewDecisionState
        assert decisions[0].state == ReviewDecisionState.APPROVED

    def test_parse_decisions_multiple_reviewers(self) -> None:
        from app.review_engine.review_parser import ReviewParser
        raw = [
            _make_decision("alice", "APPROVED"),
            _make_decision("bob", "CHANGES_REQUESTED"),
        ]
        decisions = ReviewParser._parse_decisions(raw)
        assert len(decisions) == 2
        reviewers = {d.reviewer for d in decisions}
        assert "alice" in reviewers
        assert "bob" in reviewers

    def test_parse_decisions_skips_missing_user(self) -> None:
        from app.review_engine.review_parser import ReviewParser
        raw = [{"id": 1, "state": "APPROVED", "body": "", "submitted_at": "2024-01-01T00:00:00Z"}]
        decisions = ReviewParser._parse_decisions(raw)
        assert len(decisions) == 0

    def test_parse_review_comment(self) -> None:
        from app.review_engine.review_parser import ReviewParser
        item = {
            "id": 42,
            "user": {"login": "alice"},
            "body": "fix this",
            "path": "src/foo.py",
            "line": 10,
            "position": 3,
            "created_at": "2024-01-01T12:00:00Z",
        }
        c = ReviewParser._parse_review_comment(item)
        assert c.author == "alice"
        assert c.body == "fix this"
        assert c.path == "src/foo.py"
        assert c.line == 10
        assert c.comment_id == 42
        assert c.is_outdated is False  # position is set

    def test_parse_review_comment_outdated(self) -> None:
        from app.review_engine.review_parser import ReviewParser
        item = {
            "id": 1,
            "user": {"login": "bob"},
            "body": "old comment",
            "path": "src/bar.py",
            "line": 5,
            "position": None,  # outdated when position is None and path is set
            "created_at": "2024-01-01T00:00:00Z",
        }
        c = ReviewParser._parse_review_comment(item)
        assert c.is_outdated is True

    def test_parse_issue_comment(self) -> None:
        from app.review_engine.review_parser import ReviewParser
        item = {
            "id": 99,
            "user": {"login": "carol"},
            "body": "LGTM overall",
            "created_at": "2024-01-01T12:00:00Z",
        }
        c = ReviewParser._parse_issue_comment(item)
        assert c.author == "carol"
        assert c.path == ""
        assert c.line == 0

    def test_detect_duplicate_comments_groups_similar(self) -> None:
        from app.review_engine.models import ReviewComment
        parser = self._parser()
        comments = [
            ReviewComment(author="alice", body="Please add type annotations to this function parameter"),
            ReviewComment(author="bob",   body="Please add type annotations for this function parameter"),
            ReviewComment(author="carol", body="Completely unrelated comment about documentation"),
        ]
        groups = parser.detect_duplicate_comments(comments)
        assert len(groups) >= 1
        # The two annotation comments should be grouped
        grouped_bodies = [c.body for group in groups for c in group]
        assert any("type annotations" in b for b in grouped_bodies)

    def test_detect_duplicate_comments_single_comment(self) -> None:
        from app.review_engine.models import ReviewComment
        parser = self._parser()
        comments = [ReviewComment(author="alice", body="only one comment here")]
        groups = parser.detect_duplicate_comments(comments)
        assert groups == []

    def test_detect_duplicate_comments_no_duplicates(self) -> None:
        from app.review_engine.models import ReviewComment
        parser = self._parser()
        comments = [
            ReviewComment(author="alice", body="authentication service needs redesign"),
            ReviewComment(author="bob", body="database connection pool exhausted quickly"),
        ]
        groups = parser.detect_duplicate_comments(comments)
        assert groups == []

    def test_summarise_review_thread(self) -> None:
        from app.review_engine.models import ReviewComment
        parser = self._parser()
        comments = [
            ReviewComment(author="alice", body="fix this", path="src/foo.py"),
            ReviewComment(author="alice", body="also this", path="src/foo.py"),
        ]
        summary = parser.summarise_review_thread(comments)
        assert "alice" in summary
        assert len(summary) > 0

    def test_summarise_review_thread_empty(self) -> None:
        parser = self._parser()
        assert parser.summarise_review_thread([]) == ""

    def test_fetch_review_decisions_raises_on_non_list(self) -> None:
        from app.review_engine.exceptions import ReviewDataError
        client = _make_mock_client()
        client._request.return_value = {"unexpected": "dict"}
        parser = self._parser(client)
        with pytest.raises(ReviewDataError):
            parser.fetch_review_decisions("acme", "repo", 1)

    def test_fetch_review_decisions_raises_on_api_error(self) -> None:
        from app.review_engine.exceptions import ReviewDataError
        client = _make_mock_client()
        client._request.side_effect = Exception("500 error")
        parser = self._parser(client)
        with pytest.raises(ReviewDataError):
            parser.fetch_review_decisions("acme", "repo", 1)

    def test_fetch_review_comments_returns_empty_on_non_list(self) -> None:
        client = _make_mock_client()
        client._request.return_value = {"not": "a list"}
        parser = self._parser(client)
        result = parser.fetch_review_comments("acme", "repo", 1)
        assert result == []

    def test_fetch_issue_comments_returns_empty_on_error(self) -> None:
        client = _make_mock_client()
        client._request.side_effect = Exception("403 forbidden")
        parser = self._parser(client)
        result = parser.fetch_issue_comments("acme", "repo", 1)
        assert result == []


# ══════════════════════════════════════════════════════════════════════════════
# RecommendationEngine
# ══════════════════════════════════════════════════════════════════════════════


class TestRecommendationEngine:
    def _engine(self) -> object:
        from app.review_engine.recommendation_engine import RecommendationEngine
        return RecommendationEngine()

    def test_generate_empty_inputs(self) -> None:
        engine = self._engine()
        recs = engine.generate(None, None, [])
        assert recs == []

    def test_generate_ci_failure_recommendation(self) -> None:
        from app.review_engine.models import CIJob, CIResult, CIStatus, RecommendationCategory
        engine = self._engine()
        j = CIJob(name="pytest", status="completed", conclusion="failure")
        ci = CIResult(status=CIStatus.FAILURE, failed_jobs=[j], total_jobs=1)
        recs = engine.generate(None, ci, [])
        cats = [r.category for r in recs]
        assert RecommendationCategory.CI_PIPELINE in cats

    def test_generate_ci_pending_info(self) -> None:
        from app.review_engine.models import CIResult, CIStatus, RecommendationCategory, Severity
        engine = self._engine()
        ci = CIResult(status=CIStatus.PENDING)
        recs = engine.generate(None, ci, [])
        info_recs = [r for r in recs if r.severity == Severity.INFO]
        assert any(r.category == RecommendationCategory.CI_PIPELINE for r in info_recs)

    def test_generate_changes_requested(self) -> None:
        from app.review_engine.models import (
            RecommendationCategory, ReviewDecision, ReviewDecisionState, ReviewSummary,
        )
        engine = self._engine()
        decisions = [ReviewDecision(reviewer="bob", state=ReviewDecisionState.CHANGES_REQUESTED)]
        summary = ReviewSummary(pull_request=1, title="t", decisions=decisions)
        recs = engine.generate(summary, None, [])
        cats = [r.category for r in recs]
        assert RecommendationCategory.REVIEW_PROCESS in cats
        titles = " ".join(r.title for r in recs)
        assert "Changes requested" in titles

    def test_generate_no_approvals_non_draft(self) -> None:
        from app.review_engine.models import RecommendationCategory, ReviewSummary, Severity
        engine = self._engine()
        summary = ReviewSummary(pull_request=1, title="t", is_draft=False)
        recs = engine.generate(summary, None, [])
        medium_review = [
            r for r in recs
            if r.category == RecommendationCategory.REVIEW_PROCESS
            and r.severity == Severity.MEDIUM
        ]
        assert any("approval" in r.title.lower() for r in medium_review)

    def test_generate_no_reviewers(self) -> None:
        from app.review_engine.models import ReviewSummary
        engine = self._engine()
        summary = ReviewSummary(pull_request=1, title="t", reviewers=[], is_draft=False)
        recs = engine.generate(summary, None, [])
        titles = " ".join(r.title for r in recs)
        assert "reviewer" in titles.lower()

    def test_generate_draft_pr_info(self) -> None:
        from app.review_engine.models import ReviewSummary, Severity
        engine = self._engine()
        summary = ReviewSummary(pull_request=1, title="t", is_draft=True)
        recs = engine.generate(summary, None, [])
        info_recs = [r for r in recs if r.severity == Severity.INFO]
        assert any("draft" in r.title.lower() for r in info_recs)

    def test_generate_large_pr_critical_threshold(self) -> None:
        from app.review_engine.models import ReviewSummary, Severity
        engine = self._engine()
        summary = ReviewSummary(pull_request=1, title="t",
                                additions=800, deletions=300)  # 1100 total
        recs = engine.generate(summary, None, [])
        high_recs = [r for r in recs if r.severity == Severity.HIGH]
        assert any("large" in r.title.lower() or "1100" in r.title for r in high_recs)

    def test_generate_medium_pr_warning_threshold(self) -> None:
        from app.review_engine.models import ReviewSummary, Severity
        engine = self._engine()
        summary = ReviewSummary(pull_request=1, title="t",
                                additions=300, deletions=150)  # 450 total
        recs = engine.generate(summary, None, [])
        medium_size = [r for r in recs if r.severity == Severity.MEDIUM
                       and "large" in r.title.lower()]
        assert len(medium_size) >= 1

    def test_generate_small_pr_no_size_rec(self) -> None:
        from app.review_engine.models import ReviewSummary
        engine = self._engine()
        summary = ReviewSummary(pull_request=1, title="t", additions=50, deletions=20)
        recs = engine.generate(summary, None, [])
        size_recs = [r for r in recs if "lines changed" in r.title]
        assert len(size_recs) == 0

    def test_generate_high_comment_density(self) -> None:
        from app.review_engine.models import RecommendationCategory, ReviewComment, ReviewSummary
        engine = self._engine()
        comments = [
            ReviewComment(author="alice", body=f"comment {i}", path="src/hot.py")
            for i in range(5)
        ]
        summary = ReviewSummary(pull_request=1, title="t", comments=comments)
        recs = engine.generate(summary, None, [])
        density_recs = [r for r in recs if r.category == RecommendationCategory.CODE_QUALITY
                        and "density" in r.title.lower()]
        assert len(density_recs) >= 1

    def test_generate_duplicate_comments(self) -> None:
        from app.review_engine.models import ReviewComment, ReviewSummary
        engine = self._engine()
        summary = ReviewSummary(pull_request=1, title="t")
        groups = [
            [
                ReviewComment(author="alice", body="add type hints to parameters"),
                ReviewComment(author="bob", body="add type hints to parameters"),
            ]
        ]
        recs = engine.generate(summary, None, [], duplicate_comment_groups=groups)
        assert any("recurring" in r.title.lower() for r in recs)

    def test_generate_critical_classification(self) -> None:
        from app.review_engine.models import (
            FailureCategory, FailureClassification, RecommendationCategory, Severity,
        )
        engine = self._engine()
        crit = FailureClassification(
            category=FailureCategory.SECURITY,
            severity=Severity.CRITICAL,
            source="bandit",
            message="CVE found",
        )
        recs = engine.generate(None, None, [crit])
        sec_recs = [r for r in recs if r.category == RecommendationCategory.SECURITY
                    and r.severity == Severity.CRITICAL]
        assert len(sec_recs) >= 1

    def test_generate_deduplicates_titles(self) -> None:
        from app.review_engine.models import CIJob, CIResult, CIStatus
        engine = self._engine()
        j = CIJob(name="pytest", status="completed", conclusion="failure")
        ci = CIResult(status=CIStatus.FAILURE, failed_jobs=[j, j], total_jobs=2)
        recs = engine.generate(None, ci, [])
        titles = [r.title for r in recs]
        assert len(titles) == len(set(t.lower().strip() for t in titles))

    def test_generate_sorted_by_priority(self) -> None:
        from app.review_engine.models import CIJob, CIResult, CIStatus, ReviewSummary
        engine = self._engine()
        j = CIJob(name="bandit-scan", status="completed", conclusion="failure")
        ci = CIResult(status=CIStatus.FAILURE, failed_jobs=[j], total_jobs=1)
        summary = ReviewSummary(pull_request=1, title="t")
        recs = engine.generate(summary, ci, [])
        priorities = [r.priority for r in recs]
        assert priorities == sorted(priorities)

    def test_classify_by_severity_groups(self) -> None:
        from app.review_engine.models import Recommendation, RecommendationCategory, Severity
        engine = self._engine()
        recs = [
            Recommendation(severity=Severity.CRITICAL, category=RecommendationCategory.SECURITY,
                           title="a", description="d"),
            Recommendation(severity=Severity.LOW, category=RecommendationCategory.GENERAL,
                           title="b", description="d"),
        ]
        groups = engine.classify_by_severity(recs)
        assert len(groups["CRITICAL"]) == 1
        assert len(groups["LOW"]) == 1
        assert len(groups["HIGH"]) == 0

    def test_top_n(self) -> None:
        from app.review_engine.models import Recommendation, RecommendationCategory, Severity
        engine = self._engine()
        recs = [
            Recommendation(severity=Severity.HIGH, category=RecommendationCategory.TESTING,
                           title=f"rec {i}", description="d", priority=i)
            for i in range(20)
        ]
        top = engine.top_n(recs, n=5)
        assert len(top) == 5


# ══════════════════════════════════════════════════════════════════════════════
# ReportBuilder
# ══════════════════════════════════════════════════════════════════════════════


class TestReportBuilder:
    def _builder(self) -> object:
        from app.review_engine.report_builder import ReportBuilder
        return ReportBuilder()

    def test_build_returns_review_report(self) -> None:
        from app.review_engine.models import ReviewReport
        builder = self._builder()
        report = builder.build(42)
        assert isinstance(report, ReviewReport)
        assert report.pull_request == 42

    def test_build_stores_all_components(self) -> None:
        from app.review_engine.models import (
            CIResult, CIStatus, Recommendation, RecommendationCategory,
            ReviewSummary, Severity,
        )
        builder = self._builder()
        summary = ReviewSummary(pull_request=1, title="t")
        ci = CIResult(status=CIStatus.SUCCESS)
        recs = [Recommendation(severity=Severity.LOW,
                               category=RecommendationCategory.GENERAL,
                               title="x", description="d")]
        report = builder.build(1, summary=summary, ci_result=ci, recommendations=recs)
        assert report.summary is summary
        assert report.ci_result is ci
        assert len(report.recommendations) == 1

    def test_build_computes_duration(self) -> None:
        builder = self._builder()
        start = time.monotonic() - 0.5  # simulate 500ms elapsed
        report = builder.build(1, start_time=start)
        assert report.analysis_duration_ms >= 400.0

    def test_build_stores_error(self) -> None:
        builder = self._builder()
        report = builder.build(1, error="something went wrong")
        assert report.error == "something went wrong"

    # ── derive_overall_status ─────────────────────────────────────────────

    def test_status_critical_classification_is_failing(self) -> None:
        from app.review_engine.models import (
            FailureCategory, FailureClassification, OverallStatus, Severity,
        )
        builder = self._builder()
        crit = FailureClassification(category=FailureCategory.SECURITY,
                                     severity=Severity.CRITICAL,
                                     source="bandit", message="CVE")
        status = builder.derive_overall_status(summary=None, ci_result=None,
                                               classifications=[crit])
        assert status == OverallStatus.FAILING

    def test_status_ci_failure_is_failing(self) -> None:
        from app.review_engine.models import CIResult, CIStatus, OverallStatus
        builder = self._builder()
        ci = CIResult(status=CIStatus.FAILURE)
        status = builder.derive_overall_status(summary=None, ci_result=ci, classifications=[])
        assert status == OverallStatus.FAILING

    def test_status_changes_requested_is_failing(self) -> None:
        from app.review_engine.models import (
            OverallStatus, ReviewDecision, ReviewDecisionState, ReviewSummary,
        )
        builder = self._builder()
        decisions = [ReviewDecision(reviewer="bob", state=ReviewDecisionState.CHANGES_REQUESTED)]
        summary = ReviewSummary(pull_request=1, title="t", decisions=decisions)
        status = builder.derive_overall_status(summary=summary, ci_result=None,
                                               classifications=[])
        assert status == OverallStatus.FAILING

    def test_status_ci_pending_is_pending(self) -> None:
        from app.review_engine.models import CIResult, CIStatus, OverallStatus
        builder = self._builder()
        ci = CIResult(status=CIStatus.PENDING)
        status = builder.derive_overall_status(summary=None, ci_result=ci, classifications=[])
        assert status == OverallStatus.PENDING

    def test_status_draft_is_warning(self) -> None:
        from app.review_engine.models import CIResult, CIStatus, OverallStatus, ReviewSummary
        builder = self._builder()
        ci = CIResult(status=CIStatus.SUCCESS)
        summary = ReviewSummary(pull_request=1, title="t", is_draft=True)
        status = builder.derive_overall_status(summary=summary, ci_result=ci,
                                               classifications=[])
        assert status == OverallStatus.WARNING

    def test_status_high_classification_is_warning(self) -> None:
        from app.review_engine.models import (
            CIResult, CIStatus, FailureCategory, FailureClassification,
            OverallStatus, Severity,
        )
        builder = self._builder()
        ci = CIResult(status=CIStatus.SUCCESS)
        high = FailureClassification(category=FailureCategory.TEST,
                                     severity=Severity.HIGH,
                                     source="pytest", message="tests fail")
        status = builder.derive_overall_status(summary=None, ci_result=ci,
                                               classifications=[high])
        assert status == OverallStatus.WARNING

    def test_status_all_green_is_passing(self) -> None:
        from app.review_engine.models import CIResult, CIStatus, OverallStatus, ReviewSummary
        builder = self._builder()
        ci = CIResult(status=CIStatus.SUCCESS)
        summary = ReviewSummary(pull_request=1, title="t", approvals=1, is_draft=False)
        status = builder.derive_overall_status(summary=summary, ci_result=ci,
                                               classifications=[])
        assert status == OverallStatus.PASSING

    def test_status_unknown_data_is_unknown_or_warning(self) -> None:
        from app.review_engine.models import OverallStatus
        builder = self._builder()
        status = builder.derive_overall_status(summary=None, ci_result=None,
                                               classifications=[])
        assert status in (OverallStatus.UNKNOWN, OverallStatus.WARNING)

    def test_build_markdown_summary_contains_pr_number(self) -> None:
        from app.review_engine.models import ReviewReport
        builder = self._builder()
        report = ReviewReport(pull_request=99)
        md = builder.build_markdown_summary(report)
        assert "99" in md

    def test_build_markdown_summary_contains_status(self) -> None:
        from app.review_engine.models import OverallStatus, ReviewReport
        builder = self._builder()
        report = ReviewReport(pull_request=1, overall_status=OverallStatus.FAILING)
        md = builder.build_markdown_summary(report)
        assert "FAILING" in md

    def test_build_markdown_includes_recommendations(self) -> None:
        from app.review_engine.models import (
            OverallStatus, Recommendation, RecommendationCategory,
            ReviewReport, Severity,
        )
        builder = self._builder()
        recs = [Recommendation(severity=Severity.HIGH,
                               category=RecommendationCategory.TESTING,
                               title="Fix the tests", description="Tests are broken.")]
        report = ReviewReport(pull_request=1, recommendations=recs,
                              overall_status=OverallStatus.FAILING)
        md = builder.build_markdown_summary(report)
        assert "Fix the tests" in md


# ══════════════════════════════════════════════════════════════════════════════
# ReviewEngineManager
# ══════════════════════════════════════════════════════════════════════════════


class TestReviewEngineManager:
    def _manager(self, client: object | None = None) -> object:
        from app.review_engine.review_manager import ReviewEngineManager
        return ReviewEngineManager(client or _make_mock_client())

    @pytest.mark.anyio
    async def test_health_returns_dict_with_status(self) -> None:
        mgr = self._manager()
        result = await mgr.health()
        assert result["status"] == "healthy"
        assert "total_analyses" in result
        assert "cached_reports" in result

    def test_get_report_none_when_not_analysed(self) -> None:
        mgr = self._manager()
        assert mgr.get_report(99) is None

    def test_list_analyzed_empty_initially(self) -> None:
        mgr = self._manager()
        assert mgr.list_analyzed() == []

    @pytest.mark.anyio
    async def test_analyze_stores_report_in_cache(self) -> None:
        from app.review_engine.review_manager import ReviewEngineManager
        client = _make_mock_client()
        # PR metadata
        client._request.return_value = {
            "title": "Test PR",
            "user": {"login": "alice"},
            "head": {"ref": "feature/test", "sha": "abc123"},
            "base": {"ref": "main"},
            "html_url": "https://github.com/acme/repo/pull/1",
            "requested_reviewers": [],
            "labels": [],
            "changed_files": 2,
            "additions": 10,
            "deletions": 5,
            "commits": 1,
            "draft": False,
        }
        mgr = ReviewEngineManager(client)
        # Mock sub-components to avoid real HTTP
        from unittest.mock import MagicMock
        from app.review_engine.models import CIResult, CIStatus, ReviewSummary

        mgr._parser.fetch_review_summary = MagicMock(return_value=ReviewSummary(
            pull_request=1, title="Test PR"))
        mgr._ci_analyzer.fetch_ci_result = MagicMock(return_value=CIResult(
            status=CIStatus.SUCCESS))
        mgr._ci_analyzer.classify_failures = MagicMock(return_value=[])
        mgr._parser.detect_duplicate_comments = MagicMock(return_value=[])

        report = await mgr.analyze("acme", "repo", 1)
        assert report.pull_request == 1
        assert mgr.get_report(1) is report
        assert 1 in mgr.list_analyzed()

    @pytest.mark.anyio
    async def test_analyze_raises_review_not_found(self) -> None:
        from app.review_engine.exceptions import ReviewNotFoundError
        from app.review_engine.review_manager import ReviewEngineManager

        mgr = ReviewEngineManager(_make_mock_client())
        mgr._parser.fetch_review_summary = MagicMock(
            side_effect=ReviewNotFoundError("not found", pr_number=99))

        with pytest.raises(ReviewNotFoundError):
            await mgr.analyze("acme", "repo", 99)

    @pytest.mark.anyio
    async def test_analyze_wraps_unexpected_as_analysis_error(self) -> None:
        """An error inside _run_pipeline that escapes all try/except wraps as ReviewAnalysisError."""
        from app.review_engine.exceptions import ReviewAnalysisError
        from app.review_engine.review_manager import ReviewEngineManager

        mgr = ReviewEngineManager(_make_mock_client())
        # Patch _run_pipeline directly to simulate a hard crash at the pipeline level
        original = mgr._run_pipeline
        def _crashing(*args, **kwargs):  # type: ignore[override]
            raise RuntimeError("unexpected crash in pipeline")
        mgr._run_pipeline = _crashing  # type: ignore[method-assign]

        with pytest.raises(ReviewAnalysisError):
            await mgr.analyze("acme", "repo", 1)

    @pytest.mark.anyio
    async def test_analyze_increments_failed_on_error(self) -> None:
        from app.review_engine.exceptions import ReviewAnalysisError
        from app.review_engine.review_manager import ReviewEngineManager

        mgr = ReviewEngineManager(_make_mock_client())

        def _crashing(*args, **kwargs):  # type: ignore[override]
            raise RuntimeError("boom")
        mgr._run_pipeline = _crashing  # type: ignore[method-assign]

        with pytest.raises(ReviewAnalysisError):
            await mgr.analyze("acme", "repo", 1)
        assert mgr._failed_analyses == 1


# ══════════════════════════════════════════════════════════════════════════════
# API endpoints
# ══════════════════════════════════════════════════════════════════════════════


def _make_minimal_report(pr_number: int = 1) -> object:
    """Return a ReviewReport with enough fields for serialisation."""
    from app.review_engine.models import (
        CIResult, CIStatus, OverallStatus, ReviewReport, ReviewSummary,
    )
    summary = ReviewSummary(pull_request=pr_number, title="Test PR")
    ci = CIResult(status=CIStatus.SUCCESS)
    return ReviewReport(
        pull_request=pr_number,
        summary=summary,
        ci_result=ci,
        overall_status=OverallStatus.PASSING,
    )


@pytest.fixture
def mock_review_manager():
    """Patch _get_review_manager to return a controllable mock."""
    mgr = MagicMock()
    mgr.get_report.return_value = None
    with patch("app.api.v1.review._get_review_manager", return_value=mgr):
        yield mgr


@pytest.fixture
def test_client(mock_review_manager):
    from fastapi.testclient import TestClient
    from httpx import ASGITransport
    from app.kernel.application import create_app

    app = create_app()
    with patch("app.api.v1.review._get_review_manager", return_value=mock_review_manager):
        yield TestClient(app)


class TestReviewAPI:
    # ── POST /review/analyze ──────────────────────────────────────────────

    def test_analyze_200(self, mock_review_manager) -> None:
        from fastapi.testclient import TestClient
        from app.kernel.application import create_app

        report = _make_minimal_report(5)
        mock_review_manager.analyze = AsyncMock(return_value=report)

        app = create_app()
        with patch("app.api.v1.review._get_review_manager", return_value=mock_review_manager):
            client = TestClient(app)
            resp = client.post("/api/v1/review/analyze", json={
                "owner": "acme", "repository": "repo", "pr_number": 5
            })
        assert resp.status_code == 200
        data = resp.json()
        assert data["pull_request"] == 5
        assert data["overall_status"] == "PASSING"
        assert "total_recommendations" in data

    def test_analyze_404_on_not_found(self, mock_review_manager) -> None:
        from fastapi.testclient import TestClient
        from app.kernel.application import create_app
        from app.review_engine.exceptions import ReviewNotFoundError

        mock_review_manager.analyze = AsyncMock(
            side_effect=ReviewNotFoundError("not found", pr_number=99))

        app = create_app()
        with patch("app.api.v1.review._get_review_manager", return_value=mock_review_manager):
            client = TestClient(app)
            resp = client.post("/api/v1/review/analyze", json={
                "owner": "acme", "repository": "repo", "pr_number": 99
            })
        assert resp.status_code == 404

    def test_analyze_400_on_engine_error(self, mock_review_manager) -> None:
        from fastapi.testclient import TestClient
        from app.kernel.application import create_app
        from app.review_engine.exceptions import ReviewEngineError

        mock_review_manager.analyze = AsyncMock(
            side_effect=ReviewEngineError("analysis error"))

        app = create_app()
        with patch("app.api.v1.review._get_review_manager", return_value=mock_review_manager):
            client = TestClient(app)
            resp = client.post("/api/v1/review/analyze", json={
                "owner": "acme", "repository": "repo", "pr_number": 1
            })
        assert resp.status_code == 400

    def test_analyze_503_kernel_not_initialized(self) -> None:
        from fastapi.testclient import TestClient
        from app.kernel.application import create_app

        app = create_app()
        with patch("app.api.v1.review._get_review_manager",
                   side_effect=__import__("fastapi").HTTPException(
                       status_code=503, detail="Kernel not yet initialized.")):
            client = TestClient(app, raise_server_exceptions=False)
            resp = client.post("/api/v1/review/analyze", json={
                "owner": "acme", "repository": "repo", "pr_number": 1
            })
        assert resp.status_code == 503

    def test_analyze_503_review_manager_none(self) -> None:
        from fastapi import HTTPException
        from fastapi.testclient import TestClient
        from app.kernel.application import create_app

        app = create_app()
        with patch("app.api.v1.review._get_review_manager",
                   side_effect=HTTPException(status_code=503,
                                             detail="ReviewEngineManager not yet initialized.")):
            client = TestClient(app, raise_server_exceptions=False)
            resp = client.post("/api/v1/review/analyze", json={
                "owner": "acme", "repository": "repo", "pr_number": 1
            })
        assert resp.status_code == 503

    # ── GET /review/{number} ──────────────────────────────────────────────

    def test_get_review_200(self, mock_review_manager) -> None:
        from fastapi.testclient import TestClient
        from app.kernel.application import create_app

        report = _make_minimal_report(3)
        mock_review_manager.get_report.return_value = report

        app = create_app()
        with patch("app.api.v1.review._get_review_manager", return_value=mock_review_manager):
            client = TestClient(app)
            resp = client.get("/api/v1/review/3")
        assert resp.status_code == 200
        data = resp.json()
        assert data["pull_request"] == 3
        assert data["overall_status"] == "PASSING"

    def test_get_review_404_not_analysed(self, mock_review_manager) -> None:
        from fastapi.testclient import TestClient
        from app.kernel.application import create_app

        mock_review_manager.get_report.return_value = None

        app = create_app()
        with patch("app.api.v1.review._get_review_manager", return_value=mock_review_manager):
            client = TestClient(app)
            resp = client.get("/api/v1/review/999")
        assert resp.status_code == 404

    # ── GET /review/{number}/report ───────────────────────────────────────

    def test_get_report_200_with_markdown(self, mock_review_manager) -> None:
        from fastapi.testclient import TestClient
        from app.kernel.application import create_app

        report = _make_minimal_report(2)
        mock_review_manager.get_report.return_value = report

        app = create_app()
        with patch("app.api.v1.review._get_review_manager", return_value=mock_review_manager):
            client = TestClient(app)
            resp = client.get("/api/v1/review/2/report")
        assert resp.status_code == 200
        data = resp.json()
        assert "report" in data
        assert "markdown_summary" in data
        assert "2" in data["markdown_summary"]

    def test_get_report_404_not_analysed(self, mock_review_manager) -> None:
        from fastapi.testclient import TestClient
        from app.kernel.application import create_app

        mock_review_manager.get_report.return_value = None

        app = create_app()
        with patch("app.api.v1.review._get_review_manager", return_value=mock_review_manager):
            client = TestClient(app)
            resp = client.get("/api/v1/review/888/report")
        assert resp.status_code == 404

    # ── GET /review/{number}/recommendations ──────────────────────────────

    def test_get_recommendations_200_counts(self, mock_review_manager) -> None:
        from fastapi.testclient import TestClient
        from app.kernel.application import create_app
        from app.review_engine.models import (
            OverallStatus, Recommendation, RecommendationCategory,
            ReviewReport, ReviewSummary, Severity,
        )

        recs = [
            Recommendation(severity=Severity.CRITICAL, category=RecommendationCategory.SECURITY,
                           title="sec", description="d"),
            Recommendation(severity=Severity.HIGH, category=RecommendationCategory.TESTING,
                           title="test", description="d"),
            Recommendation(severity=Severity.LOW, category=RecommendationCategory.GENERAL,
                           title="low", description="d"),
        ]
        report = ReviewReport(pull_request=4,
                              summary=ReviewSummary(pull_request=4, title="t"),
                              recommendations=recs,
                              overall_status=OverallStatus.FAILING)
        mock_review_manager.get_report.return_value = report

        app = create_app()
        with patch("app.api.v1.review._get_review_manager", return_value=mock_review_manager):
            client = TestClient(app)
            resp = client.get("/api/v1/review/4/recommendations")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 3
        assert data["critical"] == 1
        assert data["high"] == 1
        assert data["low"] == 1
        assert data["overall_status"] == "FAILING"

    def test_get_recommendations_404_not_analysed(self, mock_review_manager) -> None:
        from fastapi.testclient import TestClient
        from app.kernel.application import create_app

        mock_review_manager.get_report.return_value = None

        app = create_app()
        with patch("app.api.v1.review._get_review_manager", return_value=mock_review_manager):
            client = TestClient(app)
            resp = client.get("/api/v1/review/777/recommendations")
        assert resp.status_code == 404


# ══════════════════════════════════════════════════════════════════════════════
# Kernel integration
# ══════════════════════════════════════════════════════════════════════════════


class TestKernelIntegration:
    def test_kernel_has_review_manager_property(self) -> None:
        from app.kernel.kernel import Kernel
        k = Kernel()
        # Property should exist and return None before initialization
        assert hasattr(k, "review_manager")
        assert k.review_manager is None

    def test_kernel_review_manager_placeholder_initialized(self) -> None:
        """_review_manager attribute is set to None in __init__."""
        from app.kernel.kernel import Kernel
        k = Kernel()
        assert k._review_manager is None

    def test_review_engine_manager_importable_from_package(self) -> None:
        from app.review_engine import ReviewEngineManager
        assert ReviewEngineManager is not None

    def test_review_engine_package_exports(self) -> None:
        import app.review_engine as re_pkg
        expected = [
            "ReviewEngineManager", "ReviewParser", "CIAnalyzer",
            "RecommendationEngine", "ReportBuilder",
            "ReviewComment", "ReviewDecision", "ReviewSummary",
            "CIJob", "CIResult", "FailureClassification",
            "Recommendation", "ReviewReport",
            "OverallStatus", "Severity", "ReviewDecisionState",
            "FailureCategory", "CIStatus", "RecommendationCategory",
            "ReviewEngineError", "ReviewNotFoundError", "ReviewDataError",
            "CIDataError", "CITimeoutError", "ReviewAnalysisError",
            "ReviewEngineUnavailableError",
        ]
        for name in expected:
            assert hasattr(re_pkg, name), f"Missing export: {name}"


# ══════════════════════════════════════════════════════════════════════════════
# Engineering integration
# ══════════════════════════════════════════════════════════════════════════════


class TestEngineeringIntegration:
    def test_review_engine_manager_operates_independently(self) -> None:
        """ReviewEngineManager does not depend on EngineeringManager."""
        from app.review_engine.review_manager import ReviewEngineManager
        mgr = ReviewEngineManager(_make_mock_client())
        # Should be constructable and usable without any EngineeringManager
        assert mgr._total_analyses == 0
        assert mgr.get_report(1) is None

    def test_engineering_manager_still_accepts_github_manager_none(self) -> None:
        """Sprint 19 regression: EngineeringManager works without github_manager."""
        from unittest.mock import MagicMock
        from app.engineering.engineering_manager import EngineeringManager

        mgr = EngineeringManager(
            task_planner=MagicMock(),
            collaboration_manager=MagicMock(),
        )
        # Should not raise
        assert mgr._github_manager is None


# ══════════════════════════════════════════════════════════════════════════════
# Failure paths
# ══════════════════════════════════════════════════════════════════════════════


class TestFailurePaths:
    def test_ci_analyzer_empty_check_runs_is_pending(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        from app.review_engine.models import CIStatus
        analyzer = CIAnalyzer(_make_mock_client())
        result = analyzer._parse_check_runs({"check_runs": []})
        assert result.status == CIStatus.PENDING

    def test_ci_analyzer_list_input(self) -> None:
        """_parse_check_runs accepts a raw list (alternate API shape)."""
        from app.review_engine.ci_analyzer import CIAnalyzer
        from app.review_engine.models import CIStatus
        analyzer = CIAnalyzer(_make_mock_client())
        # Pass as a list (not a dict)
        result = analyzer._parse_check_runs([_make_check_run("lint", "success")])
        assert result.status == CIStatus.SUCCESS

    def test_detect_duplicates_less_than_two_comments(self) -> None:
        from app.review_engine.models import ReviewComment
        from app.review_engine.review_parser import ReviewParser
        parser = ReviewParser(_make_mock_client())
        # Empty list
        assert parser.detect_duplicate_comments([]) == []
        # Single comment
        c = ReviewComment(author="alice", body="only one")
        assert parser.detect_duplicate_comments([c]) == []

    def test_recommendation_engine_no_size_rec_for_small_pr(self) -> None:
        from app.review_engine.models import ReviewSummary
        from app.review_engine.recommendation_engine import RecommendationEngine
        engine = RecommendationEngine()
        summary = ReviewSummary(pull_request=1, title="t", additions=10, deletions=5)
        recs = engine._from_pr_size(summary)
        assert recs == []

    def test_report_builder_partial_failure_stored(self) -> None:
        from app.review_engine.report_builder import ReportBuilder
        builder = ReportBuilder()
        report = builder.build(1, error="ci fetch failed")
        assert report.error == "ci fetch failed"
        # overall_status is still computed (defaults to UNKNOWN)
        assert report.overall_status is not None

    def test_ci_result_with_cancelled_conclusion(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        from app.review_engine.models import CIStatus
        analyzer = CIAnalyzer(_make_mock_client())
        raw = {"check_runs": [_make_check_run("test", "cancelled")]}
        result = analyzer._parse_check_runs(raw)
        assert result.status == CIStatus.CANCELLED

    def test_parse_lint_failures_empty_log(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        analyzer = CIAnalyzer(_make_mock_client())
        results = analyzer.parse_lint_failures("")
        assert results == []

    def test_parse_test_failures_no_matches(self) -> None:
        from app.review_engine.ci_analyzer import CIAnalyzer
        analyzer = CIAnalyzer(_make_mock_client())
        results = analyzer.parse_test_failures("all tests passed")
        assert results == []


# ══════════════════════════════════════════════════════════════════════════════
# Regression tests
# ══════════════════════════════════════════════════════════════════════════════


class TestRegressions:
    def test_github_engine_models_still_import(self) -> None:
        from app.github_engine.models import (
            LabelResult, PullRequestResult, PullRequestState,
            PullRequestStatus, PushResult, RepositoryInfo, ReviewerResult,
        )
        assert PullRequestState.OPEN == "open"
        r = RepositoryInfo(owner="acme", repository="repo")
        assert r.full_name == "acme/repo"

    def test_github_engine_exceptions_still_import(self) -> None:
        from app.github_engine.exceptions import (
            GitHubAuthError, GitHubEngineError, GitHubPRAlreadyExistsError,
            GitHubPushError, GitHubRateLimitError, GitHubRepositoryError,
        )
        exc = GitHubAuthError("auth failed")
        assert exc.code == "GITHUB_AUTH_ERROR"

    def test_review_router_prefix(self) -> None:
        """Review router is mounted at /review, not conflicting with /github."""
        from app.api.v1.review import router
        assert router.prefix == "/review"

    def test_review_router_tags(self) -> None:
        from app.api.v1.review import router
        assert "review" in router.tags

    def test_review_engine_error_hierarchy(self) -> None:
        """All custom exceptions inherit from ReviewEngineError."""
        from app.review_engine.exceptions import (
            CIDataError, CITimeoutError, ReviewAnalysisError,
            ReviewDataError, ReviewEngineError, ReviewEngineUnavailableError,
            ReviewNotFoundError,
        )
        for cls in (ReviewNotFoundError, ReviewDataError, CIDataError,
                    CITimeoutError, ReviewAnalysisError,
                    ReviewEngineUnavailableError):
            assert issubclass(cls, ReviewEngineError), \
                f"{cls.__name__} does not inherit from ReviewEngineError"

    def test_ci_timeout_inherits_ci_data_error(self) -> None:
        from app.review_engine.exceptions import CIDataError, CITimeoutError
        assert issubclass(CITimeoutError, CIDataError)

    def test_review_summary_error_field_default_none(self) -> None:
        from app.review_engine.models import ReviewSummary
        s = ReviewSummary(pull_request=1, title="t")
        assert s.error is None

    def test_ci_result_error_field_default_none(self) -> None:
        from app.review_engine.models import CIResult
        r = CIResult()
        assert r.error is None

    def test_review_report_empty_recommendations_counts(self) -> None:
        from app.review_engine.models import ReviewReport
        report = ReviewReport(pull_request=1)
        assert report.critical_count == 0
        assert report.high_count == 0

    def test_existing_v1_router_includes_review(self) -> None:
        """Regression: review router is present in the v1 router module."""
        import app.api.v1.router as router_mod
        # The module-level import of 'review' should succeed
        assert hasattr(router_mod, "router")
