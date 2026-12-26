import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.attempts import expire_leases

logger = logging.getLogger(__name__)


async def run_worker(
    sessions: async_sessionmaker[AsyncSession], stop: asyncio.Event, *, interval: float
) -> None:
    """Expire leases until told to stop. Survives an unavailable database."""
    logger.info("Worker started")
    while not stop.is_set():
        try:
            if expired := await expire_leases(sessions):
                logger.info("Expired %d leases", expired)
        except Exception as exc:  # noqa: BLE001 - try again at the next interval
            # Type only: driver messages can contain host and user names.
            logger.error("Lease sweep failed: %s", type(exc).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except TimeoutError:
            pass
    logger.info("Worker stopped")
