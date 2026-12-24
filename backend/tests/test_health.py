import httpx
import pytest

from app.api import health
from app.config import settings
from app.main import app


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_health_is_ok_when_all_services_run(client):
    response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "services": {"postgres": "ok", "redis": "ok", "qdrant": "ok"},
    }


async def test_health_names_the_service_that_is_down(client, monkeypatch):
    monkeypatch.setattr(settings, "redis_url", "redis://127.0.0.1:1/0")  # nothing listens here

    response = await client.get("/health")

    assert response.status_code == 503
    assert response.json() == {
        "status": "degraded",
        "services": {"postgres": "ok", "redis": "down", "qdrant": "ok"},
    }


async def test_health_reports_a_hanging_service_as_down(client, monkeypatch):
    async def hang():
        await health.asyncio.sleep(60)

    monkeypatch.setattr(health, "check_qdrant", hang)
    monkeypatch.setattr(health, "CHECK_TIMEOUT_SECONDS", 0.5)

    response = await client.get("/health")

    assert response.status_code == 503
    assert response.json()["services"]["qdrant"] == "down"
