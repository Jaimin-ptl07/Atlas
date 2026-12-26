"""The real API, with GET /pool-waits: seconds that requests waited for a connection."""

import json
import time

from sqlalchemy.pool import QueuePool

from app.main import app as real_app

_waits: list[float] = []
_get = QueuePool._do_get


def _timed_get(pool: QueuePool) -> object:
    started = time.perf_counter()
    try:
        return _get(pool)
    finally:
        _waits.append(time.perf_counter() - started)


QueuePool._do_get = _timed_get


async def app(scope, receive, send):
    if scope["type"] == "http" and scope["path"] == "/pool-waits":
        body, _waits[:] = json.dumps(_waits).encode(), []
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": body})
    else:
        await real_app(scope, receive, send)
