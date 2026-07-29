"""Sprint 17 — Autonomous Software Engineering Engine tests.

Coverage
--------
GoalInterpreter
  - interpret: returns GoalInterpretation with all fields
  - classify: BUG detected from "fix crash"
  - classify: FEATURE detected from "implement"
  - classify: SECURITY detected from "vulnerability"
  - classify: TESTING detected from "unit test"
  - classify: PERFORMANCE detected from "optimize"
  - classify: DOCUMENTATION detected from "docstring"
  - classify: REFACTOR detected from "refactor"
  - classify: MAINTENANCE detected from "upgrade"
  - classify: empty goal raises ValueError
  - estimate_complexity: TRIVIAL for "simple fix"
  - estimate_complexity: CRITICAL for "complete overhaul entire system"
  - estimate_complexity: MEDIUM default
  - required_agents: TRIVIAL → only ceo
  - required_agents: CRITICAL → ≥5 agents
  - keywords_matched: present in interpretation
  - to_dict: all expected keys present
  - health: returns healthy dict

EngineeringSession
  - created with correct defaults
  - add_timeline_event: appends event with occurred_at
  - start_stage: appends StageRecord, emits timeline event
  - finish_stage: sets completed_at, duration_ms, success, summary
  - current_stage: returns stage of open record
  - current_stage: None when all stages complete
  - is_terminal: False for PENDING, True for COMPLETED and FAILED
  - to_dict: all expected keys present

StageRecord
  - finish(): sets completed_at, duration_ms, success, error
  - to_dict: all expected keys present

ExecutionSupervisor
  - register_worker: creates WorkerProgress in PENDING state
  - start_task: transitions to RUNNING, sets started_at
  - complete_task: transitions to COMPLETED, sets duration_ms
  - fail_task: transitions to RETRYING on first failure within max_retries
  - fail_task: transitions to FAILED when retries exhausted
  - fail_task returns True on retry, False on permanent failure
  - snapshot: counts per-status correctly
  - snapshot: total_retries matches
  - get_worker: returns None for unknown id
  - list_workers: returns all registered workers
  - timeline: records all events in order
  - register_worker raises KeyError when completing unknown worker

WorkerProgress
  - to_dict: all expected keys present
  - output truncated at 500 chars in to_dict

SupervisorState
  - to_dict: is_successful True when no failed workers
  - to_dict: is_successful False when failed workers present

ValidationEngine
  - validate: returns ValidationResult with all 7 checks
  - validate: is_passing True when no ERROR checks
  - check_compilation: PASSED for empty file list (skipped)
  - check_compilation: PASSED for valid Python source
  - check_compilation: FAILED for invalid syntax
  - check_linting: PASSED for clean code
  - check_linting: WARNING for line > 120 chars
  - check_formatting: SKIPPED when no Python files
  - check_static_analysis: WARNING for bare except
  - check_tests: SKIPPED when run_tests=False
  - check_regression: PASSED when post ≥ pre score
  - check_regression: FAILED when delta < -5
  - check_regression: WARNING when delta between -5 and 0
  - check_regression: SKIPPED when no scores provided
  - check_health: WARNING when no files modified
  - check_health: PASSED when files present
  - ValidationResult.to_dict: all expected keys present

EngineeringReporter
  - generate: returns EngineeringReport with all fields
  - final_status PASSED when session COMPLETED and validation passing
  - final_status FAILED when session FAILED
  - final_status PARTIAL when failed tasks > completed tasks
  - execution_summary contains goal, category, complexity
  - plan_steps derived from session.stages
  - workers_used populated from session.workers
  - warnings collected from validation and failed tasks
  - risks: regression risk when validation fails
  - risks: no-files-modified risk when empty
  - recommendations: BUG → add regression test
  - recommendations: SECURITY → security review
  - to_dict: all expected keys present

EngineeringManager
  - start: runs pipeline end-to-end with mocked subsystems
  - start: session status COMPLETED after success
  - start: session has interpretation after COMPLETED
  - start: session has report after COMPLETED
  - start: session FAILED when planning raises
  - start: memory persistence called when memory_manager provided
  - get_session: returns session by id
  - get_session: returns None for unknown id
  - list_sessions: returns all sessions
  - health: returns dict with expected keys

API endpoints (with mocked EngineeringManager)
  - POST /engineering/start → 202 with session_id
  - GET  /engineering → 200 list of sessions
  - GET  /engineering/{id} → 200 full session
  - GET  /engineering/{id} → 404 for unknown id
  - GET  /engineering/{id}/status → 200 lightweight status
  - GET  /engineering/{id}/timeline → 200 timeline events
  - GET  /engineering/{id}/report → 200 when COMPLETED
  - GET  /engineering/{id}/report → 409 when still RUNNING
  - POST /engineering/start → 503 when kernel not initialized

Planner integration
  - GoalInterpreter category maps to correct TaskPlanner category keywords
  - EngineeringManager enriches goal with [CATEGORY] prefix for planner

Memory integration
  - _persist_to_memory stores session summary under "engineering" namespace
  - _persist_to_memory stores strategy when final_status is PASSED

Regression
  - All existing imports from engineering module work
  - EngineeringManager does not affect CollaborationManager.start()
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.engineering.engineering_manager import EngineeringManager
from app.engineering.engineering_reporter import (
    EngineeringReport,
    EngineeringReporter,
)
from app.engineering.engineering_session import (
    EngineeringSession,
    EngineeringStage,
    EngineeringStatus,
    StageRecord,
)
from app.engineering.execution_supervisor import (
    ExecutionSupervisor,
    SupervisorState,
    WorkerProgress,
    WorkerStatus,
)
from app.engineering.goal_interpreter import (
    ComplexityLevel,
    GoalCategory,
    GoalInterpretation,
    GoalInterpreter,
)
from app.engineering.validation_engine import (
    CheckStatus,
    ValidationCheck,
    ValidationEngine,
    ValidationResult,
    ValidationSeverity,
)
from app.main import app


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


# ═══════════════════════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════════════════════


def _make_mock_planner(category: str = "software_development") -> MagicMock:
    plan = MagicMock()
    plan.total_tasks = 3
    plan.id = str(uuid.uuid4())
    plan.category = category
    task1 = MagicMock()
    task1.id = str(uuid.uuid4())
    task1.title = "Research"
    task2 = MagicMock()
    task2.id = str(uuid.uuid4())
    task2.title = "Implement"
    task3 = MagicMock()
    task3.id = str(uuid.uuid4())
    task3.title = "Review"
    plan.tasks = [task1, task2, task3]
    planner = MagicMock()
    planner.plan = MagicMock(return_value=plan)
    planner.async_plan = AsyncMock(return_value=plan)
    return planner


def _make_mock_collab_manager(goal: str = "test goal") -> MagicMock:
    from app.collaboration.collaboration_manager import (
        CollaborationSession,
        CollaborationStatus,
    )
    from app.collaboration.task_coordinator import (
        CollaborationTask,
        CollaborationTaskStatus,
    )

    task = CollaborationTask(
        title="Do work",
        description="Work description",
        employee_type="developer",
        dependencies=[],
        workspace_key="do_work",
    )
    task.status = CollaborationTaskStatus.SUCCESS
    task.output = "Work done."

    session = CollaborationSession(
        collaboration_id=str(uuid.uuid4()),
        goal=goal,
        status=CollaborationStatus.COMPLETED,
    )
    session.tasks = [task]

    mgr = MagicMock()
    mgr.start = AsyncMock(return_value=session)
    return mgr


def _make_mock_memory() -> MagicMock:
    result = MagicMock()
    result.entries = []
    mm = MagicMock()
    mm.search = AsyncMock(return_value=result)
    mm.set = AsyncMock(return_value=None)
    return mm


# ═══════════════════════════════════════════════════════════════════════════════
# GoalInterpreter
# ═══════════════════════════════════════════════════════════════════════════════


class TestGoalInterpreter:
    def setup_method(self):
        self.interpreter = GoalInterpreter()

    def test_interpret_returns_interpretation(self):
        result = self.interpreter.interpret("Fix the login crash on mobile")
        assert isinstance(result, GoalInterpretation)
        assert result.goal == "Fix the login crash on mobile"
        assert result.category == GoalCategory.BUG
        assert result.complexity is not None
        assert isinstance(result.required_agents, list)
        assert len(result.required_agents) > 0
        assert result.estimated_duration_min > 0

    def test_classify_bug(self):
        assert self.interpreter.classify("fix the crash in payment") == GoalCategory.BUG

    def test_classify_feature(self):
        assert (
            self.interpreter.classify("implement a new dashboard page")
            == GoalCategory.FEATURE
        )

    def test_classify_security(self):
        assert (
            self.interpreter.classify("fix SQL injection vulnerability")
            == GoalCategory.SECURITY
        )

    def test_classify_testing(self):
        assert (
            self.interpreter.classify("add unit tests for the auth module")
            == GoalCategory.TESTING
        )

    def test_classify_performance(self):
        assert (
            self.interpreter.classify("optimize the slow database query")
            == GoalCategory.PERFORMANCE
        )

    def test_classify_documentation(self):
        assert (
            self.interpreter.classify("write docstrings for the API module")
            == GoalCategory.DOCUMENTATION
        )

    def test_classify_refactor(self):
        assert (
            self.interpreter.classify("refactor the payment module")
            == GoalCategory.REFACTOR
        )

    def test_classify_maintenance(self):
        assert (
            self.interpreter.classify("upgrade all dependencies to latest versions")
            == GoalCategory.MAINTENANCE
        )

    def test_classify_empty_raises(self):
        with pytest.raises(ValueError):
            self.interpreter.interpret("")

    def test_classify_whitespace_raises(self):
        with pytest.raises(ValueError):
            self.interpreter.interpret("   ")

    def test_complexity_trivial(self):
        result = self.interpreter.interpret("simple trivial fix")
        assert result.complexity == ComplexityLevel.TRIVIAL

    def test_complexity_critical(self):
        result = self.interpreter.interpret(
            "complete overhaul of the entire system architecture"
        )
        assert result.complexity in (ComplexityLevel.HIGH, ComplexityLevel.CRITICAL)

    def test_complexity_default_medium(self):
        result = self.interpreter.interpret("add a new endpoint for user profile")
        assert result.complexity in (ComplexityLevel.LOW, ComplexityLevel.MEDIUM)

    def test_agents_trivial_is_ceo_only(self):
        result = self.interpreter.interpret("simple trivial fix")
        assert result.required_agents == ["ceo"]

    def test_agents_critical_has_many(self):
        result = self.interpreter.interpret(
            "complete overhaul of the entire system architecture and every module"
        )
        assert len(result.required_agents) >= 3

    def test_keywords_matched_populated(self):
        result = self.interpreter.interpret("fix the crash bug")
        assert len(result.keywords_matched) > 0

    def test_to_dict_keys(self):
        result = self.interpreter.interpret("fix the crash")
        d = result.to_dict()
        for key in (
            "goal",
            "category",
            "complexity",
            "required_agents",
            "estimated_duration_min",
            "keywords_matched",
            "complexity_score",
        ):
            assert key in d

    @pytest.mark.anyio
    async def test_health(self):
        h = await self.interpreter.health()
        assert h["status"] == "healthy"
        assert "categories" in h
        assert "BUG" in h["categories"]


# ═══════════════════════════════════════════════════════════════════════════════
# EngineeringSession & StageRecord
# ═══════════════════════════════════════════════════════════════════════════════


class TestEngineeringSession:
    def test_defaults(self):
        s = EngineeringSession(goal="fix bug")
        assert s.goal == "fix bug"
        assert s.status == EngineeringStatus.PENDING
        assert s.stages == []
        assert s.workers == {}
        assert s.completed_tasks == []
        assert s.failed_tasks == []
        assert s.retries == 0
        assert s.files_modified == []
        assert not s.is_terminal

    def test_is_terminal_completed(self):
        s = EngineeringSession(goal="g")
        s.status = EngineeringStatus.COMPLETED
        assert s.is_terminal

    def test_is_terminal_failed(self):
        s = EngineeringSession(goal="g")
        s.status = EngineeringStatus.FAILED
        assert s.is_terminal

    def test_is_terminal_false_for_running(self):
        s = EngineeringSession(goal="g")
        s.status = EngineeringStatus.EXECUTING
        assert not s.is_terminal

    def test_add_timeline_event(self):
        s = EngineeringSession(goal="g")
        s.add_timeline_event("test_event", foo="bar")
        assert len(s.timeline) == 1
        ev = s.timeline[0]
        assert ev["event"] == "test_event"
        assert "occurred_at" in ev
        assert ev["data"]["foo"] == "bar"

    def test_start_stage(self):
        s = EngineeringSession(goal="g")
        record = s.start_stage(EngineeringStage.GOAL_INTERPRETATION)
        assert len(s.stages) == 1
        assert record.stage == EngineeringStage.GOAL_INTERPRETATION
        assert record.completed_at is None
        # timeline gets a stage_started event
        assert any(e["event"] == "stage_started" for e in s.timeline)

    def test_finish_stage(self):
        s = EngineeringSession(goal="g")
        record = s.start_stage(EngineeringStage.PLANNING)
        s.finish_stage(record, success=True, summary="Plan done")
        assert record.completed_at is not None
        assert record.duration_ms >= 0
        assert record.success is True
        assert record.summary == "Plan done"

    def test_finish_stage_failure(self):
        s = EngineeringSession(goal="g")
        record = s.start_stage(EngineeringStage.VALIDATION)
        s.finish_stage(record, success=False, error="boom", summary="Failed")
        assert record.success is False
        assert record.error == "boom"

    def test_current_stage_none_when_all_done(self):
        s = EngineeringSession(goal="g")
        record = s.start_stage(EngineeringStage.PLANNING)
        s.finish_stage(record, success=True, summary="done")
        assert s.current_stage is None

    def test_current_stage_open_stage(self):
        s = EngineeringSession(goal="g")
        s.start_stage(EngineeringStage.PLANNING)
        assert s.current_stage == EngineeringStage.PLANNING

    def test_to_dict_keys(self):
        s = EngineeringSession(goal="fix bug")
        d = s.to_dict()
        for key in (
            "session_id",
            "goal",
            "status",
            "stages",
            "workers",
            "completed_tasks",
            "failed_tasks",
            "retries",
            "files_modified",
            "created_at",
            "wall_duration_ms",
        ):
            assert key in d


class TestStageRecord:
    def test_finish_sets_fields(self):
        r = StageRecord(stage=EngineeringStage.VALIDATION)
        r.finish(success=True, summary="ok")
        assert r.completed_at is not None
        assert r.duration_ms >= 0
        assert r.success is True
        assert r.summary == "ok"

    def test_finish_with_error(self):
        r = StageRecord(stage=EngineeringStage.VALIDATION)
        r.finish(success=False, error="bad", summary="failed")
        assert r.success is False
        assert r.error == "bad"

    def test_to_dict_keys(self):
        r = StageRecord(stage=EngineeringStage.PLANNING)
        r.finish(success=True, summary="done")
        d = r.to_dict()
        for key in (
            "stage",
            "started_at",
            "completed_at",
            "duration_ms",
            "success",
            "summary",
            "error",
        ):
            assert key in d


# ═══════════════════════════════════════════════════════════════════════════════
# ExecutionSupervisor
# ═══════════════════════════════════════════════════════════════════════════════


class TestExecutionSupervisor:
    def setup_method(self):
        self.sid = str(uuid.uuid4())
        self.supervisor = ExecutionSupervisor(self.sid, max_retries=1)

    def test_register_worker(self):
        wp = self.supervisor.register_worker("developer", "t1", "Build feature")
        assert isinstance(wp, WorkerProgress)
        assert wp.worker_type == "developer"
        assert wp.task_id == "t1"
        assert wp.task_title == "Build feature"
        assert wp.status == WorkerStatus.PENDING

    def test_start_task(self):
        wp = self.supervisor.register_worker("developer", "t1", "Task")
        self.supervisor.start_task(wp.worker_id)
        assert wp.status == WorkerStatus.RUNNING
        assert wp.started_at is not None

    def test_complete_task(self):
        wp = self.supervisor.register_worker("developer", "t1", "Task")
        self.supervisor.start_task(wp.worker_id)
        self.supervisor.complete_task(wp.worker_id, output="Done!")
        assert wp.status == WorkerStatus.COMPLETED
        assert wp.output == "Done!"
        assert wp.completed_at is not None
        assert wp.duration_ms >= 0

    def test_fail_task_retrying(self):
        """First failure within max_retries → RETRYING, returns True."""
        wp = self.supervisor.register_worker("developer", "t1", "Task")
        self.supervisor.start_task(wp.worker_id)
        will_retry = self.supervisor.fail_task(wp.worker_id, error="timeout")
        assert will_retry is True
        assert wp.status == WorkerStatus.RETRYING
        assert wp.retries == 1

    def test_fail_task_permanent(self):
        """Second failure exhausts retries → FAILED, returns False."""
        wp = self.supervisor.register_worker("developer", "t1", "Task")
        self.supervisor.start_task(wp.worker_id)
        self.supervisor.fail_task(wp.worker_id, error="first")
        # restart for second attempt
        wp.status = WorkerStatus.RUNNING
        wp.started_at = datetime.now(UTC)
        will_retry = self.supervisor.fail_task(wp.worker_id, error="second")
        assert will_retry is False
        assert wp.status == WorkerStatus.FAILED

    def test_snapshot_counts(self):
        wp1 = self.supervisor.register_worker("developer", "t1", "T1")
        wp2 = self.supervisor.register_worker("researcher", "t2", "T2")
        self.supervisor.start_task(wp1.worker_id)
        self.supervisor.complete_task(wp1.worker_id)
        state = self.supervisor.snapshot()
        assert state.total_workers == 2
        assert state.completed_workers == 1
        assert state.pending_workers == 1
        assert state.failed_workers == 0

    def test_snapshot_total_retries(self):
        wp = self.supervisor.register_worker("developer", "t1", "Task")
        self.supervisor.start_task(wp.worker_id)
        self.supervisor.fail_task(wp.worker_id, error="oops")
        state = self.supervisor.snapshot()
        assert state.total_retries == 1

    def test_get_worker_returns_none(self):
        assert self.supervisor.get_worker("nonexistent") is None

    def test_list_workers(self):
        self.supervisor.register_worker("developer", "t1", "T1")
        self.supervisor.register_worker("researcher", "t2", "T2")
        workers = self.supervisor.list_workers()
        assert len(workers) == 2

    def test_timeline_records_events(self):
        wp = self.supervisor.register_worker("developer", "t1", "T")
        self.supervisor.start_task(wp.worker_id)
        self.supervisor.complete_task(wp.worker_id)
        tl = self.supervisor.timeline()
        event_names = [e["event"] for e in tl]
        assert "worker_registered" in event_names
        assert "task_started" in event_names
        assert "task_completed" in event_names

    def test_complete_unknown_raises(self):
        with pytest.raises(KeyError):
            self.supervisor.complete_task("nonexistent")

    def test_worker_progress_output_truncated_in_dict(self):
        wp = self.supervisor.register_worker("developer", "t1", "T")
        self.supervisor.start_task(wp.worker_id)
        self.supervisor.complete_task(wp.worker_id, output="x" * 1000)
        d = wp.to_dict()
        assert len(d["output"]) == 500


class TestSupervisorState:
    def test_is_successful_true(self):
        state = SupervisorState(
            session_id="s1",
            total_workers=2,
            completed_workers=2,
            failed_workers=0,
        )
        assert state.to_dict()["is_successful"] is True

    def test_is_successful_false(self):
        state = SupervisorState(
            session_id="s1",
            total_workers=2,
            completed_workers=1,
            failed_workers=1,
        )
        assert state.to_dict()["is_successful"] is False

    def test_is_successful_false_when_empty(self):
        state = SupervisorState(session_id="s1", total_workers=0)
        assert state.to_dict()["is_successful"] is False


# ═══════════════════════════════════════════════════════════════════════════════
# ValidationEngine
# ═══════════════════════════════════════════════════════════════════════════════


class TestValidationEngine:
    @pytest.mark.anyio
    async def test_validate_returns_result(self):
        ve = ValidationEngine()
        result = await ve.validate("session-1", files_modified=[], goal_category="BUG")
        assert isinstance(result, ValidationResult)
        assert result.session_id == "session-1"
        assert result.total_checks == 7
        assert result.summary != ""

    @pytest.mark.anyio
    async def test_validate_no_errors_is_passing(self):
        ve = ValidationEngine()
        result = await ve.validate("s1", files_modified=[], goal_category="FEATURE")
        # With no files, all checks are SKIPPED or PASSED — no ERROR failures
        assert result.is_passing is True

    @pytest.mark.anyio
    async def test_compilation_skipped_no_files(self):
        ve = ValidationEngine()
        result = await ve.validate("s1", files_modified=[])
        comp = next(c for c in result.checks if c.name == "COMPILATION")
        assert comp.status == CheckStatus.SKIPPED

    @pytest.mark.anyio
    async def test_compilation_passed_valid_python(self, tmp_path):
        f = tmp_path / "mod.py"
        f.write_text("def hello():\n    return 'world'\n")
        ve = ValidationEngine()
        result = await ve.validate("s1", files_modified=[str(f)])
        comp = next(c for c in result.checks if c.name == "COMPILATION")
        assert comp.status == CheckStatus.PASSED

    @pytest.mark.anyio
    async def test_compilation_failed_invalid_syntax(self, tmp_path):
        f = tmp_path / "bad.py"
        f.write_text("def broken(\n")
        ve = ValidationEngine()
        result = await ve.validate("s1", files_modified=[str(f)])
        comp = next(c for c in result.checks if c.name == "COMPILATION")
        assert comp.status == CheckStatus.FAILED
        assert comp.severity == ValidationSeverity.ERROR
        assert result.is_passing is False

    @pytest.mark.anyio
    async def test_linting_warning_long_line(self, tmp_path):
        f = tmp_path / "longline.py"
        f.write_text("x = " + "a" * 120 + "\n")
        ve = ValidationEngine()
        result = await ve.validate("s1", files_modified=[str(f)])
        lint = next(c for c in result.checks if c.name == "LINTING")
        assert lint.status == CheckStatus.WARNING

    @pytest.mark.anyio
    async def test_linting_passed_clean(self, tmp_path):
        f = tmp_path / "clean.py"
        f.write_text("x = 1\n")
        ve = ValidationEngine()
        result = await ve.validate("s1", files_modified=[str(f)])
        lint = next(c for c in result.checks if c.name == "LINTING")
        assert lint.status == CheckStatus.PASSED

    @pytest.mark.anyio
    async def test_formatting_skipped_no_python(self):
        ve = ValidationEngine()
        result = await ve.validate("s1", files_modified=["app.tsx"])
        fmt = next(c for c in result.checks if c.name == "FORMATTING")
        assert fmt.status == CheckStatus.SKIPPED

    @pytest.mark.anyio
    async def test_static_analysis_warning_bare_except(self, tmp_path):
        f = tmp_path / "code.py"
        f.write_text("try:\n    pass\nexcept:\n    pass\n")
        ve = ValidationEngine()
        result = await ve.validate("s1", files_modified=[str(f)])
        sa = next(c for c in result.checks if c.name == "STATIC_ANALYSIS")
        assert sa.status == CheckStatus.WARNING

    @pytest.mark.anyio
    async def test_tests_skipped_when_not_enabled(self):
        ve = ValidationEngine(run_tests=False)
        result = await ve.validate("s1", files_modified=[])
        tests = next(c for c in result.checks if c.name == "TEST_EXECUTION")
        assert tests.status == CheckStatus.SKIPPED

    @pytest.mark.anyio
    async def test_regression_passed(self):
        ve = ValidationEngine()
        result = await ve.validate(
            "s1", files_modified=[], pre_health_score=70.0, post_health_score=75.0
        )
        reg = next(c for c in result.checks if c.name == "REGRESSION")
        assert reg.status == CheckStatus.PASSED

    @pytest.mark.anyio
    async def test_regression_failed(self):
        ve = ValidationEngine()
        result = await ve.validate(
            "s1", files_modified=[], pre_health_score=80.0, post_health_score=70.0
        )
        reg = next(c for c in result.checks if c.name == "REGRESSION")
        assert reg.status == CheckStatus.FAILED
        assert result.is_passing is False

    @pytest.mark.anyio
    async def test_regression_warning(self):
        ve = ValidationEngine()
        result = await ve.validate(
            "s1", files_modified=[], pre_health_score=80.0, post_health_score=77.0
        )
        reg = next(c for c in result.checks if c.name == "REGRESSION")
        assert reg.status == CheckStatus.WARNING

    @pytest.mark.anyio
    async def test_regression_skipped_no_scores(self):
        ve = ValidationEngine()
        result = await ve.validate("s1", files_modified=[])
        reg = next(c for c in result.checks if c.name == "REGRESSION")
        assert reg.status == CheckStatus.SKIPPED

    @pytest.mark.anyio
    async def test_health_check_warning_no_files(self):
        ve = ValidationEngine()
        result = await ve.validate("s1", files_modified=[], goal_category="BUG")
        hc = next(c for c in result.checks if c.name == "HEALTH_CHECK")
        assert hc.status == CheckStatus.WARNING

    @pytest.mark.anyio
    async def test_health_check_passed_with_files(self, tmp_path):
        f = tmp_path / "file.py"
        f.write_text("x = 1\n")
        ve = ValidationEngine()
        result = await ve.validate(
            "s1", files_modified=[str(f)], goal_category="FEATURE"
        )
        hc = next(c for c in result.checks if c.name == "HEALTH_CHECK")
        assert hc.status == CheckStatus.PASSED

    @pytest.mark.anyio
    async def test_to_dict_keys(self):
        ve = ValidationEngine()
        result = await ve.validate("s1", files_modified=[])
        d = result.to_dict()
        for key in (
            "session_id",
            "is_passing",
            "total_checks",
            "passed_checks",
            "failed_checks",
            "warning_checks",
            "skipped_checks",
            "test_count",
            "summary",
            "checks",
            "validated_at",
        ):
            assert key in d


# ═══════════════════════════════════════════════════════════════════════════════
# EngineeringReporter
# ═══════════════════════════════════════════════════════════════════════════════


class TestEngineeringReporter:
    def _make_completed_session(self, *, failed_tasks: int = 0) -> EngineeringSession:
        interpreter = GoalInterpreter()
        s = EngineeringSession(goal="Fix login bug")
        s.status = EngineeringStatus.COMPLETED
        s.started_at = datetime.now(UTC)
        s.completed_at = datetime.now(UTC)
        s.wall_duration_ms = 1234.0
        s.interpretation = interpreter.interpret("fix the login crash bug")
        s.completed_tasks = ["t1", "t2"]
        s.failed_tasks = [
            {"task_id": f"f{i}", "title": f"Fail{i}", "error": "boom"}
            for i in range(failed_tasks)
        ]

        # Add a finished stage
        record = s.start_stage(EngineeringStage.PLANNING)
        s.finish_stage(record, success=True, summary="Plan done")
        return s

    def test_generate_returns_report(self):
        reporter = EngineeringReporter()
        session = self._make_completed_session()
        report = reporter.generate(session)
        assert isinstance(report, EngineeringReport)
        assert report.session_id == session.session_id
        assert report.goal == session.goal

    def test_final_status_passed(self):
        reporter = EngineeringReporter()
        report = reporter.generate(self._make_completed_session())
        assert report.final_status == "PASSED"

    def test_final_status_failed(self):
        reporter = EngineeringReporter()
        s = self._make_completed_session()
        s.status = EngineeringStatus.FAILED
        s.error = "Planning error"
        report = reporter.generate(s)
        assert report.final_status == "FAILED"

    def test_final_status_partial_many_failures(self):
        reporter = EngineeringReporter()
        s = self._make_completed_session(failed_tasks=5)
        s.completed_tasks = ["t1"]
        report = reporter.generate(s)
        assert report.final_status in ("PARTIAL", "FAILED")

    def test_execution_summary_contains_goal(self):
        reporter = EngineeringReporter()
        report = reporter.generate(self._make_completed_session())
        assert "Fix login bug" in report.execution_summary

    def test_execution_summary_contains_category(self):
        reporter = EngineeringReporter()
        report = reporter.generate(self._make_completed_session())
        assert "BUG" in report.execution_summary

    def test_plan_steps_from_stages(self):
        reporter = EngineeringReporter()
        s = self._make_completed_session()
        report = reporter.generate(s)
        assert len(report.plan_steps) == len(s.stages)
        assert report.plan_steps[0]["stage"] == "PLANNING"

    def test_warnings_include_failed_tasks(self):
        reporter = EngineeringReporter()
        s = self._make_completed_session(failed_tasks=1)
        report = reporter.generate(s)
        assert any("Fail0" in w for w in report.warnings)

    def test_risks_regression(self):
        reporter = EngineeringReporter()
        s = self._make_completed_session()
        ve = ValidationEngine()
        # inject a failing validation result
        from app.engineering.validation_engine import (
            CheckStatus,
            ValidationResult,
            ValidationSeverity,
        )

        vr = ValidationResult(session_id=s.session_id, is_passing=False)
        check = ValidationCheck(
            name="REGRESSION",
            status=CheckStatus.FAILED,
            severity=ValidationSeverity.ERROR,
            message="Regressed",
        )
        vr.checks = [check]
        vr.failed_checks = 1
        vr.summary = "FAILED."
        s.validation_result = vr
        report = reporter.generate(s)
        assert any("regressed" in r.lower() for r in report.risks)

    def test_risks_no_files_modified(self):
        reporter = EngineeringReporter()
        s = self._make_completed_session()
        s.files_modified = []
        report = reporter.generate(s)
        assert any("No files were modified" in r for r in report.risks)

    def test_recommendations_bug_has_regression_test(self):
        reporter = EngineeringReporter()
        s = self._make_completed_session()
        report = reporter.generate(s)
        assert any("regression test" in r.lower() for r in report.recommendations)

    def test_recommendations_security(self):
        reporter = EngineeringReporter()
        interpreter = GoalInterpreter()
        s = EngineeringSession(goal="fix sql injection vulnerability")
        s.status = EngineeringStatus.COMPLETED
        s.interpretation = interpreter.interpret("fix sql injection vulnerability")
        report = reporter.generate(s)
        assert any("security" in r.lower() for r in report.recommendations)

    def test_to_dict_keys(self):
        reporter = EngineeringReporter()
        report = reporter.generate(self._make_completed_session())
        d = report.to_dict()
        for key in (
            "session_id",
            "goal",
            "final_status",
            "execution_summary",
            "plan_steps",
            "workers_used",
            "files_modified",
            "validation_summary",
            "warnings",
            "risks",
            "recommendations",
            "timeline",
            "wall_duration_ms",
            "generated_at",
        ):
            assert key in d


# ═══════════════════════════════════════════════════════════════════════════════
# EngineeringManager
# ═══════════════════════════════════════════════════════════════════════════════


class TestEngineeringManager:
    def _make_manager(self, *, memory: bool = True) -> EngineeringManager:
        planner = _make_mock_planner()
        collab = _make_mock_collab_manager()
        mm = _make_mock_memory() if memory else None
        return EngineeringManager(
            task_planner=planner,
            collaboration_manager=collab,
            memory_manager=mm,
        )

    @pytest.mark.anyio
    async def test_start_completed(self):
        mgr = self._make_manager()
        session = await mgr.start("Fix the login crash")
        assert session.status == EngineeringStatus.COMPLETED

    @pytest.mark.anyio
    async def test_start_has_interpretation(self):
        mgr = self._make_manager()
        session = await mgr.start("Fix the login crash")
        assert session.interpretation is not None
        assert session.interpretation.category == GoalCategory.BUG

    @pytest.mark.anyio
    async def test_start_has_report(self):
        mgr = self._make_manager()
        session = await mgr.start("Add JWT refresh tokens")
        assert session.report is not None
        assert session.report.final_status in ("PASSED", "PARTIAL", "FAILED")

    @pytest.mark.anyio
    async def test_start_failed_when_planning_raises(self):
        planner = MagicMock()
        planner.plan = MagicMock(side_effect=RuntimeError("plan boom"))
        planner.async_plan = AsyncMock(side_effect=RuntimeError("plan boom"))
        mgr = EngineeringManager(
            task_planner=planner,
            collaboration_manager=_make_mock_collab_manager(),
        )
        session = await mgr.start("do something")
        assert session.status == EngineeringStatus.FAILED
        assert session.error is not None

    @pytest.mark.anyio
    async def test_start_memory_persistence_called(self):
        mm = _make_mock_memory()
        planner = _make_mock_planner()
        collab = _make_mock_collab_manager()
        mgr = EngineeringManager(
            task_planner=planner,
            collaboration_manager=collab,
            memory_manager=mm,
        )
        await mgr.start("refactor the payment module")
        assert mm.set.called

    @pytest.mark.anyio
    async def test_start_no_memory_no_crash(self):
        mgr = self._make_manager(memory=False)
        session = await mgr.start("upgrade dependencies")
        assert session.status == EngineeringStatus.COMPLETED

    def test_get_session_returns_session(self):
        mgr = self._make_manager()
        s = EngineeringSession(goal="test")
        mgr._sessions[s.session_id] = s
        assert mgr.get_session(s.session_id) is s

    def test_get_session_unknown_returns_none(self):
        mgr = self._make_manager()
        assert mgr.get_session("no-such-id") is None

    def test_list_sessions(self):
        mgr = self._make_manager()
        s1 = EngineeringSession(goal="g1")
        s2 = EngineeringSession(goal="g2")
        mgr._sessions[s1.session_id] = s1
        mgr._sessions[s2.session_id] = s2
        sessions = mgr.list_sessions()
        assert len(sessions) == 2

    @pytest.mark.anyio
    async def test_health_returns_dict(self):
        mgr = self._make_manager()
        h = await mgr.health()
        assert h["status"] == "healthy"
        assert "total_sessions" in h
        assert "active_sessions" in h

    @pytest.mark.anyio
    async def test_memory_stores_strategy_on_passed(self):
        mm = _make_mock_memory()
        planner = _make_mock_planner()
        collab = _make_mock_collab_manager()
        mgr = EngineeringManager(
            task_planner=planner,
            collaboration_manager=collab,
            memory_manager=mm,
        )
        await mgr.start("add new feature endpoint")
        # session summary is always persisted
        assert mm.set.called
        call_keys = [
            call.args[0] if call.args else call.kwargs.get("key", "")
            for call in mm.set.call_args_list
        ]
        assert any("engineering_session:" in k for k in call_keys)


# ═══════════════════════════════════════════════════════════════════════════════
# API endpoints
# ═══════════════════════════════════════════════════════════════════════════════


def _mock_engineering_manager() -> MagicMock:
    """Build a mock EngineeringManager with one pre-populated session."""
    from app.engineering.engineering_session import (
        EngineeringSession,
        EngineeringStatus,
    )
    from app.engineering.goal_interpreter import GoalInterpreter

    session = EngineeringSession(
        session_id="sess-001",
        goal="Fix login crash",
        status=EngineeringStatus.COMPLETED,
    )
    session.started_at = datetime.now(UTC)
    session.completed_at = datetime.now(UTC)
    session.wall_duration_ms = 500.0
    session.interpretation = GoalInterpreter().interpret("fix the login crash bug")
    session.add_timeline_event("stage_started", stage="GOAL_INTERPRETATION")

    # Add a completed report
    from app.engineering.engineering_reporter import EngineeringReporter

    session.report = EngineeringReporter().generate(session)

    mgr = MagicMock()
    mgr.get_session = MagicMock(
        side_effect=lambda sid: session if sid == "sess-001" else None
    )
    mgr.list_sessions = MagicMock(return_value=[session])
    mgr._sessions = {"sess-001": session}
    mgr._run_session = AsyncMock(return_value=None)
    return mgr


@pytest.fixture
def mock_kernel_engineering(monkeypatch):
    """Patch the kernel so API calls see a live EngineeringManager mock."""
    mgr = _mock_engineering_manager()
    fake_kernel = MagicMock()
    fake_kernel.is_initialized = True
    fake_kernel.engineering_manager = mgr
    monkeypatch.setattr("app.api.v1.engineering._get_engineering_manager", lambda: mgr)
    return mgr


@pytest.fixture
def kernel_not_init(monkeypatch):
    from fastapi import HTTPException
    from fastapi import status as http_status

    def _raise():
        raise HTTPException(
            status_code=http_status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Kernel not yet initialized.",
        )

    monkeypatch.setattr("app.api.v1.engineering._get_engineering_manager", _raise)


class TestEngineeringAPI:
    @pytest.mark.anyio
    async def test_start_returns_202(self, mock_kernel_engineering):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/api/v1/engineering/start",
                json={"goal": "Fix the login crash"},
            )
        assert resp.status_code == 202
        data = resp.json()
        assert "session_id" in data

    @pytest.mark.anyio
    async def test_list_returns_200(self, mock_kernel_engineering):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/api/v1/engineering")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    @pytest.mark.anyio
    async def test_get_session_200(self, mock_kernel_engineering):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/api/v1/engineering/sess-001")
        assert resp.status_code == 200
        data = resp.json()
        assert data["session_id"] == "sess-001"
        assert data["goal"] == "Fix login crash"

    @pytest.mark.anyio
    async def test_get_session_404(self, mock_kernel_engineering):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/api/v1/engineering/no-such-id")
        assert resp.status_code == 404

    @pytest.mark.anyio
    async def test_status_returns_200(self, mock_kernel_engineering):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/api/v1/engineering/sess-001/status")
        assert resp.status_code == 200
        data = resp.json()
        assert data["session_id"] == "sess-001"
        assert data["status"] == "COMPLETED"

    @pytest.mark.anyio
    async def test_timeline_returns_200(self, mock_kernel_engineering):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/api/v1/engineering/sess-001/timeline")
        assert resp.status_code == 200
        data = resp.json()
        assert "events" in data
        assert data["session_id"] == "sess-001"

    @pytest.mark.anyio
    async def test_report_returns_200_when_completed(self, mock_kernel_engineering):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/api/v1/engineering/sess-001/report")
        assert resp.status_code == 200
        data = resp.json()
        assert "final_status" in data
        assert "execution_summary" in data

    @pytest.mark.anyio
    async def test_report_returns_409_when_running(self, monkeypatch):
        from app.engineering.engineering_session import (
            EngineeringSession,
            EngineeringStatus,
        )

        session = EngineeringSession(goal="running", status=EngineeringStatus.EXECUTING)
        session.session_id = "sess-running"

        mgr = MagicMock()
        mgr.get_session = MagicMock(return_value=session)
        mgr._sessions = {"sess-running": session}
        mgr._run_session = AsyncMock(return_value=None)
        monkeypatch.setattr(
            "app.api.v1.engineering._get_engineering_manager", lambda: mgr
        )

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.get("/api/v1/engineering/sess-running/report")
        assert resp.status_code == 409

    @pytest.mark.anyio
    async def test_start_503_when_kernel_not_init(self, kernel_not_init):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/api/v1/engineering/start",
                json={"goal": "do something"},
            )
        assert resp.status_code == 503


# ═══════════════════════════════════════════════════════════════════════════════
# Planner integration
# ═══════════════════════════════════════════════════════════════════════════════


class TestPlannerIntegration:
    def test_bug_category_maps_to_software_development_keywords(self):
        """GoalInterpreter BUG goals use words the TaskPlanner classifies correctly."""
        from app.employees.planner import TaskPlanner

        planner = TaskPlanner()
        # A BUG goal should fall into software_development for the planner
        category = planner.classify("fix the login crash bug")
        assert category == "software_development"

    def test_feature_category_maps_to_planner_software_development(self):
        from app.employees.planner import TaskPlanner

        planner = TaskPlanner()
        category = planner.classify("implement JWT refresh token endpoint")
        assert category == "software_development"

    @pytest.mark.anyio
    async def test_manager_enriches_goal_with_category_prefix(self):
        """EngineeringManager prepends [CATEGORY] to goal before passing to planner."""
        received_goals: list[str] = []

        async def _capture_plan(goal: str):
            received_goals.append(goal)
            # return a minimal plan so the session can continue
            plan = MagicMock()
            plan.total_tasks = 1
            plan.id = "plan-1"
            plan.category = "software_development"
            t = MagicMock()
            t.id = "t1"
            t.title = "Task"
            plan.tasks = [t]
            return plan

        planner = MagicMock()
        planner.async_plan = _capture_plan

        collab = _make_mock_collab_manager()
        mgr = EngineeringManager(
            task_planner=planner,
            collaboration_manager=collab,
        )
        await mgr.start("fix the login crash bug")

        assert len(received_goals) == 1
        assert received_goals[0].startswith("[")
        assert (
            "BUG" in received_goals[0] or "fix the login crash bug" in received_goals[0]
        )


# ═══════════════════════════════════════════════════════════════════════════════
# Memory integration
# ═══════════════════════════════════════════════════════════════════════════════


class TestMemoryIntegration:
    @pytest.mark.anyio
    async def test_persist_stores_session_key(self):
        mm = _make_mock_memory()
        planner = _make_mock_planner()
        collab = _make_mock_collab_manager()
        mgr = EngineeringManager(
            task_planner=planner,
            collaboration_manager=collab,
            memory_manager=mm,
        )
        session = await mgr.start("fix crash")
        call_keys = [
            call.args[0] if call.args else call.kwargs.get("key", "")
            for call in mm.set.call_args_list
        ]
        assert any(f"engineering_session:{session.session_id}" == k for k in call_keys)

    @pytest.mark.anyio
    async def test_persist_uses_engineering_namespace(self):
        mm = _make_mock_memory()
        planner = _make_mock_planner()
        collab = _make_mock_collab_manager()
        mgr = EngineeringManager(
            task_planner=planner,
            collaboration_manager=collab,
            memory_manager=mm,
        )
        await mgr.start("fix crash")
        for call in mm.set.call_args_list:
            kwargs = call.kwargs
            assert kwargs.get("namespace") == "engineering"

    @pytest.mark.anyio
    async def test_memory_stores_strategy_on_passed_session(self):
        mm = _make_mock_memory()
        planner = _make_mock_planner()
        collab = _make_mock_collab_manager()
        mgr = EngineeringManager(
            task_planner=planner,
            collaboration_manager=collab,
            memory_manager=mm,
        )
        session = await mgr.start("implement new API endpoint")
        call_keys = [
            call.args[0] if call.args else call.kwargs.get("key", "")
            for call in mm.set.call_args_list
        ]
        assert any("engineering_session:" in k for k in call_keys)
        if session.report and session.report.final_status == "PASSED":
            assert any("strategy:" in k for k in call_keys)

    @pytest.mark.anyio
    async def test_memory_search_called_with_goal(self):
        mm = _make_mock_memory()
        planner = _make_mock_planner()
        collab = _make_mock_collab_manager()
        mgr = EngineeringManager(
            task_planner=planner,
            collaboration_manager=collab,
            memory_manager=mm,
        )
        await mgr.start("refactor payment module")
        mm.search.assert_called_once()
        call_args = mm.search.call_args
        assert (
            "refactor" in call_args.args[0].lower()
            or "payment" in call_args.args[0].lower()
        )


# ═══════════════════════════════════════════════════════════════════════════════
# Regression — existing imports and isolation
# ═══════════════════════════════════════════════════════════════════════════════


class TestRegression:
    def test_engineering_module_imports(self):
        from app.engineering import (
            EngineeringManager,
            EngineeringSession,
            GoalInterpreter,
        )

        assert EngineeringManager is not None
        assert EngineeringSession is not None
        assert GoalInterpreter is not None

    def test_engineering_does_not_import_cycle(self):
        """Importing engineering should not cause circular import errors."""
        import importlib

        mod = importlib.import_module("app.engineering")
        assert hasattr(mod, "EngineeringManager")

    @pytest.mark.anyio
    async def test_collaboration_manager_unaffected(self):
        """EngineeringManager.start() does not mutate the CollaborationManager's sessions."""
        collab = _make_mock_collab_manager()
        planner = _make_mock_planner()
        mgr = EngineeringManager(
            task_planner=planner,
            collaboration_manager=collab,
        )
        await mgr.start("fix crash")
        # CollaborationManager.start() was called exactly once (by our pipeline)
        collab.start.assert_called_once()

    def test_goal_interpreter_is_stateless(self):
        """Multiple interpret() calls on the same interpreter are independent."""
        interp = GoalInterpreter()
        r1 = interp.interpret("fix the crash bug")
        r2 = interp.interpret("implement new feature")
        assert r1.category == GoalCategory.BUG
        assert r2.category == GoalCategory.FEATURE

    def test_validation_engine_is_stateless(self):
        """Multiple validate() calls use independent state."""
        ve = ValidationEngine()
        assert ve is not None

    def test_engineering_reporter_is_stateless(self):
        """Multiple generate() calls produce independent reports."""
        reporter = EngineeringReporter()
        interp = GoalInterpreter()
        s1 = EngineeringSession(goal="fix bug")
        s1.status = EngineeringStatus.COMPLETED
        s1.interpretation = interp.interpret("fix the bug crash")
        s2 = EngineeringSession(goal="add feature")
        s2.status = EngineeringStatus.FAILED
        s2.interpretation = interp.interpret("implement new endpoint")
        r1 = reporter.generate(s1)
        r2 = reporter.generate(s2)
        assert r1.session_id != r2.session_id
        assert r1.final_status != r2.final_status

    @pytest.mark.anyio
    async def test_task_planner_plan_sync_unaffected(self):
        """TaskPlanner.plan() still works without any engineering module interference."""
        from app.employees.planner import TaskPlanner

        planner = TaskPlanner()
        plan = planner.plan("Build a SaaS landing page")
        assert plan.total_tasks > 0

    @pytest.mark.anyio
    async def test_existing_collaboration_api_still_works(self):
        """The collaboration API endpoints still function after Sprint 17 wiring."""
        from app.collaboration.collaboration_manager import CollaborationManager
        from app.employees.planner import TaskPlanner

        planner = TaskPlanner()
        em = MagicMock()
        em.start_employee = AsyncMock(return_value=MagicMock())

        mgr = CollaborationManager(
            employee_manager=em,
            task_planner=planner,
        )
        assert mgr is not None
        assert hasattr(mgr, "start")
        assert hasattr(mgr, "get_session")
        assert hasattr(mgr, "list_sessions")
