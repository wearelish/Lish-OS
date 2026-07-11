"""Tests for the /api/v1/health endpoint."""

from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_health_returns_200() -> None:
    mock_db = AsyncMock()
    mock_db.execute = AsyncMock()
    mock_redis = AsyncMock()
    mock_redis.ping = AsyncMock()

    with (
        patch("app.api.v1.health.get_db", return_value=mock_db),
        patch("app.api.v1.health.get_redis", return_value=mock_redis),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/api/v1/health")

    assert response.status_code == 200
    data = response.json()
    assert "status" in data
    assert "version" in data
    assert "services" in data
