"""Redis as pure transport (ADR-0001): job-id messages, nothing else.

The jobs table in Postgres is the source of truth; losing every message
in here costs latency, never correctness — the sweeper re-pushes.
"""

from functools import lru_cache

from redis.asyncio import Redis


class JobQueue:
    def __init__(self, url: str, name: str = "atlas:jobs") -> None:
        self._name = name
        # socket_timeout=None: redis-py 8.x arms an effective 5s default,
        # which races (and kills) BLPOP with timeout>=5 — the worker's pop.
        self._redis = Redis.from_url(url, decode_responses=True, socket_timeout=None)

    async def push(self, job_id: str) -> None:
        await self._redis.rpush(self._name, job_id)

    async def pop(self, timeout: int = 5) -> str | None:
        item = await self._redis.blpop(self._name, timeout=timeout)
        return item[1] if item else None

    async def clear(self) -> None:
        await self._redis.delete(self._name)

    async def close(self) -> None:
        await self._redis.aclose()


@lru_cache
def get_job_queue() -> JobQueue:
    from app.shared.config import get_settings

    return JobQueue(get_settings().redis_url)
