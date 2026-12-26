"""The refund tool, and how to find out what became of a refund."""

from datetime import timedelta

import httpx

from atlas import Action, Atlas, Resource


class Payments:
    """A client for the payment provider. Its credentials would stay in this process."""

    # The provider shows a refund as soon as it is paid. Our own request can be on its way
    # for as long as we wait for it, so this leaves a wide margin above that.
    absence_proven_after = timedelta(seconds=10)

    def __init__(self, url: str, *, timeout: float = 2) -> None:
        self._http = httpx.AsyncClient(base_url=url, timeout=timeout)

    async def refund(self, order: str, amount: int, *, idempotency_key: str) -> str:
        response = await self._http.post(
            "/refunds",
            json={"order": order, "amount": amount},
            headers={"Idempotency-Key": idempotency_key},
        )
        response.raise_for_status()
        return response.json()["id"]

    async def find(self, action: Action, idempotency_key: str) -> str | None:
        """Lets Atlas settle unknown outcomes (atlas.ProviderLookup)."""
        response = await self._http.get("/refunds", params={"idempotency_key": idempotency_key})
        response.raise_for_status()
        refunds = response.json()["refunds"]
        return refunds[0]["id"] if refunds else None

    async def fail_next(self, mode: str) -> None:
        response = await self._http.post("/fail-next", json={"mode": mode})
        response.raise_for_status()


async def refund_tool(
    atlas: Atlas, payments: Payments, *, case: str, order: str, amount: int
) -> str:
    """The tool that the agent may call. It can be called again after any failure."""
    async with atlas.action(
        name="payments.refund",
        # One refund per case, however often the agent asks for it.
        operation_key=f"case:{case}:refund",
        agent="refund-bot",
        resource=Resource("order", order),
        input={"amount": amount, "currency": "EUR"},
    ) as attempt:
        try:
            refund = await payments.refund(
                order, amount, idempotency_key=attempt.idempotency_key
            )
        except (httpx.ConnectError, httpx.ConnectTimeout):
            # The request never left, so this is certain.
            attempt.mark_not_applied(reason="The provider is unreachable", retriable=True)
            raise
        except httpx.HTTPStatusError as refusal:
            if refusal.response.status_code != 402:
                raise  # the outcome is unknown, and Atlas records that
            attempt.mark_not_applied(reason="The provider declined it", retriable=False)
            raise
        # Any other exception, such as a timeout, is recorded as "unknown" by the SDK.
        attempt.mark_applied(provider_reference=refund)
        return refund
