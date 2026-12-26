"""A payment provider with the failures that make outcomes ambiguous."""

from datetime import timedelta

import httpx


class FakeProvider:
    # It shows a refund at once.
    absence_proven_after = timedelta(0)

    def __init__(self):
        self.refunds = {}
        self.failure = None  # or "reject", "timeout_before", "timeout_after"

    async def refund(self, amount, *, idempotency_key):
        async with httpx.AsyncClient(transport=httpx.MockTransport(self._handle)) as http:
            response = await http.post(
                "http://provider.test/refunds",
                json={"amount": amount},
                headers={"Idempotency-Key": idempotency_key},
            )
        response.raise_for_status()
        return response.json()["id"]

    async def find(self, action, idempotency_key):
        """The provider's own search, for atlas.ProviderLookup."""
        return self.refunds.get(idempotency_key)

    def _handle(self, request):
        if self.failure == "reject":
            return httpx.Response(422, json={"error": "declined"})
        if self.failure == "timeout_before":
            raise httpx.ReadTimeout("no answer")
        key = request.headers["idempotency-key"]
        refund = self.refunds.setdefault(key, f"re_{len(self.refunds) + 1}")
        if self.failure == "timeout_after":  # the refund is committed
            raise httpx.ReadTimeout("no answer")
        return httpx.Response(200, json={"id": refund})
