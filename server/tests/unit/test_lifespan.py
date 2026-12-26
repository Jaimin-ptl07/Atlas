"""Shutdown releases long-lived clients, and only those that were created."""

import pytest

from app.legacy.documents.queueing.redis_queue import JobQueue, get_job_queue
from app.main import create_app, lifespan
from app.shared.config import get_settings
from app.shared.database import session as db_session


@pytest.fixture(autouse=True)
def _clean_caches(monkeypatch):
    def _clear():
        get_settings.cache_clear()
        db_session.get_async_engine.cache_clear()
        db_session.get_async_session_factory.cache_clear()
        get_job_queue.cache_clear()

    monkeypatch.setenv("ATLAS_DATABASE_URL", "sqlite+aiosqlite:///:memory:")
    _clear()
    yield
    _clear()


async def test_shutdown_disposes_engine_and_closes_queue(monkeypatch):
    closed = []

    async def _close(self):
        closed.append(True)

    monkeypatch.setattr(JobQueue, "close", _close)

    async with lifespan(create_app()):
        await db_session.ping_database()
        engine = db_session.get_async_engine()
        pool = engine.pool
        get_job_queue()

    assert engine.pool is not pool  # dispose() replaces the pool
    assert closed == [True]
    # A later startup in the same process must not reuse closed clients.
    assert db_session.get_async_engine.cache_info().currsize == 0
    assert db_session.get_async_session_factory.cache_info().currsize == 0
    assert get_job_queue.cache_info().currsize == 0


async def test_shutdown_disposes_engine_even_if_queue_close_fails(monkeypatch):
    async def _close(self):
        raise ConnectionError("redis gone")

    monkeypatch.setattr(JobQueue, "close", _close)

    with pytest.raises(ConnectionError):
        async with lifespan(create_app()):
            db_session.get_async_engine()
            get_job_queue()

    assert db_session.get_async_engine.cache_info().currsize == 0


async def test_shutdown_does_not_create_unused_clients():
    async with lifespan(create_app()):
        pass

    assert db_session.get_async_engine.cache_info().misses == 0
    assert get_job_queue.cache_info().misses == 0
