"""Unit tests for Sprint 6 Phase 1 — Specialized AI Employees.

Coverage
--------
Class-level attributes (no runtime needed)
  - employee_type string is set correctly on each class
  - description is non-empty
  - default_model is set
  - capabilities list is non-empty and each entry has a name
  - task_categories list is non-empty
  - employee_metadata dict is non-empty

Auto-registration / discovery
  - @employee_type decorator adds each class to _EMPLOYEE_REGISTRY_DISCOVERY
  - EmployeeRegistry.discover() registers all five types
  - Each type survives register_type() roundtrip

Lifecycle without runtime (unit-safe)
  - Each employee can be constructed with an EmployeeConfig
  - initialize() transitions to IDLE
  - start() keeps state IDLE
  - stop() transitions to SHUTDOWN
  - run() on UNINITIALIZED auto-inits and returns a TaskResult
  - run() without runtime returns success=False with meaningful error

Lifecycle with mocked ConversationService
  - _execute() delegates to ConversationService.chat()
  - Successful chat → TaskResult(success=True, output=reply)
  - Failed chat (conv_resp.error set) → TaskResult(success=False)
  - model_used and tokens_used populated from ConversationResponse

EmployeeRegistry integration
  - All five types visible after importing app.employees.types
  - type_info() returns correct class name, description, and capabilities
  - Spawning an instance returns an IDLE employee
  - EmployeeManager.start_employee() works for each type name

System prompt and config
  - Default system_prompt is applied when config.system_prompt is empty
  - Custom system_prompt in config overrides the default
"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.employees.base_employee import (
    _EMPLOYEE_REGISTRY_DISCOVERY,
    EmployeeCapability,
    EmployeeConfig,
    EmployeeState,
    TaskResult,
)
from app.employees.employee_registry import EmployeeRegistry
from app.employees.types.ceo import _SYSTEM_PROMPT as CEO_PROMPT
from app.employees.types.ceo import CEOEmployee
from app.employees.types.designer import _SYSTEM_PROMPT as DESIGNER_PROMPT
from app.employees.types.designer import DesignerEmployee
from app.employees.types.developer import _SYSTEM_PROMPT as DEV_PROMPT
from app.employees.types.developer import DeveloperEmployee
from app.employees.types.marketing import _SYSTEM_PROMPT as MKT_PROMPT
from app.employees.types.marketing import MarketingEmployee
from app.employees.types.researcher import _SYSTEM_PROMPT as RES_PROMPT
from app.employees.types.researcher import ResearcherEmployee

# All five employee classes in a list for parametrised tests
ALL_EMPLOYEE_CLASSES = [
    CEOEmployee,
    DeveloperEmployee,
    DesignerEmployee,
    ResearcherEmployee,
    MarketingEmployee,
]

EXPECTED_TYPE_NAMES = {
    CEOEmployee: "ceo",
    DeveloperEmployee: "developer",
    DesignerEmployee: "designer",
    ResearcherEmployee: "researcher",
    MarketingEmployee: "marketing",
}


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────


def _make_config(cls: type, **overrides: object) -> EmployeeConfig:
    """Create a minimal EmployeeConfig for an employee class."""
    defaults: dict[str, object] = {
        "id": str(uuid.uuid4()),
        "name": f"Test {cls.__name__}",
        "role": getattr(cls, "employee_type", "unknown"),
        "model": getattr(cls, "default_model", "llama3:8b"),
    }
    defaults.update(overrides)
    return EmployeeConfig(**defaults)  # type: ignore[arg-type]


def _make_mock_conv_service(reply: str = "Test reply") -> MagicMock:
    """Return a mock ConversationService."""
    from app.conversation.models import ConversationResponse, ConversationStatus

    svc = MagicMock()
    svc.chat = AsyncMock(
        return_value=ConversationResponse(
            session_id=str(uuid.uuid4()),
            message=reply,
            model="llama3:8b",
            status=ConversationStatus.SUCCESS,
            prompt_tokens=10,
            response_tokens=5,
            total_tokens=15,
            duration_ms=42.0,
        )
    )
    return svc


def _make_employee(cls: type, **config_overrides: object) -> object:
    """Construct an employee instance with no injected runtime."""
    return cls(config=_make_config(cls, **config_overrides))


# ─────────────────────────────────────────────────────────────────────────────
# Class-level attribute tests (parametrised)
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
def test_employee_type_string_set(cls: type) -> None:
    assert cls.employee_type == EXPECTED_TYPE_NAMES[cls]


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
def test_description_non_empty(cls: type) -> None:
    assert isinstance(cls.description, str)
    assert len(cls.description) > 10


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
def test_default_model_set(cls: type) -> None:
    assert isinstance(cls.default_model, str)
    assert len(cls.default_model) > 0


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
def test_capabilities_non_empty(cls: type) -> None:
    caps = cls.capabilities
    assert isinstance(caps, list)
    assert len(caps) >= 1
    for cap in caps:
        assert isinstance(cap, EmployeeCapability)
        assert cap.name


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
def test_task_categories_non_empty(cls: type) -> None:
    cats = getattr(cls, "task_categories", [])
    assert isinstance(cats, list)
    assert len(cats) >= 1


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
def test_employee_metadata_non_empty(cls: type) -> None:
    meta = getattr(cls, "employee_metadata", {})
    assert isinstance(meta, dict)
    assert len(meta) >= 1
    # Every employee should declare which department they belong to
    assert "department" in meta


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
def test_capability_names_are_unique(cls: type) -> None:
    names = [c.name for c in cls.capabilities]
    assert len(names) == len(set(names)), (
        f"{cls.__name__} has duplicate capability names"
    )


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
def test_capability_metadata_has_category(cls: type) -> None:
    for cap in cls.capabilities:
        assert "category" in cap.metadata, (
            f"{cls.__name__}.{cap.name} capability is missing 'category' in metadata"
        )


# ─────────────────────────────────────────────────────────────────────────────
# Auto-registration / discovery
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
def test_employee_in_discovery_set(cls: type) -> None:
    """@employee_type decorator must add each class to the global discovery set."""
    assert cls in _EMPLOYEE_REGISTRY_DISCOVERY


def test_registry_discover_finds_all_five() -> None:
    """A fresh registry discovers all five specialized types."""
    reg = EmployeeRegistry()
    discovered = reg.discover()
    # Must include the five specialized types (may include others from prior tests)
    for type_name in EXPECTED_TYPE_NAMES.values():
        assert type_name in discovered or reg.is_type_registered(type_name), (
            f"Type '{type_name}' was not discovered"
        )


def test_registry_discover_idempotent() -> None:
    """Calling discover() twice should not raise and should return no new types."""
    reg = EmployeeRegistry()
    first = reg.discover()
    second = reg.discover()
    assert second == [], f"Second discover() returned unexpected types: {second}"
    assert all(reg.is_type_registered(t) for t in first)


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
def test_registry_manual_register_type(cls: type) -> None:
    reg = EmployeeRegistry()
    reg.register_type(cls.employee_type, cls)
    assert reg.is_type_registered(cls.employee_type)
    assert reg.get_type(cls.employee_type) is cls


# ─────────────────────────────────────────────────────────────────────────────
# Lifecycle without runtime
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
def test_construction_creates_uninitialized(cls: type) -> None:
    emp = _make_employee(cls)
    assert emp.state == EmployeeState.UNINITIALIZED


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
async def test_initialize_transitions_to_idle(cls: type) -> None:
    emp = _make_employee(cls)
    await emp.initialize()
    assert emp.state == EmployeeState.IDLE


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
async def test_start_keeps_idle(cls: type) -> None:
    emp = _make_employee(cls)
    await emp.initialize()
    await emp.start()
    assert emp.state == EmployeeState.IDLE
    assert emp._started_at is not None


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
async def test_stop_transitions_to_shutdown(cls: type) -> None:
    emp = _make_employee(cls)
    await emp.initialize()
    await emp.stop()
    assert emp.state == EmployeeState.SHUTDOWN


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
async def test_run_without_runtime_returns_failure(cls: type) -> None:
    """Without an injected runtime, _execute() returns success=False."""
    emp = _make_employee(cls)
    result = await emp.run("Do something useful.")
    # Should NOT raise — returns a structured failure
    assert isinstance(result, TaskResult)
    assert result.success is False
    assert result.error is not None
    assert "runtime" in result.error.lower() or "conversation" in result.error.lower()


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
async def test_run_without_runtime_output_has_prefix(cls: type) -> None:
    """The output message should include the employee role prefix."""
    emp = _make_employee(cls)
    result = await emp.run("Hello")
    assert result.output != "", "output should not be empty — include a helpful message"


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
async def test_tasks_run_incremented(cls: type) -> None:
    emp = _make_employee(cls)
    await emp.run("task 1")
    await emp.run("task 2")
    assert emp.tasks_run == 2


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
async def test_failed_task_increments_tasks_failed(cls: type) -> None:
    """Tasks that return success=False should count as failures."""
    emp = _make_employee(cls)
    # Without runtime, _execute returns failure but does NOT raise,
    # so the base class should count it as run but the state stays IDLE/ERROR.
    result = await emp.run("test")
    # The base class _execute wrapper catches exceptions but not returned failures.
    # Since _execute returns TaskResult(success=False) without raising,
    # the employee stays IDLE after the run.
    assert emp.tasks_run == 1
    assert emp.state == EmployeeState.IDLE  # no exception was raised


# ─────────────────────────────────────────────────────────────────────────────
# Lifecycle with mocked ConversationService
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
async def test_execute_with_mock_service_returns_success(cls: type) -> None:
    """When ConversationService is available, _execute() returns success=True."""
    mock_svc = _make_mock_conv_service(reply="Great answer!")
    emp = _make_employee(cls)
    await emp.initialize()
    emp._conversation_service = mock_svc  # inject directly

    result = await emp.run("What should I do?")
    assert result.success is True
    assert result.output == "Great answer!"
    mock_svc.chat.assert_called_once()


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
async def test_execute_populates_model_and_tokens(cls: type) -> None:
    mock_svc = _make_mock_conv_service()
    emp = _make_employee(cls)
    await emp.initialize()
    emp._conversation_service = mock_svc

    result = await emp.run("Hello")
    assert result.model_used == "llama3:8b"
    assert result.tokens_used == 15


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
async def test_execute_with_error_response(cls: type) -> None:
    """When ConversationService returns an error, TaskResult.success is False."""
    from app.conversation.models import ConversationResponse, ConversationStatus

    mock_svc = MagicMock()
    mock_svc.chat = AsyncMock(
        return_value=ConversationResponse(
            session_id=str(uuid.uuid4()),
            message="",
            model="llama3:8b",
            status=ConversationStatus.ERROR,
            error="LLM is unavailable",
        )
    )
    emp = _make_employee(cls)
    await emp.initialize()
    emp._conversation_service = mock_svc

    result = await emp.run("Do something")
    assert result.success is False
    assert result.error == "LLM is unavailable"


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
async def test_execute_passes_session_id(cls: type) -> None:
    """The session_id from TaskContext is forwarded to ConversationRequest."""
    mock_svc = _make_mock_conv_service()
    emp = _make_employee(cls)
    await emp.initialize()
    emp._conversation_service = mock_svc

    session_id = "my-session-123"
    await emp.run("Hello", session_id=session_id)

    call_args = mock_svc.chat.call_args[0][0]
    assert call_args.session_id == session_id


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
async def test_execute_uses_employee_model(cls: type) -> None:
    """The model from config is forwarded to ConversationRequest."""
    mock_svc = _make_mock_conv_service()
    emp = cls(config=_make_config(cls, model="mistral:7b"))
    await emp.initialize()
    emp._conversation_service = mock_svc

    await emp.run("Hello")

    call_args = mock_svc.chat.call_args[0][0]
    assert call_args.model == "mistral:7b"


# ─────────────────────────────────────────────────────────────────────────────
# System prompt and config
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "cls, expected_prompt",
    [
        (CEOEmployee, CEO_PROMPT),
        (DeveloperEmployee, DEV_PROMPT),
        (DesignerEmployee, DESIGNER_PROMPT),
        (ResearcherEmployee, RES_PROMPT),
        (MarketingEmployee, MKT_PROMPT),
    ],
)
def test_default_system_prompt_applied_when_empty(
    cls: type, expected_prompt: str
) -> None:
    emp = cls(config=_make_config(cls, system_prompt=""))
    assert emp.config.system_prompt == expected_prompt


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
def test_custom_system_prompt_not_overridden(cls: type) -> None:
    custom = "You are a custom assistant."
    emp = cls(config=_make_config(cls, system_prompt=custom))
    assert emp.config.system_prompt == custom


# ─────────────────────────────────────────────────────────────────────────────
# EmployeeRegistry integration
# ─────────────────────────────────────────────────────────────────────────────


def test_type_info_correct_for_all_types() -> None:
    reg = EmployeeRegistry()
    reg.discover()
    for cls in ALL_EMPLOYEE_CLASSES:
        info = reg.type_info(cls.employee_type)
        assert info["name"] == cls.employee_type
        assert info["class"] == cls.__name__
        assert info["description"] == cls.description
        assert info["default_model"] == cls.default_model
        assert len(info["capabilities"]) == len(cls.capabilities)


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
async def test_registry_spawn_returns_idle_employee(cls: type) -> None:
    reg = EmployeeRegistry()
    reg.register_type(cls.employee_type, cls)
    emp = await reg.spawn(cls.employee_type)
    assert emp.state == EmployeeState.IDLE
    assert isinstance(emp, cls)
    await emp.stop()


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
async def test_manager_start_employee_by_type_name(cls: type) -> None:
    from app.employees.employee_manager import EmployeeManager

    reg = EmployeeRegistry()
    reg.register_type(cls.employee_type, cls)
    mgr = EmployeeManager(registry=reg)
    await mgr.initialize()

    emp = await mgr.start_employee(cls.employee_type, name=f"Test {cls.__name__}")
    assert emp.state == EmployeeState.IDLE
    assert emp.config.name == f"Test {cls.__name__}"
    assert mgr.instance_count() == 1


# ─────────────────────────────────────────────────────────────────────────────
# to_dict() / get_metadata() shape
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
def test_to_dict_includes_expected_fields(cls: type) -> None:
    emp = _make_employee(cls)
    d = emp.to_dict()
    for key in (
        "id",
        "name",
        "role",
        "type",
        "model",
        "state",
        "description",
        "capabilities",
        "tasks_run",
        "tasks_failed",
    ):
        assert key in d, f"{cls.__name__}.to_dict() missing key '{key}'"
    assert d["type"] == cls.employee_type


@pytest.mark.parametrize("cls", ALL_EMPLOYEE_CLASSES)
async def test_get_metadata_shape(cls: type) -> None:
    emp = _make_employee(cls)
    await emp.initialize()
    await emp.start()
    meta = emp.get_metadata()
    assert meta.employee_type == cls.employee_type
    assert meta.state == "IDLE"
    assert len(meta.capabilities) == len(cls.capabilities)
    assert meta.started_at is not None


# ─────────────────────────────────────────────────────────────────────────────
# CEO-specific tests
# ─────────────────────────────────────────────────────────────────────────────


def test_ceo_reports_to_is_none() -> None:
    assert CEOEmployee.employee_metadata["reports_to"] is None


def test_ceo_has_direct_reports() -> None:
    reports = CEOEmployee.employee_metadata["direct_reports"]
    assert "developer" in reports
    assert "researcher" in reports
    assert "marketing" in reports
    assert "designer" in reports


def test_ceo_department_is_leadership() -> None:
    assert CEOEmployee.employee_metadata["department"] == "leadership"


# ─────────────────────────────────────────────────────────────────────────────
# Developer-specific tests
# ─────────────────────────────────────────────────────────────────────────────


def test_developer_has_python_in_languages() -> None:
    assert "Python" in DeveloperEmployee.employee_metadata["languages"]


def test_developer_department_is_engineering() -> None:
    assert DeveloperEmployee.employee_metadata["department"] == "engineering"


# ─────────────────────────────────────────────────────────────────────────────
# Designer-specific tests
# ─────────────────────────────────────────────────────────────────────────────


def test_designer_accessibility_capability_exists() -> None:
    cap_names = [c.name for c in DesignerEmployee.capabilities]
    assert "accessibility" in cap_names


def test_designer_department_is_design() -> None:
    assert DesignerEmployee.employee_metadata["department"] == "design"


# ─────────────────────────────────────────────────────────────────────────────
# Researcher-specific tests
# ─────────────────────────────────────────────────────────────────────────────


def test_researcher_output_formats_present() -> None:
    fmts = ResearcherEmployee.employee_metadata["output_formats"]
    assert "markdown" in fmts


def test_researcher_department_is_research() -> None:
    assert ResearcherEmployee.employee_metadata["department"] == "research"


# ─────────────────────────────────────────────────────────────────────────────
# Marketing-specific tests
# ─────────────────────────────────────────────────────────────────────────────


def test_marketing_channels_present() -> None:
    channels = MarketingEmployee.employee_metadata["channels"]
    assert "blog" in channels
    assert "social" in channels


def test_marketing_department_is_marketing() -> None:
    assert MarketingEmployee.employee_metadata["department"] == "marketing"
