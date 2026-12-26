# /// script
# requires-python = ">=3.11"
# dependencies = ["atlas-sdk"]
#
# [tool.uv.sources]
# atlas-sdk = { path = "../packages/python-sdk", editable = true }
# ///
"""Send a pretend refund through Atlas. Set ATLAS_API_KEY, then run:

uv run examples/run_action.py

Run it twice: the second time, Atlas stops the duplicate.
"""

import asyncio
import os

from atlas import ActionNotRunnableError, Atlas, Resource


async def send_refund(amount: int, *, idempotency_key: str) -> str:
    """Stands in for your payment provider."""
    print(f"Provider: refunding {amount} with key {idempotency_key}")
    return "re_1"


async def main() -> None:
    endpoint = os.environ.get("ATLAS_ENDPOINT", "http://localhost:8000")
    async with Atlas(endpoint, api_key=os.environ["ATLAS_API_KEY"]) as atlas:
        try:
            async with atlas.action(
                name="payments.refund",
                operation_key="case:1042:refund:1",  # the same on every run
                agent="refund-bot",
                resource=Resource(type="invoice", id="INV-104"),
                input={"amount": 2000, "currency": "EUR"},
            ) as attempt:
                refund_id = await send_refund(2000, idempotency_key=attempt.idempotency_key)
                attempt.mark_applied(provider_reference=refund_id)
        except ActionNotRunnableError as stopped:
            print(f"Refund not sent. {stopped}")
            action_id = stopped.action.id
        else:
            action_id = attempt.action.id

        for event in await atlas.list_action_events(action_id):
            print(f"  {event.sequence}. {event.type}")


if __name__ == "__main__":
    asyncio.run(main())
