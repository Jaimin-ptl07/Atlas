"""Readiness against real PostgreSQL, and against a port nobody listens on."""

import pytest

from app.shared.config import get_settings
from app.shared.database import session as db_session


@pytest.fixture
async def fresh_engine():
    get_settings.cache_clear()
    await db_session.dispose_async_engine()
    yield
    await db_session.dispose_async_engine()
    get_settings.cache_clear()


async def test_ready_with_real_database(admin_engine, fresh_engine, api_client):
    response = await api_client.get("/ready")

    assert response.status_code == 200


async def test_not_ready_with_unreachable_database(monkeypatch, fresh_engine, api_client):
    monkeypatch.setenv("ATLAS_DATABASE_URL", "postgresql+psycopg_async://u:p@127.0.0.1:1/none")

    response = await api_client.get("/ready")

    assert response.status_code == 503
