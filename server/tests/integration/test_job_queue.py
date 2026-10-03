"""Redis transport round-trip (skips if Redis is not running)."""

import pytest


@pytest.fixture
async def queue():
    from app.queueing.redis_queue import JobQueue

    q = JobQueue("redis://localhost:6379/0")
    try:
        await q._redis.ping()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"Redis not reachable: {exc}")
    await q.clear()
    yield q
    await q.close()


async def test_push_pop_fifo(queue):
    await queue.push("job-1")
    await queue.push("job-2")
    assert await queue.pop(timeout=1) == "job-1"
    assert await queue.pop(timeout=1) == "job-2"


async def test_pop_empty_returns_none(queue):
    assert await queue.pop(timeout=1) is None
