import asyncio

import pytest
from sqlalchemy.exc import OperationalError

from app.api import health as health_module


async def test_health_does_not_touch_the_database(api_client, monkeypatch):
    async def _fail():
        raise AssertionError("liveness must not depend on the database")

    monkeypatch.setattr(health_module, "ping_database", _fail)

    response = await api_client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "desc": "All systems operational"}


async def test_ready_when_database_answers(api_client, monkeypatch):
    async def _ok():
        return None

    monkeypatch.setattr(health_module, "ping_database", _ok)

    response = await api_client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "desc": "Service is ready"}


@pytest.mark.parametrize("error", [OperationalError("SELECT 1", {}, Exception("host=secret-db")), OSError("secret-db")])
async def test_not_ready_when_database_fails(api_client, monkeypatch, caplog, error):
    async def _down():
        raise error

    monkeypatch.setattr(health_module, "ping_database", _down)

    response = await api_client.get("/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "desc": "Database is unavailable"}
    assert "secret-db" not in caplog.text


async def test_not_ready_when_database_hangs(api_client, monkeypatch):
    async def _hang():
        await asyncio.sleep(60)

    monkeypatch.setattr(health_module, "ping_database", _hang)
    monkeypatch.setattr(health_module, "READY_TIMEOUT_SECONDS", 0.05)

    response = await api_client.get("/ready")

    assert response.status_code == 503
