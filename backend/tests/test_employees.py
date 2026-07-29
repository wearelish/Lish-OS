"""Unit tests for the Sprint 4 Employee Framework.

Test coverage
-------------
BaseEmployee
  - Lifecycle: UNINITIALIZED → IDLE → WORKING → IDLE
  - initialize() / start() / stop() state transitions
  - execute() delegates to _execute() and returns TaskResult
  - Auto-initialize on first run() call
  - Error state on _execute() failure; stop on SHUTDOWN guard
  - tasks_run / tasks_failed counters
  - get_metadata() and to_dict() shapes

EmployeeCapability / EmployeeMetadata
  - to_dict() correctness

EmployeeRegistry
  - register_type / get_type / is_type_registered
  - duplicate registration raises ValueError
  - unregister_type removes type
  - create() returns UNINITIALIZED instance
  - spawn() returns IDLE instance
  - instance management: register_instance / get_instance / stop_instance
  - discover() registers @employee_type-decorated classes

EmployeeManager
  - initialize() calls discover()
  - start_employee() spawns IDLE instance
  - stop_employee() removes instance
  - restart_employee() recovers from ERROR
  - list_instances() / get_status() shapes

API endpoints (GET /api/v1/employees, POST, DELETE, GET /{id}/status)
  - 201 on successful start
  - 200 on list
  - 200 on status
  - 404 on unknown instance
  - 422 on unknown type
  - 503 when kernel not initialized

All tests are pure in-process; no Docker / Postgres / Redis / Ollama needed.
External services are mocked at the dependency boundary.
"""

from __future__ import annotations

import uuid
from datetime import UTC
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.employees.base_employee import (
    _EMPLOYEE_REGISTRY_DISCOVERY,
    BaseEmployee,
    EmployeeCapability,
    EmployeeConfig,
    EmployeeMetadata,
    EmployeeState,
    TaskContext,
    TaskResult,
    employee_type,
)
from app.employees.employee_manager import EmployeeManager
from app.employees.employee_registry import EmployeeRegistry

# ── Fixtures / helpers ────────────────────────────────────────────────────────


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def _make_config(**kwargs: object) -> EmployeeConfig:
    defaults: dict[str, object] = {
        "id": str(uuid.uuid4()),
        "name": "Test Employee",
        "role": "tester",
    }
    defaults.update(kwargs)
    return EmployeeConfig(**defaults)  # type: ignore[arg-type]


class EchoEmployee(BaseEmployee):
    """Minimal concrete employee that echoes the instruction back."""

    employee_type = "echo"
    default_model = "llama3:8b"
    description = "Echoes instructions."
    capabilities = [
        EmployeeCapability(name="echo", description="Echo the input"),
    ]

    async def _execute(self, ctx: TaskContext) -> TaskResult:
        return TaskResult(
            task_id=ctx.task_id,
            output=f"echo: {ctx.instruction}",
            success=True,
            model_used=self.config.model,
        )


class FailingEmployee(BaseEmployee):
    """Employee whose _execute always raises."""

    employee_type = "failing"
    description = "Always fails."
    capabilities: list[EmployeeCapability] = []

    async def _execute(self, ctx: TaskContext) -> TaskResult:
        raise ValueError("intentional failure")


# ── BaseEmployee tests ────────────────────────────────────────────────────────


@pytest.mark.anyio
async def test_employee_initial_state() -> None:
    """Freshly constructed employee is UNINITIALIZED."""
    emp = EchoEmployee(config=_make_config())
    assert emp.state == EmployeeState.UNINITIALIZED
    assert not emp.is_idle
    assert not emp.is_working


@pytest.mark.anyio
async def test_employee_initialize_transitions_to_idle() -> None:
    emp = EchoEmployee(config=_make_config())
    await emp.initialize()
    assert emp.state == EmployeeState.IDLE
    assert emp.is_idle


@pytest.mark.anyio
async def test_employee_start_after_initialize() -> None:
    emp = EchoEmployee(config=_make_config())
    await emp.initialize()
    await emp.start()
    assert emp.state == EmployeeState.IDLE
    assert emp._started_at is not None


@pytest.mark.anyio
async def test_employee_start_before_initialize_raises() -> None:
    emp = EchoEmployee(config=_make_config())
    with pytest.raises(RuntimeError, match="initialize()"):
        await emp.start()


@pytest.mark.anyio
async def test_employee_stop_transitions_to_shutdown() -> None:
    emp = EchoEmployee(config=_make_config())
    await emp.initialize()
    await emp.start()
    await emp.stop()
    assert emp.state == EmployeeState.SHUTDOWN


@pytest.mark.anyio
async def test_employee_run_auto_initializes() -> None:
    """run() on an UNINITIALIZED employee auto-inits and starts."""
    emp = EchoEmployee(config=_make_config())
    result = await emp.run("hello")
    assert result.success
    assert result.output == "echo: hello"
    assert emp.state == EmployeeState.IDLE


@pytest.mark.anyio
async def test_employee_execute_alias() -> None:
    """execute() is an alias for run()."""
    emp = EchoEmployee(config=_make_config())
    result = await emp.execute("world")
    assert result.success
    assert "world" in result.output


@pytest.mark.anyio
async def test_employee_run_on_shutdown_raises() -> None:
    emp = EchoEmployee(config=_make_config())
    await emp.initialize()
    await emp.start()
    await emp.stop()
    with pytest.raises(RuntimeError, match="SHUTDOWN"):
        await emp.run("task")


@pytest.mark.anyio
async def test_employee_failure_sets_error_state() -> None:
    emp = FailingEmployee(config=_make_config())
    result = await emp.run("fail me")
    assert not result.success
    assert result.error == "intentional failure"
    assert emp.state == EmployeeState.ERROR


@pytest.mark.anyio
async def test_employee_task_counters() -> None:
    emp = EchoEmployee(config=_make_config())
    await emp.run("task 1")
    await emp.run("task 2")
    assert emp.tasks_run == 2
    assert emp.tasks_failed == 0


@pytest.mark.anyio
async def test_employee_failed_task_counter() -> None:
    emp = FailingEmployee(config=_make_config())
    await emp.run("fail")
    # After error, restart
    await emp.start()
    await emp.run("fail again")
    assert emp.tasks_run == 2
    assert emp.tasks_failed == 2


@pytest.mark.anyio
async def test_employee_timing_populated() -> None:
    emp = EchoEmployee(config=_make_config())
    result = await emp.run("timed task")
    assert result.duration_ms >= 0.0


@pytest.mark.anyio
async def test_employee_get_metadata_shape() -> None:
    emp = EchoEmployee(config=_make_config())
    await emp.initialize()
    await emp.start()
    meta = emp.get_metadata()
    assert isinstance(meta, EmployeeMetadata)
    assert meta.employee_type == "echo"
    assert meta.state == "IDLE"
    assert meta.tasks_run == 0
    assert len(meta.capabilities) == 1
    assert meta.capabilities[0]["name"] == "echo"
    assert meta.started_at is not None


@pytest.mark.anyio
async def test_employee_to_dict_shape() -> None:
    emp = EchoEmployee(config=_make_config())
    d = emp.to_dict()
    for key in (
        "id",
        "name",
        "role",
        "type",
        "model",
        "state",
        "capabilities",
        "tasks_run",
        "tasks_failed",
        "created_at",
    ):
        assert key in d, f"Missing key: {key}"
    assert d["type"] == "echo"
    assert d["state"] == "UNINITIALIZED"


# ── EmployeeCapability tests ──────────────────────────────────────────────────


def test_capability_to_dict() -> None:
    cap = EmployeeCapability(
        name="search",
        description="Search the web",
        tool_names=["web_search"],
        metadata={"version": 1},
    )
    d = cap.to_dict()
    assert d["name"] == "search"
    assert d["tool_names"] == ["web_search"]
    assert d["metadata"]["version"] == 1


# ── EmployeeRegistry tests ────────────────────────────────────────────────────


def test_registry_register_and_get_type() -> None:
    reg = EmployeeRegistry()
    reg.register_type("echo", EchoEmployee)
    assert reg.is_type_registered("echo")
    assert reg.get_type("echo") is EchoEmployee


def test_registry_duplicate_raises() -> None:
    reg = EmployeeRegistry()
    reg.register_type("echo", EchoEmployee)
    with pytest.raises(ValueError, match="already registered"):
        reg.register_type("echo", EchoEmployee)


def test_registry_overwrite_allowed() -> None:
    reg = EmployeeRegistry()
    reg.register_type("echo", EchoEmployee)
    reg.register_type("echo", EchoEmployee, overwrite=True)
    assert reg.get_type("echo") is EchoEmployee


def test_registry_unregister_type() -> None:
    reg = EmployeeRegistry()
    reg.register_type("echo", EchoEmployee)
    reg.unregister_type("echo")
    assert not reg.is_type_registered("echo")


def test_registry_get_unknown_type_raises() -> None:
    reg = EmployeeRegistry()
    with pytest.raises(KeyError, match="not registered"):
        reg.get_type("unknown")


def test_registry_not_a_subclass_raises() -> None:
    reg = EmployeeRegistry()
    with pytest.raises(TypeError):
        reg.register_type("bad", object)  # type: ignore[arg-type]


def test_registry_create_returns_uninitialized() -> None:
    reg = EmployeeRegistry()
    reg.register_type("echo", EchoEmployee)
    emp = reg.create("echo")
    assert isinstance(emp, EchoEmployee)
    assert emp.state == EmployeeState.UNINITIALIZED


def test_registry_create_uses_provided_config() -> None:
    reg = EmployeeRegistry()
    reg.register_type("echo", EchoEmployee)
    cfg = _make_config(name="Alice")
    emp = reg.create("echo", config=cfg)
    assert emp.config.name == "Alice"


@pytest.mark.anyio
async def test_registry_spawn_returns_idle() -> None:
    reg = EmployeeRegistry()
    reg.register_type("echo", EchoEmployee)
    emp = await reg.spawn("echo")
    assert emp.state == EmployeeState.IDLE
    assert reg.instance_count() == 1
    await emp.stop()


@pytest.mark.anyio
async def test_registry_stop_instance_removes_it() -> None:
    reg = EmployeeRegistry()
    reg.register_type("echo", EchoEmployee)
    emp = await reg.spawn("echo")
    instance_id = emp.config.id
    await reg.stop_instance(instance_id)
    assert reg.instance_count() == 0
    assert reg.get_instance_or_none(instance_id) is None


@pytest.mark.anyio
async def test_registry_stop_all() -> None:
    reg = EmployeeRegistry()
    reg.register_type("echo", EchoEmployee)
    await reg.spawn("echo")
    await reg.spawn("echo")
    assert reg.instance_count() == 2
    await reg.stop_all()
    assert reg.instance_count() == 0


def test_registry_type_info() -> None:
    reg = EmployeeRegistry()
    reg.register_type("echo", EchoEmployee)
    info = reg.type_info("echo")
    assert info["name"] == "echo"
    assert info["class"] == "EchoEmployee"
    assert info["description"] == "Echoes instructions."
    assert info["default_model"] == "llama3:8b"
    assert len(info["capabilities"]) == 1


def test_registry_discover_registers_decorated_class() -> None:
    """@employee_type-decorated classes are picked up by discover()."""
    # Use a unique type name to avoid collisions with other tests
    unique_type = f"discover_test_{uuid.uuid4().hex[:8]}"

    @employee_type(unique_type)
    class DiscoverableEmployee(BaseEmployee):
        description = "Discoverable test employee."
        capabilities: list[EmployeeCapability] = []

        async def _execute(self, ctx: TaskContext) -> TaskResult:
            return TaskResult(task_id=ctx.task_id, output="ok")

    reg = EmployeeRegistry()
    discovered = reg.discover()
    assert unique_type in discovered
    assert reg.is_type_registered(unique_type)

    # Cleanup: remove from global set so it doesn't affect other tests
    _EMPLOYEE_REGISTRY_DISCOVERY.discard(DiscoverableEmployee)
    reg.unregister_type(unique_type)


def test_registry_discover_skips_already_registered() -> None:
    reg = EmployeeRegistry()
    reg.register_type("echo", EchoEmployee)
    # discover() should not raise even if echo was already registered manually
    discovered = reg.discover()
    # "echo" is NOT in _EMPLOYEE_REGISTRY_DISCOVERY (no decorator), so not discovered
    assert "echo" not in discovered


# ── EmployeeManager tests ─────────────────────────────────────────────────────


def _make_manager() -> EmployeeManager:
    """Return a fresh EmployeeManager with EchoEmployee pre-registered."""
    reg = EmployeeRegistry()
    reg.register_type("echo", EchoEmployee)
    reg.register_type("failing", FailingEmployee)
    return EmployeeManager(registry=reg)


@pytest.mark.anyio
async def test_manager_initialize() -> None:
    mgr = _make_manager()
    await mgr.initialize()
    assert mgr._initialized is True


@pytest.mark.anyio
async def test_manager_start_employee_returns_idle() -> None:
    mgr = _make_manager()
    await mgr.initialize()
    emp = await mgr.start_employee("echo", name="Bob")
    assert emp.state == EmployeeState.IDLE
    assert emp.config.name == "Bob"
    assert mgr.instance_count() == 1


@pytest.mark.anyio
async def test_manager_start_unknown_type_raises() -> None:
    mgr = _make_manager()
    await mgr.initialize()
    with pytest.raises(KeyError):
        await mgr.start_employee("nonexistent")


@pytest.mark.anyio
async def test_manager_stop_employee() -> None:
    mgr = _make_manager()
    await mgr.initialize()
    emp = await mgr.start_employee("echo")
    instance_id = emp.config.id
    await mgr.stop_employee(instance_id)
    assert mgr.instance_count() == 0


@pytest.mark.anyio
async def test_manager_list_instances() -> None:
    mgr = _make_manager()
    await mgr.initialize()
    await mgr.start_employee("echo", name="Alice")
    await mgr.start_employee("echo", name="Bob")
    listing = mgr.list_instances()
    assert len(listing) == 2
    names = {e["name"] for e in listing}
    assert names == {"Alice", "Bob"}


@pytest.mark.anyio
async def test_manager_get_status_shape() -> None:
    mgr = _make_manager()
    await mgr.initialize()
    emp = await mgr.start_employee("echo", name="Charlie")
    status = mgr.get_status(emp.config.id)
    assert status["employee_id"] == emp.config.id
    assert status["employee_type"] == "echo"
    assert status["state"] == "IDLE"
    assert status["name"] == "Charlie"


@pytest.mark.anyio
async def test_manager_restart_from_error() -> None:
    mgr = _make_manager()
    await mgr.initialize()
    emp = await mgr.start_employee("failing")
    # Run a task to put the employee into ERROR state
    await emp.run("fail")
    assert emp.state == EmployeeState.ERROR
    # Restart via manager
    await mgr.restart_employee(emp.config.id)
    assert emp.state == EmployeeState.IDLE


@pytest.mark.anyio
async def test_manager_shutdown_stops_all() -> None:
    mgr = _make_manager()
    await mgr.initialize()
    await mgr.start_employee("echo")
    await mgr.start_employee("echo")
    assert mgr.instance_count() == 2
    await mgr.shutdown()
    assert mgr.instance_count() == 0


@pytest.mark.anyio
async def test_manager_health_shape() -> None:
    mgr = _make_manager()
    await mgr.initialize()
    await mgr.start_employee("echo")
    health = await mgr.health()
    assert "total" in health
    assert "by_state" in health
    assert "registered_types" in health
    assert health["total"] == 1


# ── API endpoint tests ────────────────────────────────────────────────────────


def _make_mock_employee_service() -> MagicMock:
    """Return a MagicMock EmployeeService with all methods stubbed."""
    from datetime import datetime

    from app.schemas.employee import (
        EmployeeCapabilitySchema,
        EmployeeListResponse,
        EmployeeSchema,
        EmployeeStatusSchema,
        EmployeeTypeListResponse,
        EmployeeTypeSchema,
        StartEmployeeResponse,
        StopEmployeeResponse,
    )

    now = datetime.now(UTC)
    employee_id = str(uuid.uuid4())

    cap = EmployeeCapabilitySchema(
        name="echo", description="Echo the input", tool_names=[], metadata={}
    )
    employee_schema = EmployeeSchema(
        id=employee_id,
        name="Test Employee",
        role="tester",
        type="echo",
        model="llama3:8b",
        state="IDLE",
        description="Echoes instructions.",
        capabilities=[cap],
        tasks_run=0,
        tasks_failed=0,
        created_at=now,
        started_at=now,
    )
    status_schema = EmployeeStatusSchema(
        employee_id=employee_id,
        employee_type="echo",
        name="Test Employee",
        role="tester",
        model="llama3:8b",
        state="IDLE",
        description="Echoes instructions.",
        capabilities=[cap],
        tasks_run=0,
        tasks_failed=0,
        created_at=now,
        started_at=now,
    )

    svc = MagicMock()
    svc.start_employee = AsyncMock(
        return_value=StartEmployeeResponse(
            message="Employee started.",
            employee=employee_schema,
        )
    )
    svc.list_employees = AsyncMock(
        return_value=EmployeeListResponse(
            total=1,
            employees=[],
        )
    )
    svc.get_employee_status = AsyncMock(return_value=status_schema)
    svc.stop_employee = AsyncMock(
        return_value=StopEmployeeResponse(
            message="Employee stopped.",
            id=employee_id,
        )
    )
    svc.list_types = AsyncMock(
        return_value=EmployeeTypeListResponse(
            total=1,
            types=[
                EmployeeTypeSchema(
                    name="echo",
                    **{"class": "EchoEmployee"},
                    description="Echoes instructions.",
                    default_model="llama3:8b",
                    capabilities=[cap],
                )
            ],
        )
    )
    svc.restart_employee = AsyncMock(return_value=status_schema)
    return svc


@pytest.mark.anyio
async def test_api_list_employees_returns_200() -> None:
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    mock_svc = _make_mock_employee_service()
    with patch("app.api.v1.employees._get_employee_service", return_value=mock_svc):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/api/v1/employees")

    assert response.status_code == 200
    data = response.json()
    assert "employees" in data
    assert "total" in data


@pytest.mark.anyio
async def test_api_start_employee_returns_201() -> None:
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    mock_svc = _make_mock_employee_service()
    with patch("app.api.v1.employees._get_employee_service", return_value=mock_svc):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/v1/employees",
                json={"type": "echo", "name": "Alice"},
            )

    assert response.status_code == 201
    data = response.json()
    assert "employee" in data
    assert "message" in data


@pytest.mark.anyio
async def test_api_start_employee_unknown_type_returns_422() -> None:
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    mock_svc = _make_mock_employee_service()
    mock_svc.start_employee = AsyncMock(side_effect=KeyError("type 'bad' not found"))
    with patch("app.api.v1.employees._get_employee_service", return_value=mock_svc):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/v1/employees",
                json={"type": "bad"},
            )

    assert response.status_code == 422


@pytest.mark.anyio
async def test_api_get_employee_status_returns_200() -> None:
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    mock_svc = _make_mock_employee_service()
    employee_id = str(uuid.uuid4())
    with patch("app.api.v1.employees._get_employee_service", return_value=mock_svc):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get(f"/api/v1/employees/{employee_id}/status")

    assert response.status_code == 200
    data = response.json()
    assert "state" in data
    assert "employee_type" in data


@pytest.mark.anyio
async def test_api_get_employee_status_not_found_returns_404() -> None:
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    mock_svc = _make_mock_employee_service()
    mock_svc.get_employee_status = AsyncMock(side_effect=KeyError("not found"))
    with patch("app.api.v1.employees._get_employee_service", return_value=mock_svc):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/api/v1/employees/nonexistent/status")

    assert response.status_code == 404


@pytest.mark.anyio
async def test_api_stop_employee_returns_200() -> None:
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    mock_svc = _make_mock_employee_service()
    employee_id = str(uuid.uuid4())
    with patch("app.api.v1.employees._get_employee_service", return_value=mock_svc):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.delete(f"/api/v1/employees/{employee_id}")

    assert response.status_code == 200
    data = response.json()
    assert "message" in data
    assert "id" in data


@pytest.mark.anyio
async def test_api_stop_employee_not_found_returns_404() -> None:
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    mock_svc = _make_mock_employee_service()
    mock_svc.stop_employee = AsyncMock(side_effect=KeyError("not found"))
    with patch("app.api.v1.employees._get_employee_service", return_value=mock_svc):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.delete("/api/v1/employees/nonexistent")

    assert response.status_code == 404


@pytest.mark.anyio
async def test_api_list_types_returns_200() -> None:
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    mock_svc = _make_mock_employee_service()
    with patch("app.api.v1.employees._get_employee_service", return_value=mock_svc):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/api/v1/employees/types")

    assert response.status_code == 200
    data = response.json()
    assert "types" in data
    assert "total" in data


@pytest.mark.anyio
async def test_api_returns_503_when_kernel_not_initialized() -> None:
    """When the kernel is not initialized, the endpoint returns 503."""
    from fastapi import HTTPException
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    def raise_503() -> None:
        raise HTTPException(status_code=503, detail="not ready")

    with patch(
        "app.api.v1.employees._get_employee_service",
        side_effect=raise_503,
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/api/v1/employees")

    assert response.status_code == 503
