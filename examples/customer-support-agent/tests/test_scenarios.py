"""Every way a refund can go, against a running Atlas server and worker.

Run with scripts/with-atlas.sh scripts/example-test.sh from the repository root.
"""

import asyncio
import os
import sys
import threading
import uuid

import httpx
import pytest
from support_agent.agent import handle, understand
from support_agent.payments import Payments
from support_agent.provider import Provider

from atlas import Atlas

ENDPOINT = os.environ.get("ATLAS_TEST_ENDPOINT", "")
API_KEY = os.environ.get("ATLAS_TEST_API_KEY", "")
needs_atlas = pytest.mark.skipif(not ENDPOINT, reason="ATLAS_TEST_ENDPOINT is not set")


class Shop:
    """The agent, its provider, and the operator."""

    def __init__(self, atlas, provider):
        self.atlas, self.provider = atlas, provider
        self.url = f"http://127.0.0.1:{provider.server_port}"
        self.payments = Payments(self.url, timeout=1)
        self.case = uuid.uuid4().hex

    async def ask(self, amount, **options):
        return await handle(
            self.atlas,
            self.payments,
            case=self.case,
            message=f"Refund {amount} for INV-104, please",
            poll_seconds=0.25,
            **({"patience": 45} | options),
        )

    async def action(self):
        page = await self.atlas.list_actions(limit=100)
        [action] = [a for a in page.items if a.operation_key == f"case:{self.case}:refund"]
        return action

    async def history(self):
        events = await self.atlas.list_action_events((await self.action()).id)
        return [event.type for event in events]

    async def decide(self, decision):
        """What the operator does in the console."""
        async with httpx.AsyncClient(base_url=f"{ENDPOINT}/api/v1", timeout=30) as http:
            session = await http.post(
                "/sessions",
                json={
                    "email": os.environ["ATLAS_TEST_OPERATOR_EMAIL"],
                    "password": os.environ["ATLAS_TEST_OPERATOR_PASSWORD"],
                },
            )
            http.headers["Authorization"] = f"Bearer {session.json()['token']}"
            async with asyncio.timeout(10):
                while not (waiting := await self.waiting(http)):
                    await asyncio.sleep(0.2)
            decided = await http.post(
                f"/approvals/{waiting[0]['id']}/decision",
                json={"decision": decision, "reason": "Checked the order."},
            )
            decided.raise_for_status()

    async def waiting(self, http):
        response = await http.get("/approvals", params={"status": "PENDING", "limit": 100})
        order = f"case:{self.case}:refund"
        return [a for a in response.json()["items"] if a["action"]["operation_key"] == order]


@pytest.fixture
async def shop():
    provider = Provider(("127.0.0.1", 0), silence_seconds=2)
    threading.Thread(target=provider.serve_forever, daemon=True).start()
    async with Atlas(ENDPOINT, api_key=API_KEY) as atlas:
        shop = Shop(atlas, provider)
        lookups = asyncio.create_task(
            atlas.run_lookups({"payments.refund": shop.payments}, poll_seconds=0.25)
        )
        yield shop
        assert not lookups.done()
        lookups.cancel()
    provider.shutdown()
    provider.server_close()


def test_the_agent_understands_a_request():
    assert understand("Hi! Refund 35.00 for INV-104, please.") == ("INV-104", 3500)
    with pytest.raises(ValueError, match="Say which order"):
        understand("Where is my parcel?")


@needs_atlas
async def test_small_refund_is_automatic_and_happens_once(shop):
    assert await shop.ask("15.00") == "Your refund is on its way (re_1)."
    assert await shop.ask("15.00") == "Your refund is on its way."
    assert len(shop.provider.refunds) == 1


@needs_atlas
async def test_approved_refund_whose_answer_is_lost(shop):
    """The blueprint's end-to-end flow."""
    shop.provider.fail_next = "commit-then-timeout"
    asked = asyncio.create_task(shop.ask("35.00"))
    await shop.decide("approve")
    assert await asked == "Your refund is on its way."
    assert len(shop.provider.refunds) == 1
    assert await shop.history() == [
        "action.requested",
        "approval.requested",
        "approval.approved",
        "attempt.claimed",
        "attempt.reported",
        "reconciliation.lookup_started",
        "reconciliation.resolved",
    ]


@needs_atlas
async def test_refund_that_never_arrived_is_sent_again(shop):
    shop.provider.fail_next = "timeout"
    assert await shop.ask("15.00") == "Your refund is on its way (re_1)."
    assert len(shop.provider.refunds) == 1
    history = await shop.history()
    assert history.index("reconciliation.resolved") < len(history) - 1  # tried after proof


@needs_atlas
async def test_rejected_refund(shop):
    asked = asyncio.create_task(shop.ask("35.00"))
    await shop.decide("reject")
    assert (await asked).startswith("We cannot refund this.")
    assert shop.provider.refunds == {}


@needs_atlas
async def test_refund_above_the_limit(shop):
    reply = await shop.ask("150.00")
    assert reply == "We cannot refund this. Refunds above 100.00 are not allowed."
    assert shop.provider.refunds == {}


@needs_atlas
async def test_declined_refund_is_final(shop):
    shop.provider.fail_next = "decline"
    for _ in range(2):
        assert (await shop.ask("15.00")).startswith("The refund did not go through.")
    assert shop.provider.refunds == {}


@needs_atlas
async def test_unreachable_provider_is_tried_again(shop):
    working, shop.payments = shop.payments, Payments("http://127.0.0.1:1")
    assert (await shop.ask("15.00", patience=3)).startswith("We are still working")
    shop.payments = working
    assert await shop.ask("15.00") == "Your refund is on its way (re_1)."


@needs_atlas
async def test_ten_agents_on_one_case(shop):
    replies = await asyncio.gather(*(shop.ask("15.00") for _ in range(10)))
    assert all(reply.startswith("Your refund is on its way") for reply in replies)
    assert len(shop.provider.refunds) == 1


@needs_atlas
async def test_agent_that_dies_after_the_provider_paid(shop):
    shop.provider.fail_next = "commit-then-timeout"
    command = [sys.executable, "-m", "support_agent", "ask", "--case", shop.case]
    environment = os.environ | {
        "ATLAS_ENDPOINT": ENDPOINT,
        "ATLAS_API_KEY": API_KEY,
        "PROVIDER_URL": shop.url,
    }
    agent = await asyncio.create_subprocess_exec(
        *command, "Refund 15.00 for INV-104", env=environment
    )
    try:
        async with asyncio.timeout(20):
            while not shop.provider.refunds:
                await asyncio.sleep(0.01)
    finally:
        agent.kill()
        await agent.wait()
    assert (await shop.action()).state == "EXECUTING"
    assert await shop.ask("15.00") == "Your refund is on its way."
    assert len(shop.provider.refunds) == 1
    assert "attempt.lease_expired" in await shop.history()
