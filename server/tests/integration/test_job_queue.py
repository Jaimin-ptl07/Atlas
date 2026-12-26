"""Redis transport round-trip (skips if Redis is not running)."""

import pytest


@pytest.fixture
async def queue():
    from app.legacy.documents.queueing.redis_queue import JobQueue

    # Isolated queue name: a running dev worker BLPOPs atlas:jobs on this
    # same Redis and would steal the test's messages mid-flight.
    q = JobQueue("redis://localhost:6379/0", name="atlas:jobs:test")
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


async def test_queue_configured_for_blocking_reads(queue):
    """redis-py 8.x arms an effective socket_timeout of 5s on connections,
    which kills BLPOP(timeout>=5) — the worker's exact pop pattern.

    Assert on the EFFECTIVE connection attribute, not connection_kwargs:
    the default 5 never appears in kwargs (seen live: orig_socket_timeout=5).
    """
    conn = await queue._redis.connection_pool.get_connection("blpop")
    try:
        assert conn.socket_timeout is None
    finally:
        await queue._redis.connection_pool.release(conn)
