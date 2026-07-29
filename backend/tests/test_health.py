"""Tests for the health check endpoint — GET /api/v1/health.

Uses httpx's ASGITransport to call the live FastAPI app in-process
without spinning up a real server.  The database and Redis dependencies
are mocked so the tests run without any external services.

FastAPI resolves ``Depends(_get_health_service)`` using the function
object captured at router-registration time, so ``unittest.mock.patch``
on the module-level name has no effect.  We use ``app.dependency_overrides``
instead, which is the standard FastAPI mechanism for replacing dependencies
in tests.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.v1.health import _get_health_service
from app.main import app


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


# ── Helpers ───────────────────────────────────────────────────────────────────


def _make_healthy_service() -> MagicMock:
    """Return a mock HealthService whose check() resolves to a healthy response."""
    from app.schemas.health import HealthResponseSchema, ServiceHealthSchema

    mock_service = MagicMock()
    mock_service.check = AsyncMock(
        return_value=HealthResponseSchema(
            status="healthy",
            version="0.1.0",
            environment="development",
            services=ServiceHealthSchema(database="healthy", cache="healthy"),
        )
    )
    return mock_service


def _make_degraded_service() -> MagicMock:
    """Return a mock HealthService whose check() resolves to a degraded response."""
    from app.schemas.health import HealthResponseSchema, ServiceHealthSchema

    mock_service = MagicMock()
    mock_service.check = AsyncMock(
        return_value=HealthResponseSchema(
            status="degraded",
            version="0.1.0",
            environment="development",
            services=ServiceHealthSchema(database="unhealthy", cache="healthy"),
        )
    )
    return mock_service


# ── Tests ─────────────────────────────────────────────────────────────────────


@pytest.mark.anyio
async def test_health_returns_200_when_healthy() -> None:
    """GET /api/v1/health returns 200 when all services are healthy."""
    mock_service = _make_healthy_service()
    app.dependency_overrides[_get_health_service] = lambda: mock_service
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/api/v1/health")
    finally:
        app.dependency_overrides.pop(_get_health_service, None)

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["version"] == "0.1.0"
    assert "services" in data
    assert data["services"]["database"] == "healthy"
    assert data["services"]["cache"] == "healthy"


@pytest.mark.anyio
async def test_health_returns_200_when_degraded() -> None:
    """GET /api/v1/health returns 200 even when status is degraded.

    HTTP 200 is correct here — the endpoint itself succeeded; the body
    communicates the degraded state.  Callers should inspect ``status``.
    """
    mock_service = _make_degraded_service()
    app.dependency_overrides[_get_health_service] = lambda: mock_service
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/api/v1/health")
    finally:
        app.dependency_overrides.pop(_get_health_service, None)

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "degraded"
    assert data["services"]["database"] == "unhealthy"


@pytest.mark.anyio
async def test_health_response_has_required_fields() -> None:
    """Health response always contains status, version, environment, services."""
    mock_service = _make_healthy_service()
    app.dependency_overrides[_get_health_service] = lambda: mock_service
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/api/v1/health")
    finally:
        app.dependency_overrides.pop(_get_health_service, None)

    data = response.json()
    for field in ("status", "version", "environment", "services"):
        assert field in data, f"Missing required field: {field}"
    for svc in ("database", "cache"):
        assert svc in data["services"], f"Missing service field: {svc}"
