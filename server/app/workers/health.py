"""`python -m app.workers.health` fails unless the worker on this machine is running."""

import sys
import tempfile
import time
from pathlib import Path

SIGN_OF_LIFE = Path(tempfile.gettempdir()) / "atlas-worker-alive"
MAX_AGE_SECONDS = 30


async def show_life() -> int:
    SIGN_OF_LIFE.touch()
    return 0


def is_alive() -> bool:
    try:
        return time.time() - SIGN_OF_LIFE.stat().st_mtime < MAX_AGE_SECONDS
    except FileNotFoundError:
        return False


if __name__ == "__main__":
    sys.exit(not is_alive())
