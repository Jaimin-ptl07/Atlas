"""Logs and times every request, by route and never by its full address."""

import logging
import re
import time

from prometheus_client import Histogram
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("app.access")

REQUESTS = Histogram(
    "atlas_http_request_seconds",
    "Time to answer a request",
    ("method", "route", "status"),
    buckets=(0.01, 0.025, 0.05, 0.1, 0.15, 0.25, 0.5, 1, 2.5, 5, 10),
)
_TRACE = re.compile(r"[0-9a-f]{2}-([0-9a-f]{32})-[0-9a-f]{16}-[0-9a-f]{2}")
_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})


def _route(scope: Scope) -> str:
    """The path with the names of its parameters: /api/v1/actions/{action_id}."""
    if scope.get("route") is None:
        return "unknown"
    names = {str(value): f"{{{name}}}" for name, value in scope.get("path_params", {}).items()}
    return "/".join(names.get(part, part) for part in scope["path"].split("/"))


class AccessLogMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        status = 500  # unless the application answers
        started = time.perf_counter()

        async def watch(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self._app(scope, receive, watch)
        finally:
            seconds = time.perf_counter() - started
            # Labels come from us, not from the caller, so their number is limited.
            route = _route(scope)
            method = scope["method"] if scope["method"] in _METHODS else "other"
            if route not in ("/health", "/ready", "/metrics"):
                REQUESTS.labels(method, route, status).observe(seconds)
                fields = {
                    "method": method,
                    "route": route,
                    "status": status,
                    "duration_ms": round(seconds * 1000, 1),
                }
                if trace := _TRACE.fullmatch(Headers(scope=scope).get("traceparent", "")):
                    fields["trace_id"] = trace[1]
                logger.info("%s %s %d", method, route, status, extra=fields)
