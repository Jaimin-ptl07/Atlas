"""The SDK against a running Atlas server and worker (see the package README)."""

import asyncio
import os
import uuid

import httpx
import pytest

import atlas
from atlas import Atlas, Resource
from tests.fake_provider import FakeProvider

ENDPOINT = os.environ.get("ATLAS_TEST_ENDPOINT")
API_KEY = os.environ.get("ATLAS_TEST_API_KEY")

pytestmark = pytest.mark.skipif(
    not (ENDPOINT and API_KEY), reason="ATLAS_TEST_ENDPOINT and ATLAS_TEST_API_KEY are not set"
)


@pytest.fixture
async def client():
    async with Atlas(ENDPOINT, api_key=API_KEY) as client:
        yield client


def request(**overrides):
    return {
        "name": "payments.refund",
        "operation_key": f"contract:{uuid.uuid4()}",
        "agent": "refund-bot",
        "resource": Resource("invoice", "INV-104"),
        "input": {"amount": 2000, "card": "4111"},
        "sensitive_fields": ["/card"],
    } | overrides


async def test_register_repeat_conflict_and_read(client):
    wanted = request()
    action = await client.register_action(**wanted)
    assert action.state is atlas.ActionState.AUTHORIZED
    assert await client.register_action(**wanted) == action

    with pytest.raises(atlas.OperationKeyConflictError) as conflict:
        await client.register_action(**(wanted | {"input": {"amount": 1, "card": "4111"}}))
    assert conflict.value.details == {"action_id": str(action.id)}

    stored = await client.get_action(action.id)
    assert stored.input == {"amount": 2000, "card": {"$atlas": "redacted"}}
    event, decision = await client.list_action_events(action.id)
    assert decision.type == "policy.allowed"
    assert (event.type, event.actor_id) == ("action.requested", str(action.agent_id))
    assert len(event.data["request_id"]) == 32
    assert action.agent_id in {agent.id for agent in await client.list_agents()}


async def test_pages(client):
    name = f"contract.{uuid.uuid4()}"
    created = [(await client.register_action(**request(name=name))).id for _ in range(3)]
    first = await client.list_actions(name=name, limit=2)
    second = await client.list_actions(name=name, limit=2, cursor=first.next_cursor)
    assert [a.id for a in first.items + second.items] == created[::-1]
    assert second.next_cursor is None


async def test_refusals(client):
    with pytest.raises(atlas.NotFoundError):
        await client.get_action(uuid.uuid4())
    for overrides, code in (
        ({"agent": "stranger"}, "UNKNOWN_AGENT"),
        ({"input": {"amount": 20.5}, "sensitive_fields": []}, "INVALID_ACTION_INPUT"),
        ({"input": {"card": "\ud800"}}, "INVALID_ACTION_INPUT"),
        ({"operation_key": ""}, "INVALID_REQUEST"),
    ):
        with pytest.raises(atlas.InvalidRequestError) as caught:
            await client.register_action(**request(**overrides))
        assert caught.value.code == code
    async with Atlas(ENDPOINT, api_key="atlas_wrong") as stranger:
        with pytest.raises(atlas.AuthenticationError):
            await stranger.list_agents()


async def refund(client, wanted, provider):
    async with client.action(**wanted) as attempt:
        try:
            reference = await provider.refund(2000, idempotency_key=attempt.idempotency_key)
        except httpx.HTTPStatusError:
            attempt.mark_not_applied(reason="declined", retriable=False)
        else:
            attempt.mark_applied(provider_reference=reference)


async def test_action_runs_once(client):
    provider = FakeProvider()
    wanted = request()
    action_id = (await client.register_action(**wanted)).id
    results = await asyncio.gather(
        *(refund(client, wanted, provider) for _ in range(10)), return_exceptions=True
    )
    assert results.count(None) == 1
    assert all(isinstance(r, atlas.ActionNotRunnableError) for r in results if r is not None)
    assert len(provider.refunds) == 1
    assert (await client.get_action(action_id)).state == "SUCCEEDED"


async def test_commit_then_timeout_is_unknown_and_not_retried(client):
    provider = FakeProvider()
    provider.failure = "timeout_after"
    wanted = request()
    action_id = (await client.register_action(**wanted)).id
    with pytest.raises(httpx.ReadTimeout):
        await refund(client, wanted, provider)
    assert (await client.get_action(action_id)).state == "OUTCOME_UNKNOWN"

    provider.failure = None
    with pytest.raises(atlas.OutcomeUnresolvedError):
        await refund(client, wanted, provider)
    assert len(provider.refunds) == 1


async def test_provider_rejection_is_final(client):
    provider = FakeProvider()
    provider.failure = "reject"
    wanted = request()
    action_id = (await client.register_action(**wanted)).id
    await refund(client, wanted, provider)
    assert (await client.get_action(action_id)).state == "FAILED"


async def test_dead_process_becomes_unknown(client):
    """Needs a running worker and a short lease."""
    wanted = request()
    action_id = (await client.register_action(**wanted)).id
    execution = client.action(**wanted)
    await execution.__aenter__()
    execution._heartbeats.cancel()  # as if the process died here
    async with asyncio.timeout(20):
        while (await client.get_action(action_id)).state == "EXECUTING":
            await asyncio.sleep(0.25)
    assert (await client.get_action(action_id)).state == "OUTCOME_UNKNOWN"
    with pytest.raises(atlas.OutcomeUnresolvedError):
        await client.action(**wanted).__aenter__()


async def test_approval_flow(client):
    provider = FakeProvider()
    wanted = request(input={"amount": 5000}, sensitive_fields=[])
    with pytest.raises(atlas.ApprovalPendingError) as pending:
        await refund(client, wanted, provider)
    assert provider.refunds == {}

    async with httpx.AsyncClient(base_url=f"{ENDPOINT}/api/v1") as http:
        credentials = {
            "email": os.environ["ATLAS_TEST_OPERATOR_EMAIL"],
            "password": os.environ["ATLAS_TEST_OPERATOR_PASSWORD"],
        }
        token = (await http.post("/sessions", json=credentials)).json()["token"]
        http.headers["Authorization"] = f"Bearer {token}"
        params = {"action_id": str(pending.value.action.id)}
        [approval] = (await http.get("/approvals", params=params)).json()["items"]
        decision = {"decision": "approve", "reason": "Customer was charged twice."}
        decided = await http.post(f"/approvals/{approval['id']}/decision", json=decision)
        assert decided.status_code == 200

    await refund(client, wanted, provider)
    with pytest.raises(atlas.ActionAlreadySucceededError):
        await refund(client, wanted, provider)
    assert len(provider.refunds) == 1


async def test_policy_denial(client):
    provider = FakeProvider()
    wanted = request(input={"amount": 10001}, sensitive_fields=[])
    with pytest.raises(atlas.ActionDeniedError, match="not allowed"):
        await refund(client, wanted, provider)
    assert provider.refunds == {}


async def settle(client, action_id, provider):
    """Run due lookups until this action has an outcome."""
    async with asyncio.timeout(30):
        while (action := await client.get_action(action_id)).state in (
            "OUTCOME_UNKNOWN",
            "RECONCILING",
        ):
            if not await client.look_up_next({"payments.refund": provider}):
                await asyncio.sleep(0.25)
    return action


async def test_lookup_settles_a_commit_then_timeout(client):
    provider = FakeProvider()
    provider.failure = "timeout_after"
    wanted = request()
    action_id = (await client.register_action(**wanted)).id
    with pytest.raises(httpx.ReadTimeout):
        await refund(client, wanted, provider)
    assert (await settle(client, action_id, provider)).state == "SUCCEEDED"
    with pytest.raises(atlas.ActionAlreadySucceededError):
        await refund(client, wanted, provider)
    assert len(provider.refunds) == 1


async def test_lookup_that_proves_absence_allows_one_retry(client):
    provider = FakeProvider()
    provider.failure = "timeout_before"
    wanted = request()
    action_id = (await client.register_action(**wanted)).id
    with pytest.raises(httpx.ReadTimeout):
        await refund(client, wanted, provider)
    assert (await settle(client, action_id, provider)).state == "NOT_APPLIED"
    provider.failure = None
    await refund(client, wanted, provider)
    assert (await client.get_action(action_id)).state == "SUCCEEDED"
    assert len(provider.refunds) == 1
