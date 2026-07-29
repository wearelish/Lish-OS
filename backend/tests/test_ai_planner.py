"""Comprehensive tests for AI-powered dynamic planning (Sprint 12).

Coverage
--------
- _build_prompt() generates correct structured JSON instruction
- _extract_json() handles markdown fences, prose, bare JSON
- _parse_ai_response() full pipeline: extract → parse → validate → convert
- _schema_to_execution_plan() converts validated schema to ExecutionPlan
- async_plan() with mocked RuntimeManager (success path)
- async_plan() with mocked RuntimeManager (fallback paths)
- Health metrics: ai_plans_succeeded, ai_plans_fell_back
- Integration: real LLM planning (if RuntimeManager available)
- Validation: dependency chains, employee types, required fields
- Edge cases: empty LLM response, malformed JSON, schema violations
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.employees.planner import _KNOWN_EMPLOYEE_TYPES, TaskPlanner
from app.employees.task import ExecutionPlan, TaskPriority, TaskStatus
from app.schemas.planner import ExecutionPlanSchema, PlanTaskPriority, PlanTaskStatus

# ── _build_prompt ─────────────────────────────────────────────────────────────


def test_build_prompt_contains_goal() -> None:
    planner = TaskPlanner()
    prompt = planner._build_prompt("Build a Flask API")
    assert "Build a Flask API" in prompt


def test_build_prompt_contains_known_employee_types() -> None:
    planner = TaskPlanner()
    prompt = planner._build_prompt("Research AI models")
    for emp_type in _KNOWN_EMPLOYEE_TYPES:
        assert emp_type in prompt


def test_build_prompt_instructs_json_only() -> None:
    planner = TaskPlanner()
    prompt = planner._build_prompt("Create website")
    assert "ONLY" in prompt or "only" in prompt
    assert "JSON" in prompt or "json" in prompt


def test_build_prompt_includes_schema_shape() -> None:
    planner = TaskPlanner()
    prompt = planner._build_prompt("Test goal")
    assert '"id"' in prompt
    assert '"tasks"' in prompt
    assert '"dependencies"' in prompt


# ── _extract_json ─────────────────────────────────────────────────────────────


def test_extract_json_bare_object() -> None:
    text = '{"id": "abc", "goal": "test"}'
    result = TaskPlanner._extract_json(text)
    assert result == '{"id": "abc", "goal": "test"}'


def test_extract_json_with_markdown_fence() -> None:
    text = '```json\n{"id": "abc"}\n```'
    result = TaskPlanner._extract_json(text)
    assert result == '{"id": "abc"}'


def test_extract_json_with_prose_before() -> None:
    text = 'Here is the plan:\n{"id": "abc", "goal": "x"}'
    result = TaskPlanner._extract_json(text)
    assert result == '{"id": "abc", "goal": "x"}'


def test_extract_json_with_prose_after() -> None:
    text = '{"id": "abc"}\n\nThat was the plan.'
    result = TaskPlanner._extract_json(text)
    assert result == '{"id": "abc"}'


def test_extract_json_nested_braces() -> None:
    text = '{"outer": {"inner": {"deep": "value"}}}'
    result = TaskPlanner._extract_json(text)
    assert result == '{"outer": {"inner": {"deep": "value"}}}'


def test_extract_json_no_json_returns_none() -> None:
    text = "This text contains no JSON object at all."
    result = TaskPlanner._extract_json(text)
    assert result is None


def test_extract_json_unmatched_braces() -> None:
    text = '{"id": "abc", "goal": "test"'  # missing closing brace
    result = TaskPlanner._extract_json(text)
    assert result is None


# ── _parse_ai_response ────────────────────────────────────────────────────────


def _valid_llm_response_json() -> str:
    """Return a minimal valid JSON matching ExecutionPlanSchema."""
    return json.dumps(
        {
            "id": str(uuid.uuid4()),
            "goal": "Build Flask API",
            "summary": "Researcher analyzes, developer builds, CEO reviews.",
            "created_at": datetime.now(UTC).isoformat(),
            "metadata": {},
            "tasks": [
                {
                    "id": str(uuid.uuid4()),
                    "title": "Analyze requirements",
                    "description": "Research and document API requirements.",
                    "assigned_employee": "researcher",
                    "priority": "HIGH",
                    "status": "PENDING",
                    "dependencies": [],
                },
                {
                    "id": str(uuid.uuid4()),
                    "title": "Implement API",
                    "description": "Build the Flask endpoints.",
                    "assigned_employee": "developer",
                    "priority": "HIGH",
                    "status": "PENDING",
                    "dependencies": [],  # will be filled dynamically
                },
            ],
        }
    )


def test_parse_ai_response_valid_json_success() -> None:
    planner = TaskPlanner()
    valid_json = _valid_llm_response_json()
    plan = planner._parse_ai_response("Build Flask API", valid_json)
    assert plan is not None
    assert isinstance(plan, ExecutionPlan)
    assert plan.goal == "Build Flask API"
    assert len(plan.tasks) == 2


def test_parse_ai_response_malformed_json_returns_none() -> None:
    planner = TaskPlanner()
    bad_json = '{"id": "abc", "goal": "test"'  # missing closing brace
    plan = planner._parse_ai_response("test", bad_json)
    assert plan is None


def test_parse_ai_response_missing_required_field_returns_none() -> None:
    planner = TaskPlanner()
    # Missing "goal" field
    bad_data = json.dumps(
        {
            "id": str(uuid.uuid4()),
            "summary": "Test",
            "created_at": datetime.now(UTC).isoformat(),
            "tasks": [],
        }
    )
    plan = planner._parse_ai_response("test", bad_data)
    assert plan is None


def test_parse_ai_response_invalid_employee_type_passes_schema_but_fails_validation() -> (
    None
):
    """Schema accepts any string for assigned_employee; planner._validate() catches bad types."""
    planner = TaskPlanner(registered_types={"researcher", "developer", "ceo"})
    data = json.loads(_valid_llm_response_json())
    data["tasks"][0]["assigned_employee"] = "wizard"  # unknown type
    result_json = json.dumps(data)
    # _parse_ai_response itself does NOT call _validate — the schema allows any string
    plan = planner._parse_ai_response("test", result_json)
    # Schema accepts it; plan is returned, but with "wizard" employee
    # Validation (called from async_plan) will catch it
    assert plan is not None
    planner._validate(plan)
    assert not plan.is_valid
    assert any("unregistered employee type" in err for err in plan.errors)


def test_parse_ai_response_no_json_returns_none() -> None:
    planner = TaskPlanner()
    prose_only = "I cannot generate a plan for this request."
    plan = planner._parse_ai_response("test", prose_only)
    assert plan is None


# ── _schema_to_execution_plan ─────────────────────────────────────────────────


def test_schema_to_execution_plan_converts_successfully() -> None:
    from app.schemas.planner import PlanTaskSchema

    task1_id = str(uuid.uuid4())
    task2_id = str(uuid.uuid4())
    schema = ExecutionPlanSchema(
        id=str(uuid.uuid4()),
        goal="Build API",
        summary="Two-step plan",
        created_at=datetime.now(UTC),
        metadata={"source": "ai"},
        tasks=[
            PlanTaskSchema(
                id=task1_id,
                title="Research",
                description="Analyze requirements",
                assigned_employee="researcher",
                priority=PlanTaskPriority.HIGH,
                status=PlanTaskStatus.PENDING,
                dependencies=[],
            ),
            PlanTaskSchema(
                id=task2_id,
                title="Develop",
                description="Implement API",
                assigned_employee="developer",
                priority=PlanTaskPriority.CRITICAL,
                status=PlanTaskStatus.PENDING,
                dependencies=[task1_id],
            ),
        ],
    )
    plan = TaskPlanner._schema_to_execution_plan(schema)

    assert plan.goal == "Build API"
    assert len(plan.tasks) == 2
    assert plan.tasks[0].title == "Research"
    assert plan.tasks[0].priority == TaskPriority.HIGH
    assert plan.tasks[0].status == TaskStatus.PENDING
    assert plan.tasks[1].dependencies == [task1_id]
    assert plan.category == "ai_generated"
    assert plan.metadata["planning_strategy"] == "ai"


# ── async_plan with mocked RuntimeManager ─────────────────────────────────────


async def test_async_plan_ai_success_path() -> None:
    """async_plan with mocked RuntimeManager returns AI-generated plan."""
    runtime_mgr = MagicMock()
    response_mock = MagicMock()
    response_mock.response = _valid_llm_response_json()
    runtime_mgr.generate = AsyncMock(return_value=response_mock)

    planner = TaskPlanner(runtime_manager=runtime_mgr)
    plan = await planner.async_plan("Build Flask API")

    assert plan is not None
    assert plan.goal == "Build Flask API"
    assert len(plan.tasks) >= 2
    assert plan.is_valid

    # Verify RuntimeManager was called
    runtime_mgr.generate.assert_called_once()

    # Health metrics updated
    health = await planner.health()
    assert health["ai_plans_succeeded"] == 1
    assert health["ai_plans_fell_back"] == 0


async def test_async_plan_ai_failure_falls_back_to_rule_based() -> None:
    """async_plan falls back to rule-based when LLM fails."""
    runtime_mgr = MagicMock()
    runtime_mgr.generate = AsyncMock(side_effect=RuntimeError("LLM error"))

    planner = TaskPlanner(runtime_manager=runtime_mgr)
    plan = await planner.async_plan("Build Flask API")

    # Should still return a valid plan (from rule-based fallback)
    assert plan is not None
    assert plan.goal == "Build Flask API"
    assert plan.is_valid
    assert plan.category == "api"  # rule-based category

    # Health metrics
    health = await planner.health()
    assert health["ai_plans_succeeded"] == 0
    assert health["ai_plans_fell_back"] == 1


async def test_async_plan_malformed_json_falls_back() -> None:
    """async_plan falls back when LLM returns malformed JSON."""
    runtime_mgr = MagicMock()
    response_mock = MagicMock()
    response_mock.response = '{"id": "abc", "goal": missing quote}'
    runtime_mgr.generate = AsyncMock(return_value=response_mock)

    planner = TaskPlanner(runtime_manager=runtime_mgr)
    plan = await planner.async_plan("Build Flask API")

    assert plan is not None
    assert plan.is_valid
    assert plan.category == "api"  # rule-based fallback

    health = await planner.health()
    assert health["ai_plans_fell_back"] == 1


async def test_async_plan_schema_validation_failure_falls_back() -> None:
    """async_plan falls back when parsed JSON fails schema validation."""
    runtime_mgr = MagicMock()
    response_mock = MagicMock()
    # Valid JSON but missing required "goal" field
    response_mock.response = json.dumps(
        {
            "id": str(uuid.uuid4()),
            "summary": "Test",
            "created_at": datetime.now(UTC).isoformat(),
            "tasks": [],
        }
    )
    runtime_mgr.generate = AsyncMock(return_value=response_mock)

    planner = TaskPlanner(runtime_manager=runtime_mgr)
    plan = await planner.async_plan("Research AI")

    assert plan is not None
    assert plan.is_valid
    assert plan.category == "research"  # rule-based

    health = await planner.health()
    assert health["ai_plans_fell_back"] == 1


async def test_async_plan_without_runtime_manager_uses_rule_based() -> None:
    """async_plan without RuntimeManager uses rule-based planner directly."""
    planner = TaskPlanner()  # No runtime_manager
    plan = await planner.async_plan("Build website")

    assert plan is not None
    assert plan.is_valid
    assert plan.category == "website"

    # No AI metrics incremented
    health = await planner.health()
    assert health["ai_plans_succeeded"] == 0
    assert health["ai_plans_fell_back"] == 0
    assert health["ai_planning_enabled"] is False


# ── Health metrics ────────────────────────────────────────────────────────────


async def test_health_reports_ai_planning_enabled() -> None:
    runtime_mgr = MagicMock()
    planner = TaskPlanner(
        runtime_manager=runtime_mgr, planning_model="qwen2.5-coder:7b"
    )
    health = await planner.health()

    assert health["ai_planning_enabled"] is True
    assert health["planning_model"] == "qwen2.5-coder:7b"


async def test_health_reports_ai_planning_disabled() -> None:
    planner = TaskPlanner()
    health = await planner.health()

    assert health["ai_planning_enabled"] is False


async def test_health_tracks_plan_counts() -> None:
    runtime_mgr = MagicMock()
    response_mock = MagicMock()
    response_mock.response = _valid_llm_response_json()
    runtime_mgr.generate = AsyncMock(return_value=response_mock)

    planner = TaskPlanner(runtime_manager=runtime_mgr)

    # Create 3 plans: 2 AI success, 1 AI fallback
    await planner.async_plan("Build API")
    await planner.async_plan("Create website")

    # Force fallback
    runtime_mgr.generate = AsyncMock(side_effect=RuntimeError("Fail"))
    await planner.async_plan("Research topic")

    health = await planner.health()
    assert health["plans_created"] == 3
    assert health["ai_plans_succeeded"] == 2
    assert health["ai_plans_fell_back"] == 1


# ── Validation ────────────────────────────────────────────────────────────────


async def test_ai_plan_validates_dependency_chain() -> None:
    """AI-generated plans undergo same dependency validation as rule-based plans."""
    runtime_mgr = MagicMock()

    # Build a valid plan JSON then inject a dependency on a nonexistent task ID
    data = json.loads(_valid_llm_response_json())
    bad_dep_id = str(uuid.uuid4())  # NOT in data["tasks"]
    data["tasks"][1]["dependencies"] = [bad_dep_id]

    response_mock = MagicMock()
    response_mock.response = json.dumps(data)
    runtime_mgr.generate = AsyncMock(return_value=response_mock)

    planner = TaskPlanner(runtime_manager=runtime_mgr)
    plan = await planner.async_plan("Build API")

    # Plan is returned (schema is valid) but validation should flag bad dep
    assert not plan.is_valid
    assert any("unknown task ID" in err for err in plan.errors)


async def test_ai_plan_validates_registered_types() -> None:
    """AI plans validate assigned_employee against registered types."""
    runtime_mgr = MagicMock()
    response_mock = MagicMock()
    response_mock.response = _valid_llm_response_json()
    runtime_mgr.generate = AsyncMock(return_value=response_mock)

    # Planner with restricted registered types (missing "developer")
    planner = TaskPlanner(
        registered_types={"researcher", "ceo"},
        runtime_manager=runtime_mgr,
    )
    plan = await planner.async_plan("Build API")

    # Plan should be flagged invalid if it uses "developer"
    assert not plan.is_valid
    assert any("unregistered employee type" in err for err in plan.errors)


# ── Edge cases ────────────────────────────────────────────────────────────────


async def test_async_plan_empty_goal_raises_value_error() -> None:
    planner = TaskPlanner()
    with pytest.raises(ValueError, match="goal must not be empty"):
        await planner.async_plan("")


async def test_async_plan_whitespace_only_goal_raises_value_error() -> None:
    planner = TaskPlanner()
    with pytest.raises(ValueError, match="goal must not be empty"):
        await planner.async_plan("   \n  ")


async def test_ai_plan_empty_llm_response_falls_back() -> None:
    runtime_mgr = MagicMock()
    response_mock = MagicMock()
    response_mock.response = ""
    runtime_mgr.generate = AsyncMock(return_value=response_mock)

    planner = TaskPlanner(runtime_manager=runtime_mgr)
    plan = await planner.async_plan("Build API")

    # Falls back to rule-based
    assert plan.is_valid
    assert plan.category == "api"


async def test_ai_plan_prose_only_response_falls_back() -> None:
    runtime_mgr = MagicMock()
    response_mock = MagicMock()
    response_mock.response = "I'm sorry, I cannot help with that request."
    runtime_mgr.generate = AsyncMock(return_value=response_mock)

    planner = TaskPlanner(runtime_manager=runtime_mgr)
    plan = await planner.async_plan("Build API")

    assert plan.is_valid
    assert plan.category == "api"


# ── Integration (optional — requires real RuntimeManager) ─────────────────────


@pytest.mark.skip(reason="Requires live RuntimeManager + LLM connection")
async def test_integration_real_llm_planning() -> None:
    """Integration test with real RuntimeManager (manual/CI only)."""
    from app.core.config import Settings
    from app.runtime.runtime_manager import RuntimeManager

    settings = Settings()
    runtime_mgr = RuntimeManager(settings=settings)
    await runtime_mgr.start()

    try:
        planner = TaskPlanner(runtime_manager=runtime_mgr)
        plan = await planner.async_plan("Build a REST API for user authentication")

        assert plan is not None
        assert plan.is_valid
        assert len(plan.tasks) >= 2
        assert plan.category == "ai_generated"
        assert plan.metadata["planning_strategy"] == "ai"
    finally:
        await runtime_mgr.stop()
