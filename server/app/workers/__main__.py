import asyncio
import logging
import signal
import sys

import app.model_registry  # noqa: F401 - relationships between every table
from app.shared.config import get_settings
from app.shared.database.session import dispose_async_engine, get_async_session_factory
from app.workers.loop import run_worker


async def main() -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for received in (signal.SIGINT, signal.SIGTERM):
        # Unlike loop.add_signal_handler, this also works on Windows.
        signal.signal(received, lambda *_: loop.call_soon_threadsafe(stop.set))
    try:
        await run_worker(
            get_async_session_factory(), stop, interval=get_settings().lease_sweep_seconds
        )
    finally:
        await dispose_async_engine()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    # psycopg cannot use the default Windows event loop.
    asyncio.run(
        main(), loop_factory=asyncio.SelectorEventLoop if sys.platform == "win32" else None
    )
