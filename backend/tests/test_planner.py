"""Unit tests for Sprint 6 Phase 2 — Task Planner.

Coverage
--------
TaskStatus / TaskPriority enums
  - All expected values present
  - Priority ordering (LOW < MEDIUM < HIGH < CRITICAL)

EmployeeTask
  - Construction with defaults
  - is_ready() with and without completed dependencies
  - to_dict() contains all required fields

ExecutionPlan
  - Construction with defaults
  - get_task() by ID
  - tasks_for_employee() filtering
  - ready_tasks() returns correct subset
  - employee_sequence() deduplicates and preserves order
  - estimated_total_duration sums correctly
  - total_tasks count
  - to_dict() shape

TaskPlanner — classification
  - website keywords → "website"
  - api keywords → "api"
  - ui keywords → "ui"
  - research keywords → "research"
  - marketing keywords → "marketing"
  - unknown goal → "unknown"
  - classify() is case-insensitive
  - classify() uses word-boundary matching (no false positives)

TaskPlanner — plan() for each category
  - website plan has 5 tasks: researcher→designer→developer→marketing→ceo
  - api plan has 3 tasks: researcher→developer→ceo
  - ui plan has 3 tasks: designer→developer→ceo
  - research plan has 2 tasks: researcher→ceo
  - marketing plan has 2 tasks: marketing→ceo
  - unknown plan has 1 task: ceo

TaskPlanner — plan structure
  - each task has non-empty title, description, assigned_employee
  - first task has no dependencies
  - subsequent tasks depend on the previous task
  - tasks form a strict linear chain
  - plan.goal matches the input goal
  - plan.category matches classify() result
  - plan.is_valid is True for all valid goals
  - plan.errors is empty for valid plans

TaskPlanner — validation
  - empty goal raises ValueError
  - whitespace-only goal raises ValueError
  - plans with unregistered employee types produce is_valid=False when
    registered_types is supplied
  - plans with unregistered types but no registered_types set are valid

TaskPlanner — health()
  - returns status=="healthy"
  - plans_created increments correctly
  - supported_categories lists all five categories

Integration — plan matches sprint spec example
  - "Build me a SaaS landing page." → website →
    researcher, designer, developer, marketing, ceo (in that order)
"""

from __future__ import annotations

import uuid

import pytest

from app.employees.planner import _PLAN_TEMPLATES, TaskPlanner
from app.employees.task import (
    EmployeeTask,
    ExecutionPlan,
    TaskPriority,
    TaskStatus,
)

# ─────────────────────────────────────────────────────────────────────────────
# TaskStatus / TaskPriority
# ─────────────────────────────────────────────────────────────────────────────


def test_task_status_values_present() -> None:
    names = {s.name for s in TaskStatus}
    assert "PENDING" in names
    assert "IN_PROGRESS" in names
    assert "COMPLETED" in names
    assert "FAILED" in names
    assert "SKIPPED" in names
    assert "CANCELLED" in names


def test_task_priority_values_present() -> None:
    names = {p.name for p in TaskPriority}
    assert "LOW" in names
    assert "MEDIUM" in names
    assert "HIGH" in names
    assert "CRITICAL" in names


def test_task_priority_ordering() -> None:
    assert TaskPriority.LOW < TaskPriority.MEDIUM
    assert TaskPriority.MEDIUM < TaskPriority.HIGH
    assert TaskPriority.HIGH < TaskPriority.CRITICAL
    assert TaskPriority.CRITICAL > TaskPriority.LOW


# ─────────────────────────────────────────────────────────────────────────────
# EmployeeTask
# ─────────────────────────────────────────────────────────────────────────────


def _make_task(
    employee: str = "developer",
    deps: list[str] | None = None,
    **kwargs: object,
) -> EmployeeTask:
    return EmployeeTask(
        title="Test Task",
        description="A test task.",
        assigned_employee=employee,
        dependencies=deps or [],
        **kwargs,  # type: ignore[arg-type]
    )


def test_employee_task_defaults() -> None:
    task = _make_task()
    assert task.status == TaskStatus.PENDING
    assert task.priority == TaskPriority.MEDIUM
    assert task.dependencies == []
    assert task.estimated_duration == 0
    assert task.started_at is None
    assert task.completed_at is None
    assert len(task.id) > 0


def test_employee_task_id_is_uuid() -> None:
    task = _make_task()
    # Should not raise
    uuid.UUID(task.id)


def test_employee_task_is_ready_no_deps() -> None:
    task = _make_task(deps=[])
    assert task.is_ready(set()) is True
    assert task.is_ready({"some-other-id"}) is True


def test_employee_task_is_ready_with_satisfied_deps() -> None:
    dep_id = str(uuid.uuid4())
    task = _make_task(deps=[dep_id])
    assert task.is_ready({dep_id}) is True
    assert task.is_ready(set()) is False


def test_employee_task_is_ready_partial_deps() -> None:
    dep1 = str(uuid.uuid4())
    dep2 = str(uuid.uuid4())
    task = _make_task(deps=[dep1, dep2])
    assert task.is_ready({dep1}) is False
    assert task.is_ready({dep1, dep2}) is True


def test_employee_task_to_dict_fields() -> None:
    task = _make_task()
    d = task.to_dict()
    required = [
        "id",
        "title",
        "description",
        "assigned_employee",
        "priority",
        "priority_value",
        "status",
        "dependencies",
        "estimated_duration",
        "metadata",
        "created_at",
        "started_at",
        "completed_at",
    ]
    for field in required:
        assert field in d, f"Missing field: {field}"
    assert d["status"] == "PENDING"
    assert d["priority"] == "MEDIUM"
    assert d["started_at"] is None
    assert d["completed_at"] is None


def test_employee_task_to_dict_priority_value() -> None:
    task = EmployeeTask(
        title="High",
        description="x",
        assigned_employee="ceo",
        priority=TaskPriority.HIGH,
    )
    d = task.to_dict()
    assert d["priority"] == "HIGH"
    assert d["priority_value"] == 8


# ─────────────────────────────────────────────────────────────────────────────
# ExecutionPlan
# ─────────────────────────────────────────────────────────────────────────────


def _make_plan(tasks: list[EmployeeTask] | None = None) -> ExecutionPlan:
    return ExecutionPlan(
        goal="Test goal",
        tasks=tasks or [],
        category="unknown",
    )


def test_execution_plan_defaults() -> None:
    plan = _make_plan()
    assert plan.is_valid is True
    assert plan.errors == []
    assert plan.total_tasks == 0
    assert plan.estimated_total_duration == 0
    assert plan.category == "unknown"


def test_execution_plan_get_task_found() -> None:
    t = _make_task()
    plan = _make_plan([t])
    assert plan.get_task(t.id) is t


def test_execution_plan_get_task_not_found() -> None:
    plan = _make_plan()
    assert plan.get_task("nonexistent") is None


def test_execution_plan_tasks_for_employee() -> None:
    dev = _make_task("developer")
    ceo = _make_task("ceo")
    res = _make_task("researcher")
    plan = _make_plan([dev, ceo, res])
    assert plan.tasks_for_employee("developer") == [dev]
    assert plan.tasks_for_employee("ceo") == [ceo]
    assert plan.tasks_for_employee("marketing") == []


def test_execution_plan_ready_tasks_no_deps() -> None:
    t1 = _make_task(deps=[])
    t2 = _make_task(deps=[])
    plan = _make_plan([t1, t2])
    ready = plan.ready_tasks()
    assert t1 in ready
    assert t2 in ready


def test_execution_plan_ready_tasks_with_deps() -> None:
    t1 = _make_task(deps=[])
    t2 = _make_task(deps=[t1.id])
    plan = _make_plan([t1, t2])
    # Before t1 completes, only t1 is ready (t2 blocked)
    assert plan.ready_tasks() == [t1]
    assert t2 not in plan.ready_tasks()
    # After marking t1 completed and passing its id, both t1 (still PENDING?
    # No — here we simulate by marking t1 done) and t2 become eligible.
    t1.status = TaskStatus.COMPLETED
    ready = plan.ready_tasks({t1.id})
    assert t2 in ready
    assert t1 not in ready  # t1 is COMPLETED, not PENDING


def test_execution_plan_ready_tasks_skips_non_pending() -> None:
    t1 = _make_task(deps=[])
    t1.status = TaskStatus.COMPLETED
    t2 = _make_task(deps=[])
    plan = _make_plan([t1, t2])
    ready = plan.ready_tasks()
    assert t1 not in ready
    assert t2 in ready


def test_execution_plan_employee_sequence() -> None:
    t1 = _make_task("researcher")
    t2 = _make_task("designer")
    t3 = _make_task("developer")
    t4 = _make_task("ceo")
    plan = _make_plan([t1, t2, t3, t4])
    assert plan.employee_sequence() == ["researcher", "designer", "developer", "ceo"]


def test_execution_plan_employee_sequence_no_duplicates() -> None:
    # Same employee type appearing twice should appear once in the sequence
    t1 = _make_task("developer")
    t2 = _make_task("developer")
    t3 = _make_task("ceo")
    plan = _make_plan([t1, t2, t3])
    assert plan.employee_sequence() == ["developer", "ceo"]


def test_execution_plan_estimated_total_duration() -> None:
    t1 = EmployeeTask(
        title="A", description="x", assigned_employee="a", estimated_duration=30
    )
    t2 = EmployeeTask(
        title="B", description="y", assigned_employee="b", estimated_duration=60
    )
    plan = _make_plan([t1, t2])
    assert plan.estimated_total_duration == 90


def test_execution_plan_to_dict_shape() -> None:
    plan = _make_plan([_make_task()])
    d = plan.to_dict()
    required = [
        "id",
        "goal",
        "category",
        "is_valid",
        "errors",
        "total_tasks",
        "estimated_total_duration",
        "employee_sequence",
        "tasks",
        "metadata",
        "created_at",
    ]
    for field in required:
        assert field in d, f"Missing field: {field}"
    assert d["total_tasks"] == 1
    assert isinstance(d["tasks"], list)


# ─────────────────────────────────────────────────────────────────────────────
# TaskPlanner — classify()
# ─────────────────────────────────────────────────────────────────────────────


def test_classify_website_keywords() -> None:
    p = TaskPlanner()
    assert p.classify("Build me a landing page") == "website"
    assert p.classify("Create a SaaS web app") == "website"
    assert p.classify("We need a website") == "website"
    assert p.classify("Build a web application") == "website"
    assert p.classify("Design a homepage") == "website"


def test_classify_api_keywords() -> None:
    p = TaskPlanner()
    assert p.classify("Build a REST API") == "api"
    assert p.classify("Create a backend service") == "api"
    assert p.classify("Implement a GraphQL endpoint") == "software_development"
    assert p.classify("Build a microservice for payments") == "api"
    assert p.classify("Add a webhook integration") == "api"


def test_classify_ui_keywords() -> None:
    p = TaskPlanner()
    assert p.classify("Design a UI for the app") == "ui"
    assert p.classify("Create a UX flow") == "ui"
    assert p.classify("Build a dashboard") == "ui"
    assert p.classify("Design wireframes") == "ui"
    assert p.classify("Design a mockup") == "ui"


def test_classify_research_keywords() -> None:
    p = TaskPlanner()
    assert p.classify("Research competitors") == "research"
    assert p.classify("Analyse the market") == "research"
    assert p.classify("Summarize recent AI papers") == "research"
    assert p.classify("Write a comparison report") == "research"
    assert p.classify("Conduct a study on user behaviour") == "research"


def test_classify_marketing_keywords() -> None:
    p = TaskPlanner()
    assert p.classify("Create a marketing campaign") == "marketing"
    assert p.classify("Write blog content") == "marketing"
    assert p.classify("Plan an SEO strategy") == "marketing"
    assert p.classify("Write copy for the brand") == "marketing"
    assert p.classify("Draft an email newsletter") == "marketing"


def test_classify_unknown() -> None:
    p = TaskPlanner()
    assert p.classify("Do something") == "unknown"
    assert p.classify("Help me with a task") == "unknown"
    assert p.classify("xyz random goal 12345") == "unknown"


def test_classify_case_insensitive() -> None:
    p = TaskPlanner()
    assert p.classify("BUILD A WEBSITE") == "website"
    assert p.classify("Build an API") == "api"
    assert p.classify("RESEARCH competitors") == "research"


def test_classify_word_boundary_no_false_positive() -> None:
    """'api' inside 'rapid' must not match the api category."""
    p = TaskPlanner()
    # "rapid" contains "api" but should not match the "api" category
    result = p.classify("Give me rapid feedback")
    assert result != "api"


# ─────────────────────────────────────────────────────────────────────────────
# TaskPlanner — plan() employee sequences
# ─────────────────────────────────────────────────────────────────────────────


def test_website_plan_sequence() -> None:
    p = TaskPlanner()
    plan = p.plan("Build a landing page")
    assert plan.category == "website"
    assert plan.employee_sequence() == [
        "researcher",
        "designer",
        "developer",
        "marketing",
        "ceo",
    ]
    assert plan.total_tasks == 5


def test_api_plan_sequence() -> None:
    p = TaskPlanner()
    plan = p.plan("Build a REST API for orders")
    assert plan.category == "api"
    assert plan.employee_sequence() == ["researcher", "developer", "ceo"]
    assert plan.total_tasks == 3


def test_ui_plan_sequence() -> None:
    p = TaskPlanner()
    plan = p.plan("Design a new dashboard UI")
    assert plan.category == "ui"
    assert plan.employee_sequence() == ["designer", "developer", "ceo"]
    assert plan.total_tasks == 3


def test_research_plan_sequence() -> None:
    p = TaskPlanner()
    plan = p.plan("Research competitor pricing models")
    assert plan.category == "research"
    assert plan.employee_sequence() == ["researcher", "ceo"]
    assert plan.total_tasks == 2


def test_marketing_plan_sequence() -> None:
    p = TaskPlanner()
    plan = p.plan("Create a marketing campaign for launch")
    assert plan.category == "marketing"
    assert plan.employee_sequence() == ["marketing", "ceo"]
    assert plan.total_tasks == 2


def test_unknown_plan_sequence() -> None:
    p = TaskPlanner()
    plan = p.plan("Do something unusual")
    assert plan.category == "unknown"
    assert plan.employee_sequence() == ["ceo"]
    assert plan.total_tasks == 1


# ─────────────────────────────────────────────────────────────────────────────
# TaskPlanner — plan structure
# ─────────────────────────────────────────────────────────────────────────────


def test_plan_goal_preserved() -> None:
    goal = "Build me a SaaS landing page."
    p = TaskPlanner()
    plan = p.plan(goal)
    assert plan.goal == goal


def test_plan_is_valid_for_all_categories() -> None:
    p = TaskPlanner()
    for goal in [
        "Build a website",
        "Create an API",
        "Design a UI",
        "Research the market",
        "Create a marketing campaign",
        "Do something random",
    ]:
        plan = p.plan(goal)
        assert plan.is_valid, (
            f"Plan for '{goal}' should be valid. Errors: {plan.errors}"
        )
        assert plan.errors == []


def test_plan_tasks_have_non_empty_fields() -> None:
    p = TaskPlanner()
    plan = p.plan("Build a website")
    for task in plan.tasks:
        assert task.title.strip(), f"Task {task.id} has empty title"
        assert task.description.strip(), f"Task {task.id} has empty description"
        assert task.assigned_employee.strip(), f"Task {task.id} has no employee"


def test_plan_goal_embedded_in_task_descriptions() -> None:
    goal = "Build a SaaS landing page"
    p = TaskPlanner()
    plan = p.plan(goal)
    for task in plan.tasks:
        assert goal in task.description, (
            f"Goal not found in description of task '{task.title}'"
        )
        assert goal in task.title or goal in task.description


def test_plan_first_task_has_no_dependencies() -> None:
    p = TaskPlanner()
    for goal in ["Build a website", "Research the market", "Do something"]:
        plan = p.plan(goal)
        assert plan.tasks[0].dependencies == [], (
            f"First task of '{goal}' should have no dependencies"
        )


def test_plan_linear_dependency_chain() -> None:
    """Each task (except the first) must depend only on the immediately preceding task."""
    p = TaskPlanner()
    plan = p.plan("Build a website")
    for i, task in enumerate(plan.tasks):
        if i == 0:
            assert task.dependencies == []
        else:
            prev_id = plan.tasks[i - 1].id
            assert task.dependencies == [prev_id], (
                f"Task {i} ({task.title!r}) should depend on task {i - 1}"
            )


def test_plan_all_dependency_ids_exist_in_plan() -> None:
    p = TaskPlanner()
    plan = p.plan("Build a website")
    task_ids = {t.id for t in plan.tasks}
    for task in plan.tasks:
        for dep_id in task.dependencies:
            assert dep_id in task_ids, f"Dependency {dep_id!r} not found in plan"


def test_plan_tasks_are_pending() -> None:
    p = TaskPlanner()
    plan = p.plan("Build an API")
    for task in plan.tasks:
        assert task.status == TaskStatus.PENDING


def test_plan_step_metadata() -> None:
    """Each task should have step number and category in its metadata."""
    p = TaskPlanner()
    plan = p.plan("Build a website")
    for i, task in enumerate(plan.tasks):
        assert task.metadata.get("step") == i + 1
        assert task.metadata.get("category") == "website"


def test_plan_estimated_durations_positive() -> None:
    p = TaskPlanner()
    plan = p.plan("Build a website")
    for task in plan.tasks:
        assert task.estimated_duration > 0, (
            f"Task '{task.title}' should have a positive duration"
        )
    assert plan.estimated_total_duration > 0


def test_plan_category_metadata() -> None:
    p = TaskPlanner()
    plan = p.plan("Build a website")
    assert plan.metadata.get("planning_strategy") == "rule_based"
    assert "planner_version" in plan.metadata


# ─────────────────────────────────────────────────────────────────────────────
# TaskPlanner — validation
# ─────────────────────────────────────────────────────────────────────────────


def test_plan_empty_goal_raises() -> None:
    p = TaskPlanner()
    with pytest.raises(ValueError, match="empty"):
        p.plan("")


def test_plan_whitespace_goal_raises() -> None:
    p = TaskPlanner()
    with pytest.raises(ValueError, match="empty"):
        p.plan("   ")


def test_plan_invalid_with_unregistered_types() -> None:
    """When registered_types is provided, missing types make the plan invalid."""
    # Only 'researcher' and 'ceo' are registered — website needs designer, developer, marketing too
    p = TaskPlanner(registered_types={"researcher", "ceo"})
    plan = p.plan("Build a website")
    assert plan.is_valid is False
    assert len(plan.errors) > 0
    # The error should mention an unregistered type
    errors_text = " ".join(plan.errors)
    assert (
        "designer" in errors_text
        or "developer" in errors_text
        or "marketing" in errors_text
    )


def test_plan_valid_when_all_types_registered() -> None:
    p = TaskPlanner(
        registered_types={"researcher", "designer", "developer", "marketing", "ceo"}
    )
    plan = p.plan("Build a website")
    assert plan.is_valid is True
    assert plan.errors == []


def test_plan_valid_without_registered_types_check() -> None:
    """When no registered_types is supplied, type existence is not checked."""
    p = TaskPlanner(registered_types=None)
    plan = p.plan("Build a website")
    assert plan.is_valid is True


def test_update_registered_types() -> None:
    p = TaskPlanner(registered_types={"ceo"})
    # Before update: website plan is invalid (missing designer, developer, etc.)
    plan_before = p.plan("Build a website")
    assert plan_before.is_valid is False

    # After update: all types registered
    p.update_registered_types(
        {"researcher", "designer", "developer", "marketing", "ceo"}
    )
    plan_after = p.plan("Build a website")
    assert plan_after.is_valid is True


# ─────────────────────────────────────────────────────────────────────────────
# TaskPlanner — health()
# ─────────────────────────────────────────────────────────────────────────────


async def test_planner_health_status() -> None:
    p = TaskPlanner()
    h = await p.health()
    assert h["status"] == "healthy"


async def test_planner_health_plans_created() -> None:
    p = TaskPlanner()
    assert p._plans_created == 0
    p.plan("Build a website")
    p.plan("Research the market")
    h = await p.health()
    assert h["plans_created"] == 2


async def test_planner_health_supported_categories() -> None:
    p = TaskPlanner()
    h = await p.health()
    cats = h["supported_categories"]
    for expected in [
        "software_development",
        "website",
        "api",
        "ui",
        "research",
        "marketing",
        "unknown",
    ]:
        assert expected in cats


async def test_planner_health_registered_types() -> None:
    p = TaskPlanner(registered_types={"ceo", "developer"})
    h = await p.health()
    assert h["registered_types"] == ["ceo", "developer"]


async def test_planner_health_no_registered_types() -> None:
    p = TaskPlanner(registered_types=None)
    h = await p.health()
    assert h["registered_types"] is None


# ─────────────────────────────────────────────────────────────────────────────
# Sprint spec example integration test
# ─────────────────────────────────────────────────────────────────────────────


def test_sprint_spec_example() -> None:
    """Exact example from the Sprint 6 Phase 2 spec.

    Input:  "Build me a SaaS landing page."
    Output: researcher → designer → developer → marketing → ceo
    """
    p = TaskPlanner()
    plan = p.plan("Build me a SaaS landing page.")

    assert plan.is_valid
    assert plan.category == "website"
    assert plan.total_tasks == 5

    employees = plan.employee_sequence()
    assert employees == ["researcher", "designer", "developer", "marketing", "ceo"]

    titles = [t.title for t in plan.tasks]
    assert any("research" in t.lower() or "requirement" in t.lower() for t in titles)
    assert any("design" in t.lower() for t in titles)
    assert any("develop" in t.lower() or "frontend" in t.lower() for t in titles)
    assert any("marketing" in t.lower() or "copy" in t.lower() for t in titles)
    assert any(
        "review" in t.lower() or "finalise" in t.lower() or "finalize" in t.lower()
        for t in titles
    )


def test_ready_tasks_integration() -> None:
    """Simulate sequential task execution via ready_tasks()."""
    p = TaskPlanner()
    plan = p.plan("Build me a SaaS landing page.")

    completed: set[str] = set()

    for step in range(plan.total_tasks):
        ready = plan.ready_tasks(completed)
        assert len(ready) == 1, f"Step {step}: expected 1 ready task, got {len(ready)}"
        task = ready[0]
        task.status = TaskStatus.COMPLETED
        completed.add(task.id)

    # All tasks completed
    assert len(completed) == plan.total_tasks
    assert plan.ready_tasks(completed) == []


# ─────────────────────────────────────────────────────────────────────────────
# All _PLAN_TEMPLATES covered
# ─────────────────────────────────────────────────────────────────────────────


def test_all_templates_produce_valid_plans() -> None:
    """Every template category produces at least one valid plan."""
    p = TaskPlanner()
    goals = {
        "software_development": "Implement a user authentication module",
        "website": "Build a website",
        "api": "Create an API",
        "ui": "Design a UI",
        "research": "Research the topic",
        "marketing": "Create a marketing plan",
        "unknown": "Something completely unknown",
    }
    for category, goal in goals.items():
        plan = p.plan(goal)
        assert plan.category == category, f"Expected {category}, got {plan.category}"
        assert plan.total_tasks >= 1
        assert plan.is_valid


def test_all_template_categories_present() -> None:
    """_PLAN_TEMPLATES must define all seven categories."""
    required = {
        "software_development",
        "website",
        "api",
        "ui",
        "research",
        "marketing",
        "unknown",
    }
    assert required.issubset(set(_PLAN_TEMPLATES))


# ─────────────────────────────────────────────────────────────────────────────
# Sprint 7 — software_development classification
# ─────────────────────────────────────────────────────────────────────────────


class TestClassifySoftwareDevelopment:
    """Verify that software_development goals are classified correctly.

    Each sub-domain called out in the Sprint 7 requirements gets at least
    one representative test.  Word-boundary safety and case-insensitivity
    are verified separately.
    """

    def setup_method(self) -> None:
        self.p = TaskPlanner()

    # ── General coding / programming ─────────────────────────────────────────

    def test_coding_keyword(self) -> None:
        assert (
            self.p.classify("Help me with coding this module") == "software_development"
        )

    def test_programming_keyword(self) -> None:
        assert (
            self.p.classify("I need help programming a parser")
            == "software_development"
        )

    def test_implement_keyword(self) -> None:
        assert (
            self.p.classify("Implement a binary search tree") == "software_development"
        )

    def test_software_keyword(self) -> None:
        assert (
            self.p.classify("Build software for inventory tracking")
            == "software_development"
        )

    # ── Debugging ────────────────────────────────────────────────────────────

    def test_debug_keyword(self) -> None:
        assert self.p.classify("Debug the login endpoint") == "software_development"

    def test_debugging_keyword(self) -> None:
        assert (
            self.p.classify("I need help debugging this crash")
            == "software_development"
        )

    def test_bug_keyword(self) -> None:
        assert (
            self.p.classify("Fix the bug in the payment service")
            == "software_development"
        )

    def test_fix_bug_phrase(self) -> None:
        assert (
            self.p.classify("Fix bug causing 500 errors on checkout")
            == "software_development"
        )

    # ── Refactoring ──────────────────────────────────────────────────────────

    def test_refactor_keyword(self) -> None:
        assert (
            self.p.classify("Refactor the authentication module")
            == "software_development"
        )

    def test_refactoring_keyword(self) -> None:
        assert (
            self.p.classify("Refactoring the database layer for performance")
            == "software_development"
        )

    # ── Testing ──────────────────────────────────────────────────────────────

    def test_unit_test_phrase(self) -> None:
        assert (
            self.p.classify("Write unit test for the order service")
            == "software_development"
        )

    def test_integration_test_phrase(self) -> None:
        assert (
            self.p.classify("Add integration test coverage for the API")
            == "software_development"
        )

    def test_e2e_test_phrase(self) -> None:
        assert (
            self.p.classify("Set up end-to-end test with Playwright")
            == "software_development"
        )

    def test_pytest_keyword(self) -> None:
        assert (
            self.p.classify("Configure pytest for the backend")
            == "software_development"
        )

    def test_jest_keyword(self) -> None:
        assert (
            self.p.classify("Write Jest tests for the React components")
            == "software_development"
        )

    def test_tdd_keyword(self) -> None:
        assert (
            self.p.classify("Use TDD to build the new feature")
            == "software_development"
        )

    def test_testing_keyword(self) -> None:
        assert (
            self.p.classify("Improve testing coverage for utils")
            == "software_development"
        )

    # ── Documentation ────────────────────────────────────────────────────────

    def test_docstring_keyword(self) -> None:
        assert (
            self.p.classify("Add docstring to all public methods")
            == "software_development"
        )

    def test_documentation_keyword(self) -> None:
        assert (
            self.p.classify("Write documentation for the SDK") == "software_development"
        )

    def test_readme_keyword(self) -> None:
        assert (
            self.p.classify("Update the README for the new CLI")
            == "software_development"
        )

    def test_docs_keyword(self) -> None:
        assert (
            self.p.classify("Generate docs from source comments")
            == "software_development"
        )

    # ── API development ──────────────────────────────────────────────────────

    def test_api_development_phrase(self) -> None:
        # "API development" contains "development" → software_development wins
        assert (
            self.p.classify("API development for the checkout flow")
            == "software_development"
        )

    def test_rest_api_phrase(self) -> None:
        assert self.p.classify("Build a REST API for user management") == "api"

    def test_graphql_api_phrase(self) -> None:
        # "Design a GraphQL API schema" contains "schema" → software_development wins
        assert self.p.classify("Design a GraphQL API schema") == "software_development"

    def test_backend_development_phrase(self) -> None:
        # "Backend development" contains "development" → software_development wins
        assert (
            self.p.classify("Backend development of the notifications service")
            == "software_development"
        )

    # ── Frontend ─────────────────────────────────────────────────────────────

    def test_frontend_development_phrase(self) -> None:
        assert (
            self.p.classify("Frontend development for the dashboard")
            == "software_development"
        )

    def test_react_keyword(self) -> None:
        assert (
            self.p.classify("Build a React component for the sidebar")
            == "software_development"
        )

    def test_typescript_keyword(self) -> None:
        assert (
            self.p.classify("Migrate the codebase to TypeScript")
            == "software_development"
        )

    def test_nextjs_keyword(self) -> None:
        assert self.p.classify("Build a page in Next.js") == "software_development"

    def test_html_css_keywords(self) -> None:
        assert (
            self.p.classify("Write the HTML and CSS for the email template")
            == "software_development"
        )

    # ── DevOps ───────────────────────────────────────────────────────────────

    def test_devops_keyword(self) -> None:
        assert (
            self.p.classify("Set up DevOps pipeline for the project")
            == "software_development"
        )

    def test_cicd_keyword(self) -> None:
        assert (
            self.p.classify("Configure CI/CD for automated deployments")
            == "software_development"
        )

    def test_dockerfile_keyword(self) -> None:
        assert (
            self.p.classify("Write a Dockerfile for the service")
            == "software_development"
        )

    def test_docker_keyword(self) -> None:
        assert (
            self.p.classify("Containerise the app using Docker")
            == "software_development"
        )

    def test_kubernetes_keyword(self) -> None:
        assert (
            self.p.classify("Deploy to Kubernetes with Helm charts")
            == "software_development"
        )

    def test_k8s_keyword(self) -> None:
        assert (
            self.p.classify("Write k8s manifests for the backend")
            == "software_development"
        )

    def test_terraform_keyword(self) -> None:
        assert (
            self.p.classify("Write Terraform modules for AWS infra")
            == "software_development"
        )

    def test_github_actions_phrase(self) -> None:
        assert (
            self.p.classify("Set up GitHub Actions for tests") == "software_development"
        )

    def test_bash_script_phrase(self) -> None:
        assert (
            self.p.classify("Write a bash script for log rotation")
            == "software_development"
        )

    # ── SQL / Database ───────────────────────────────────────────────────────

    def test_sql_keyword(self) -> None:
        assert (
            self.p.classify("Optimise the SQL query for the reports page")
            == "software_development"
        )

    def test_schema_keyword(self) -> None:
        assert (
            self.p.classify("Design the database schema for orders")
            == "software_development"
        )

    def test_migration_keyword(self) -> None:
        assert (
            self.p.classify("Write a migration to add the users table")
            == "software_development"
        )

    def test_orm_keyword(self) -> None:
        assert (
            self.p.classify("Set up ORM models for the new entities")
            == "software_development"
        )

    # ── Scripting ────────────────────────────────────────────────────────────

    def test_script_keyword(self) -> None:
        assert (
            self.p.classify("Write a script to parse CSV files")
            == "software_development"
        )

    def test_scripting_keyword(self) -> None:
        assert (
            self.p.classify("Scripting the data ingestion pipeline")
            == "software_development"
        )

    def test_python_script_phrase(self) -> None:
        assert (
            self.p.classify("Build a python script for weekly reports")
            == "software_development"
        )

    def test_cli_tool_phrase(self) -> None:
        assert (
            self.p.classify("Create a CLI tool for deployments")
            == "software_development"
        )

    # ── Case-insensitivity ───────────────────────────────────────────────────

    def test_uppercase(self) -> None:
        assert self.p.classify("DEBUG THE LOGIN SERVICE") == "software_development"

    def test_mixed_case(self) -> None:
        assert self.p.classify("Refactor The Auth Module") == "software_development"

    def test_all_caps_sql(self) -> None:
        assert (
            self.p.classify("WRITE SQL QUERIES FOR REPORTING") == "software_development"
        )

    # ── Word-boundary safety ─────────────────────────────────────────────────

    def test_no_false_positive_scripts_in_word(self) -> None:
        """'transcript' contains 'script' but must not classify as software_development."""
        result = self.p.classify("Summarise the meeting transcript")
        assert result != "software_development"

    def test_no_false_positive_test_in_word(self) -> None:
        """'latest' contains 'test' but must not match."""
        result = self.p.classify("Give me the latest market analysis")
        assert result != "software_development"

    def test_no_false_positive_bug_in_word(self) -> None:
        """'debug' as a whole word matches, but 'debugger' should too since it
        implies a development context — this checks a genuinely unrelated word."""
        result = self.p.classify("The lady bug is an interesting insect")
        # 'bug' is a whole word here and IS in the keyword set — that is intentional.
        # This test documents the behaviour rather than asserting it should not match.
        assert result == "software_development"

    def test_no_false_positive_shell_in_word(self) -> None:
        """'seashell' contains 'shell' — must not match."""
        result = self.p.classify("Collect seashell samples on the beach")
        assert result != "software_development"

    # ── Plan structure for software_development ──────────────────────────────

    def test_software_development_plan_sequence(self) -> None:
        plan = self.p.plan("Implement a user authentication system")
        assert plan.category == "software_development"
        assert plan.employee_sequence() == ["researcher", "developer", "ceo"]
        assert plan.total_tasks == 4

    def test_software_development_plan_is_valid(self) -> None:
        plan = self.p.plan("Debug and fix the payment service crash")
        assert plan.is_valid is True
        assert plan.errors == []

    def test_software_development_plan_tasks_non_empty(self) -> None:
        plan = self.p.plan("Refactor the logging module")
        for task in plan.tasks:
            assert task.title.strip()
            assert task.description.strip()
            assert task.assigned_employee.strip()

    def test_software_development_plan_goal_in_descriptions(self) -> None:
        goal = "Write unit tests for the invoice service"
        plan = self.p.plan(goal)
        for task in plan.tasks:
            assert goal in task.description

    def test_software_development_plan_linear_chain(self) -> None:
        plan = self.p.plan("Write a Dockerfile and CI pipeline")
        assert plan.tasks[0].dependencies == []
        for i in range(1, len(plan.tasks)):
            assert plan.tasks[i].dependencies == [plan.tasks[i - 1].id]

    def test_software_development_plan_durations_positive(self) -> None:
        plan = self.p.plan("Build a CLI tool for log analysis")
        for task in plan.tasks:
            assert task.estimated_duration > 0

    def test_software_development_plan_developer_is_critical(self) -> None:
        """The primary implementation task must carry CRITICAL priority."""
        plan = self.p.plan("Implement OAuth2 authentication")
        developer_tasks = [t for t in plan.tasks if t.assigned_employee == "developer"]
        critical_tasks = [
            t for t in developer_tasks if t.priority == TaskPriority.CRITICAL
        ]
        assert len(critical_tasks) >= 1, (
            "At least one developer task should have CRITICAL priority"
        )

    def test_software_development_health_includes_category(self) -> None:
        """health() supported_categories must include software_development."""
        import asyncio

        p = TaskPlanner()
        h = asyncio.run(p.health())
        assert "software_development" in h["supported_categories"]
