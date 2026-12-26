"""Run one action under a claim (docs/architecture/action-lifecycle.md)."""

from __future__ import annotations

import asyncio
import time
import uuid
from types import TracebackType
from typing import TYPE_CHECKING, Any

from atlas import errors, models

if TYPE_CHECKING:
    from atlas.client import Atlas


class Attempt:
    """The exclusive right to perform an action once, while its lease lasts.

    Say what happened with one mark_ method. Saying nothing means "unknown".
    """

    def __init__(self, action: models.Action, claim: dict[str, Any], asked_at: float) -> None:
        self.action = action
        self.id = uuid.UUID(claim["attempt_id"])
        self.idempotency_key: str = claim["idempotency_key"]
        """Send this to the provider. It is the same for every attempt of the action."""
        self._fencing_token: int = claim["fencing_token"]
        self._lease_seconds: float = claim["lease_seconds"]
        self._deadline = asked_at + self._lease_seconds
        self._report: dict[str, Any] | None = None

    @property
    def lease_is_valid(self) -> bool:
        """False once Atlas may consider this attempt dead.

        Check it before calling the provider if anything slow came first.
        """
        return time.monotonic() < self._deadline

    def mark_applied(self, *, provider_reference: str) -> None:
        """The effect happened; the provider confirmed it with this reference."""
        # Atlas would refuse these only after the body has ended.
        if not isinstance(provider_reference, str) or not 1 <= len(provider_reference) <= 255:
            raise ValueError("provider_reference must be text of 1 to 255 characters")
        self._mark(
            {"outcome": "applied", "receipt": {"provider_reference": provider_reference}}
        )

    def mark_not_applied(self, *, reason: str, retriable: bool) -> None:
        """The effect certainly did not happen. A timeout is not certainty."""
        self._mark({"outcome": "not_applied", "retriable": retriable, "reason": _reason(reason)})

    def mark_unknown(self, *, reason: str) -> None:
        """The effect may have happened."""
        self._mark({"outcome": "unknown", "reason": _reason(reason)})

    def _mark(self, report: dict[str, Any]) -> None:
        if self._report is not None:
            raise RuntimeError("This attempt already has an outcome")
        self._report = report


class ActionExecution:
    """What Atlas.action() returns. Use it once, with `async with`."""

    def __init__(self, client: Atlas, request: dict[str, Any]) -> None:
        self._client = client
        self._request = request
        self._attempt: Attempt | None = None
        self._heartbeats: asyncio.Task[None] | None = None

    async def __aenter__(self) -> Attempt:
        if self._attempt is not None:
            raise RuntimeError("Call atlas.action() again for another attempt")
        action = await self._client.register_action(**self._request)
        action.ensure_authorized()
        # Counted from before the request, so this side always gives up first.
        asked_at = time.monotonic()
        attempt = Attempt(action, await self._claim(action), asked_at)
        self._attempt = attempt
        if not attempt.lease_is_valid:
            attempt.mark_not_applied(reason="The lease ran out before the start", retriable=True)
            await self._send_report(attempt)
            raise errors.LeaseLostError(action)
        self._heartbeats = asyncio.create_task(self._keep_alive(attempt))
        return attempt

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        attempt, heartbeats = self._attempt, self._heartbeats
        assert attempt is not None and heartbeats is not None
        heartbeats.cancel()
        await asyncio.wait({heartbeats})

        forgotten = attempt._report is None
        if forgotten:
            # Type only: exception messages can contain customer data.
            reason = exc_type.__name__ if exc_type else "The code reported no outcome"
            attempt.mark_unknown(reason=reason)
        try:
            await self._send_report(attempt)
        except errors.OutcomeNotRecordedError as failure:
            if exc is None:
                raise
            exc.add_note(str(failure))
        if forgotten and exc is None:
            raise errors.OutcomeNotReportedError(attempt.action)

    async def _claim(self, action: models.Action) -> dict[str, Any]:
        # The same ID on every retry of this call, so a lost response is not a lost claim.
        body = {"claim_request_id": str(uuid.uuid4())}
        try:
            return await self._client._call(
                "POST", f"/actions/{action.id}/claims", _claim_fields, body=body
            )
        except errors.AtlasAPIError as refusal:
            if refusal.code == "LEASE_EXPIRED":
                raise errors.LeaseLostError(action) from refusal
            if refusal.code != "ACTION_NOT_CLAIMABLE":
                raise
            latest = await self._client.get_action(action.id)
            latest.ensure_authorized()
            raise errors.ActionNotRunnableError(latest) from refusal

    async def _keep_alive(self, attempt: Attempt) -> None:
        """Extend the lease until cancelled, or until Atlas refuses."""
        while attempt.lease_is_valid:
            await asyncio.sleep(attempt._lease_seconds / 3)
            asked_at = time.monotonic()
            try:
                lease = await self._client._call(
                    "POST",
                    self._path(attempt, "heartbeat"),
                    lambda body: float(body["lease_seconds"]),
                    body={"fencing_token": attempt._fencing_token},
                )
            except errors.AtlasUnavailableError:
                continue
            except errors.AtlasAPIError:
                attempt._deadline = asked_at
                return
            attempt._deadline = asked_at + lease

    async def _send_report(self, attempt: Attempt) -> None:
        assert attempt._report is not None
        body = attempt._report | {"fencing_token": attempt._fencing_token}
        try:
            state = await self._client._call(
                "POST", self._path(attempt, "outcomes"), lambda reply: reply["state"], body=body
            )
        except errors.AtlasError as failure:
            raise errors.OutcomeNotRecordedError(attempt.action, str(failure)) from failure
        expected = {
            "applied": {models.ActionState.SUCCEEDED},
            "unknown": {models.ActionState.OUTCOME_UNKNOWN},
        }.get(body["outcome"])
        if expected is not None and state not in expected:
            raise errors.OutcomeNotRecordedError(
                attempt.action, f"the lease had expired and the state is {state}"
            )

    def _path(self, attempt: Attempt, operation: str) -> str:
        return f"/actions/{attempt.action.id}/attempts/{attempt.id}/{operation}"


def _reason(text: str) -> str:
    """Never lose an outcome because its explanation is unusable."""
    return str(text).replace("\x00", "")[:500] or "No reason given"


def _claim_fields(body: dict[str, Any]) -> dict[str, Any]:
    fields = ("attempt_id", "fencing_token", "lease_seconds", "idempotency_key")
    return {name: body[name] for name in fields}
