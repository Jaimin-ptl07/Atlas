# /// script
# requires-python = ">=3.11"
# dependencies = ["atlas-sdk"]
#
# [tool.uv.sources]
# atlas-sdk = { path = "../packages/python-sdk" }
# ///
"""Register a refund and look at it. Set ATLAS_API_KEY, then run:

uv run examples/register_action.py
"""

import asyncio
import os

from atlas import ActionNotRunnableError, Atlas, Resource


async def main() -> None:
    endpoint = os.environ.get("ATLAS_ENDPOINT", "http://localhost:8000")
    async with Atlas(endpoint, api_key=os.environ["ATLAS_API_KEY"]) as atlas:
        action = await atlas.register_action(
            name="payments.refund",
            operation_key="case:1042:refund:1",  # the same on every run
            agent="refund-bot",
            resource=Resource(type="invoice", id="INV-104"),
            input={"amount": 2000, "currency": "EUR"},
        )
        print(f"Action {action.id} is {action.state}")

        for event in await atlas.list_action_events(action.id):
            print(f"  {event.sequence}. {event.type} at {event.created_at:%Y-%m-%d %H:%M:%S}")

        try:
            action.ensure_authorized()
        except ActionNotRunnableError as reason:
            print(f"Refund not sent. {reason}")


if __name__ == "__main__":
    asyncio.run(main())
