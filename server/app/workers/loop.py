import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Job:
    name: str
    # Does one batch and returns how many items it handled.
    run: Callable[[], Awaitable[int]]
    # How long to wait, in seconds, once there is nothing to do.
    interval: float


async def run_worker(jobs: Sequence[Job], stop: asyncio.Event) -> None:
    """Run every job until told to stop, each at its own pace."""
    logger.info("Worker started")
    await asyncio.gather(*(_repeat(job, stop) for job in jobs))
    logger.info("Worker stopped")


async def _repeat(job: Job, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            if handled := await job.run():
                logger.info("%s: %d", job.name, handled)
                continue
        except Exception as exc:  # noqa: BLE001 - for example, the database is down
            # Type only: driver messages can contain host and user names.
            logger.error("%s failed: %s", job.name, type(exc).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=job.interval)
        except TimeoutError:
            pass
