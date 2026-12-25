"""Worker entrypoint: python -m app.legacy.documents.worker.

Two tasks share one loop:
  consumer — BLPOP the Redis list, run each claimed job to completion.
  sweeper  — every 30s: reclaim expired leases, re-push due queued jobs.
SIGTERM finishes the current job, then exits (the lease covers a kill -9).
"""

import asyncio
import logging
import signal

from app.legacy.documents.queueing.redis_queue import get_job_queue
from app.legacy.documents.storage.s3 import get_object_storage
from app.legacy.documents.worker.handlers import default_handlers
from app.legacy.documents.worker.pipeline import WorkerDeps, process_one, run_sweep_once
from app.shared.config import get_settings
from app.shared.database.session import get_async_session_factory

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
logger = logging.getLogger("atlas.worker")

BRPOP_TIMEOUT_S = 5
SWEEP_INTERVAL_S = 30


async def main() -> None:
    settings = get_settings()
    storage = get_object_storage()
    await storage.ensure_bucket()
    deps = WorkerDeps(
        session_factory=get_async_session_factory(),
        queue=get_job_queue(),
        handlers=default_handlers(storage, settings),
    )

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)  # finish current job, then exit

    async def consumer() -> None:
        while not stop.is_set():
            try:
                job_id = await deps.queue.pop(timeout=BRPOP_TIMEOUT_S)
            except Exception:
                logger.exception("queue pop failed; retrying")
                await asyncio.sleep(1)
                continue
            if job_id is None:
                continue
            logger.info("claimed wake-up %s", job_id)
            try:
                outcome = await process_one(deps, job_id)
                logger.info("job %s -> %s", job_id, outcome)
            except Exception:
                logger.exception("process_one crashed for %s", job_id)

    async def sweeper() -> None:
        while not stop.is_set():
            try:
                await run_sweep_once(deps)
            except Exception:
                logger.exception("sweep failed")
            try:
                await asyncio.wait_for(stop.wait(), timeout=SWEEP_INTERVAL_S)
            except TimeoutError:
                pass  # sweep interval elapsed

    logger.info(
        "worker up (lease=%ss, retry_delay=%ss)",
        settings.job_lease_seconds,
        settings.job_retry_delay_seconds,
    )
    await asyncio.gather(consumer(), sweeper())
    logger.info("worker stopped cleanly")


if __name__ == "__main__":
    asyncio.run(main())
