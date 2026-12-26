"""Find out what happened to actions whose outcome is unknown.

Lookups run in your process, because it has the provider's credentials.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Protocol

from atlas import errors, models

if TYPE_CHECKING:
    from atlas.client import Atlas


class ProviderLookup(Protocol):
    """How to find one kind of operation at its provider."""

    absence_proven_after: timedelta | None
    """How long after the call the provider is certain to show an operation it did.

    From then on, finding nothing proves that it never happened, and Atlas may let the
    agent try again. Include the longest time your own call can still be on its way.
    Use None unless the provider documents this: a person then decides.
    """

    async def find(self, action: models.Action, idempotency_key: str) -> str | None:
        """Return the provider's reference for the operation, or None if it is not there.

        Raise if you cannot tell, for example when the provider does not answer.
        """
        ...


async def look_up_next(client: Atlas, lookups: Mapping[str, ProviderLookup]) -> bool:
    task = await client._call(
        "POST",
        "/reconciliation/lookups",
        lambda body: body["lookup"],
        body={"action_names": list(lookups)},
    )
    if task is None:
        return False
    action = models.parse_action(task["action"])
    body = await _ask(lookups[action.name], action, task) | {
        "lookup_number": task["lookup_number"]
    }
    try:
        await client._call(
            "POST",
            f"/reconciliation/lookups/{task['request_id']}/answers",
            lambda reply: reply["state"],
            body=body,
        )
    except errors.AtlasAPIError as refusal:
        # Someone settled it meanwhile, or this lookup took too long.
        if refusal.code != "LOOKUP_NOT_CURRENT":
            raise
    return True


async def _ask(
    lookup: ProviderLookup, action: models.Action, task: dict[str, Any]
) -> dict[str, Any]:
    try:
        # Leaves time to send the answer before Atlas gives the lookup to someone else.
        async with asyncio.timeout(task["lease_seconds"] * 0.8):
            reference = await lookup.find(action, task["idempotency_key"])
        if reference is None:
            proven = lookup.absence_proven_after
            seconds = None if proven is None else proven.total_seconds()
            return {"result": "not_found", "absence_proven_after_seconds": seconds}
        if not isinstance(reference, str) or not 1 <= len(reference) <= 255:
            return {"result": "failed", "reason": "The lookup returned an invalid reference"}
        return {"result": "found", "provider_reference": reference}
    except Exception as exc:  # noqa: BLE001 - whatever the lookup raises, Atlas tries again
        # Type only: exception messages can contain customer data.
        return {"result": "failed", "reason": type(exc).__name__}
