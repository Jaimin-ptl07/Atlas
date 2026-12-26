import asyncio
import logging
import signal
import sys
from functools import partial

import app.model_registry  # noqa: F401 - relationships between every table
from app.modules.attempts import expire_leases
from app.modules.notifications.delivery import deliver_events
from app.modules.reconciliation.service import expire_lookups
from app.shared.auth.throttle import delete_old_records
from app.shared.config import get_settings
from app.shared.database.session import dispose_async_engine, get_async_session_factory
from app.shared.observability import configure_logging
from app.workers.health import show_life
from app.workers.loop import Job, run_worker


def jobs() -> list[Job]:
    settings, sessions = get_settings(), get_async_session_factory()
    sweep = settings.lease_sweep_seconds
    return [
        Job("Expired leases", partial(expire_leases, sessions), sweep),
        Job("Expired lookups", partial(expire_lookups, sessions, settings.max_lookups), sweep),
        Job("Deleted old sign-in records", partial(delete_old_records, sessions), 3600),
        Job("Signs of life", show_life, 5),
        Job("Sent events", partial(deliver_events, sessions), settings.outbox_poll_seconds),
    ]


async def main() -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for received in (signal.SIGINT, signal.SIGTERM):
        # Unlike loop.add_signal_handler, this also works on Windows.
        signal.signal(received, lambda *_: loop.call_soon_threadsafe(stop.set))
    try:
        await run_worker(jobs(), stop)
    finally:
        await dispose_async_engine()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # logs whole webhook URLs
    configure_logging(get_settings().log_format)
    # psycopg cannot use the default Windows event loop.
    asyncio.run(
        main(), loop_factory=asyncio.SelectorEventLoop if sys.platform == "win32" else None
    )
