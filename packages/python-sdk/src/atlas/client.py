from __future__ import annotations

import asyncio
import json
import random
import re
import uuid
from collections.abc import Callable, Mapping, Sequence
from types import TracebackType
from typing import Any, NoReturn, Self, TypeVar

import httpx

from atlas import errors, models
from atlas.execution import ActionExecution
from atlas.reconciliation import ProviderLookup, look_up_next

T = TypeVar("T")

_RETRIED_STATUSES = frozenset({429, 502, 503, 504})
_ERRORS_BY_STATUS = {
    400: errors.InvalidRequestError,
    401: errors.AuthenticationError,
    404: errors.NotFoundError,
    422: errors.InvalidRequestError,
}


class Atlas:
    """Client for one Atlas project. Reuse one instance, and close it when done:

    async with Atlas("http://localhost:8000", api_key=key) as atlas: ...
    """

    def __init__(
        self,
        endpoint: str,
        *,
        api_key: str,
        timeout: float = 10.0,
        max_retries: int = 2,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        """`timeout` is in seconds and applies to each try, not to the whole call."""
        if not endpoint.startswith(("http://", "https://")):
            raise ValueError("endpoint must start with http:// or https://")
        # Checked here because HTTP libraries quote an invalid header in their errors.
        if not re.fullmatch(r"[!-~]+", api_key):
            raise ValueError("api_key is empty or contains invalid characters")
        if max_retries < 0:
            raise ValueError("max_retries must not be negative")
        self._max_retries = max_retries
        self._http = httpx.AsyncClient(
            base_url=f"{endpoint.rstrip('/')}/api/v1",
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            timeout=timeout,
            transport=transport,
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def register_action(
        self,
        *,
        name: str,
        operation_key: str,
        agent: str,
        resource: models.Resource,
        input: dict[str, Any],
        sensitive_fields: Sequence[str] = (),
    ) -> models.Action:
        """Create the action, or return the existing one for this operation key.

        Check the returned state: an earlier call may already have finished it.
        `sensitive_fields` holds JSON Pointers, such as "/card/number", to input
        fields that Atlas must not store.
        """
        if isinstance(sensitive_fields, str):
            raise TypeError("sensitive_fields must be a list of JSON Pointers, not a string")
        body = {
            "name": name,
            "operation_key": operation_key,
            "agent": agent,
            "resource": {"type": resource.type, "id": resource.id},
            "input": input,
            "sensitive_fields": list(sensitive_fields),
        }
        return await self._call("POST", "/actions", models.parse_action, body=body)

    def action(
        self,
        *,
        name: str,
        operation_key: str,
        agent: str,
        resource: models.Resource,
        input: dict[str, Any],
        sensitive_fields: Sequence[str] = (),
    ) -> ActionExecution:
        """Perform an action at most once at a time:

        async with atlas.action(...) as attempt:
            refund = await provider.refund(idempotency_key=attempt.idempotency_key)
            attempt.mark_applied(provider_reference=refund.id)

        Entering raises an ActionNotRunnableError, and the body does not run, unless
        Atlas grants this caller a claim. If the body raises, the outcome is reported
        as unknown unless it was marked first.
        """
        return ActionExecution(
            self,
            {
                "name": name,
                "operation_key": operation_key,
                "agent": agent,
                "resource": resource,
                "input": input,
                "sensitive_fields": sensitive_fields,
            },
        )

    async def look_up_next(self, lookups: Mapping[str, ProviderLookup]) -> bool:
        """Settle one action whose outcome is unknown, if a lookup is due.

        `lookups` maps action names to how their operations are found. Returns
        whether there was one, so that a scheduled job can call this until False.
        """
        return await look_up_next(self, lookups)

    async def run_lookups(
        self, lookups: Mapping[str, ProviderLookup], *, poll_seconds: float = 5.0
    ) -> NoReturn:
        """Keep settling unknown outcomes until cancelled. Run it as a background task.

        Several processes can run this together: each lookup goes to one of them.
        """
        while True:
            try:
                if await self.look_up_next(lookups):
                    continue
            except errors.AtlasUnavailableError:
                pass  # Atlas gives the lookup out again after its lease
            await asyncio.sleep(poll_seconds)

    async def get_action(self, action_id: uuid.UUID | str) -> models.Action:
        return await self._call("GET", f"/actions/{_uuid(action_id)}", models.parse_action)

    async def list_actions(
        self,
        *,
        state: models.ActionState | None = None,
        name: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> models.ActionPage:
        """Return one page, newest first. Pass `next_cursor` back to continue."""
        params = {"state": state, "name": name, "limit": limit, "cursor": cursor}
        return await self._call(
            "GET",
            "/actions",
            models.parse_action_page,
            params={key: value for key, value in params.items() if value is not None},
        )

    async def list_action_events(self, action_id: uuid.UUID | str) -> list[models.ActionEvent]:
        return await self._call(
            "GET", f"/actions/{_uuid(action_id)}/events", models.parse_events
        )

    async def list_agents(self) -> list[models.Agent]:
        return await self._call("GET", "/agents", models.parse_agents)

    async def _call(
        self,
        method: str,
        path: str,
        parse: Callable[[dict[str, Any]], T],
        *,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
    ) -> T:
        """Send a request that is safe to repeat, retrying while Atlas is unreachable.

        Every endpoint is safe to repeat: claims and reports identify themselves.
        """
        request_id = uuid.uuid4().hex  # the same for every try
        headers = {"X-Request-ID": request_id}
        _inject_trace_context(headers)
        content = None
        if body is not None:
            # Encoded here so that invalid Unicode reaches Atlas and gets its error.
            content = json.dumps(body, allow_nan=False).encode()
            headers["Content-Type"] = "application/json"

        for tries_left in range(self._max_retries, -1, -1):
            try:
                response = await self._http.request(
                    method, path, params=params, content=content, headers=headers
                )
            except httpx.RequestError as exc:
                failure: tuple[str, Exception | None] = (type(exc).__name__, exc)
            else:
                if response.status_code not in _RETRIED_STATUSES:
                    return _read(response, parse, request_id)
                failure = (f"HTTP {response.status_code}", None)
            if tries_left:
                await asyncio.sleep(_backoff(self._max_retries - tries_left))
        reason, cause = failure
        raise errors.AtlasUnavailableError(reason, request_id=request_id) from cause


def _read(
    response: httpx.Response, parse: Callable[[dict[str, Any]], T], request_id: str
) -> T:
    if response.status_code >= 500:
        raise errors.AtlasUnavailableError(
            f"HTTP {response.status_code}", request_id=request_id
        )
    try:
        body = response.json()
        if response.is_success:
            return parse(body)
        error = body["error"]
        code, message, details = error["code"], error["message"], error["details"]
    except (ValueError, KeyError, TypeError, AttributeError):
        # Usually a proxy or a wrong endpoint. The body is not quoted: it may be anything.
        raise errors.AtlasUnavailableError(
            f"HTTP {response.status_code} with an unexpected body", request_id=request_id
        ) from None
    kind = _ERRORS_BY_STATUS.get(response.status_code, errors.AtlasAPIError)
    if code == "OPERATION_KEY_CONFLICT":
        kind = errors.OperationKeyConflictError
    raise kind(
        response.status_code, code, message, details=details, request_id=request_id
    )


def _backoff(attempt: int) -> float:
    """0.25 s, 0.5 s, 1 s, ... up to 4 s, with jitter so that clients spread out."""
    return min(0.25 * 2**attempt, 4.0) * random.uniform(0.5, 1.0)


def _uuid(value: uuid.UUID | str) -> uuid.UUID:
    return value if isinstance(value, uuid.UUID) else uuid.UUID(value)


def _inject_trace_context(headers: dict[str, str]) -> None:
    """Continue the caller's OpenTelemetry trace, if OpenTelemetry is installed."""
    try:
        from opentelemetry import propagate
    except ImportError:
        return
    propagate.inject(headers)
