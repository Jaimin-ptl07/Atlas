"""Limits on what one caller can send."""

import hashlib
import math
import time
from collections import OrderedDict

from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


def _is_versioned(scope: Scope) -> bool:
    return scope["type"] == "http" and scope["path"].startswith("/api/")


class BodyLimitMiddleware:
    """Stop reading a request body that is too large."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self._app = app
        self._max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not _is_versioned(scope):
            await self._app(scope, receive, send)
            return
        declared = Headers(scope=scope).get("content-length", "")
        received = int(declared) if declared.isdecimal() and len(declared) < 20 else 0
        too_large = received > self._max_bytes
        received = 0

        async def limited() -> Message:
            nonlocal received
            # Raised where the body is read, so the usual error handler answers.
            if too_large:
                raise HTTPException(413, "The request is too large.")
            message = await receive()
            received += len(message.get("body", b""))
            if received > self._max_bytes:
                raise HTTPException(413, "The request is too large.")
            return message

        await self._app(scope, limited, send)


class RateLimitMiddleware:
    """Allow each credential a steady rate, and twice that in a burst.

    Counted in this process only: several processes together allow more. Requests
    without a valid credential need a limit in the proxy.
    """

    MAX_CREDENTIALS = 10_000

    def __init__(self, app: ASGIApp, per_second: float) -> None:
        self._app = app
        self._rate = per_second
        self._burst = per_second * 2
        self._buckets: OrderedDict[bytes, tuple[float, float]] = OrderedDict()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        credential = Headers(scope=scope).get("authorization") if _is_versioned(scope) else None
        # The whole credential, not only its public ID: otherwise anyone who knows the ID
        # could use up its owner's allowance.
        wait = self._take(hashlib.sha256(credential.encode()).digest()) if credential else 0.0
        if wait <= 0:
            await self._app(scope, receive, send)
            return
        error = {"code": "RATE_LIMITED", "message": "Too many requests.", "details": {}}
        headers = {"Retry-After": str(math.ceil(wait))}
        await JSONResponse({"error": error}, 429, headers)(scope, receive, send)

    def _take(self, key: bytes) -> float:
        """Use one token. Returns how long to wait if there is none."""
        now = time.monotonic()
        tokens, updated = self._buckets.pop(key, (self._burst, now))
        tokens = min(self._burst, tokens + (now - updated) * self._rate)
        allowed = tokens >= 1
        self._buckets[key] = (tokens - 1 if allowed else tokens, now)
        if len(self._buckets) > self.MAX_CREDENTIALS:
            self._buckets.popitem(last=False)
        return 0.0 if allowed else (1 - tokens) / self._rate
