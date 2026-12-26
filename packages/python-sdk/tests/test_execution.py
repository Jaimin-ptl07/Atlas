import asyncio
import json

import httpx
import pytest

import atlas
from atlas import Atlas, Resource
from tests.test_client import ACTION, KEY, refusal

CLAIM = {
    "attempt_id": "6f0c0000-0000-4000-8000-00000000000a",
    "fencing_token": 3,
    "lease_expires_at": "2027-01-11T09:01:00Z",
    "lease_seconds": 60.0,
    "idempotency_key": f"atlas-{ACTION['id']}",
}
STATES = {"applied": "SUCCEEDED", "not_applied": "NOT_APPLIED", "unknown": "OUTCOME_UNKNOWN"}


class FakeAtlas:
    def __init__(self, state="AUTHORIZED", **answers):
        self.state, self.answers = state, answers
        self.calls = []

    def __call__(self, request):
        operation = request.url.path.rsplit("/", 1)[-1]
        body = json.loads(request.content) if request.content else None
        self.calls.append((operation, body))
        if operation in self.answers:
            answer = self.answers[operation]
            answer = answer.pop(0) if isinstance(answer, list) else answer
            if isinstance(answer, Exception):
                raise answer
            if answer is not None:
                return answer
        if operation == "claims":
            return httpx.Response(201, json=CLAIM)
        if operation == "heartbeat":
            return httpx.Response(200, json={"lease_seconds": 60.0})
        if operation == "outcomes":
            return httpx.Response(200, json={"state": STATES[body["outcome"]], "version": 3})
        return httpx.Response(200, json=ACTION | {"state": self.state})

    def sent(self, operation):
        return [body for name, body in self.calls if name == operation]


def action(server, **options):
    client = Atlas(
        "http://atlas.test", api_key=KEY, transport=httpx.MockTransport(server), max_retries=1
    )
    return client.action(
        name="payments.refund",
        operation_key="k",
        agent="refund-bot",
        resource=Resource("invoice", "INV-104"),
        input={"amount": 2000},
        **options,
    )


async def test_success_is_reported_with_its_receipt():
    server = FakeAtlas()
    async with action(server) as attempt:
        assert attempt.idempotency_key == CLAIM["idempotency_key"]
        assert attempt.lease_is_valid
        attempt.mark_applied(provider_reference="re_1")
    assert server.sent("outcomes") == [
        {"outcome": "applied", "receipt": {"provider_reference": "re_1"}, "fencing_token": 3}
    ]


@pytest.mark.parametrize("state", [s for s in atlas.ActionState if s != "AUTHORIZED"])
async def test_body_never_runs_without_authorization(state):
    server = FakeAtlas(state)
    with pytest.raises(atlas.ActionNotRunnableError):
        async with action(server):
            pytest.fail("the body ran")
    assert server.sent("claims") == []


async def test_losing_the_claim_race_reports_the_new_state():
    server = FakeAtlas(claims=refusal(409, "ACTION_NOT_CLAIMABLE", {"state": "EXECUTING"}))
    states = iter(["AUTHORIZED", "EXECUTING"])

    def answer(request):
        if not request.url.path.endswith("claims"):
            server.state = next(states)
        return server(request)

    with pytest.raises(atlas.ActionInProgressError):
        async with action(answer):
            pytest.fail("the body ran")


@pytest.mark.parametrize("failing", ["actions", "claims"])
async def test_body_never_runs_when_atlas_is_unavailable(failing):
    server = FakeAtlas(**{failing: httpx.ConnectError("refused")})
    with pytest.raises(atlas.AtlasUnavailableError):
        async with action(server):
            pytest.fail("the body ran")


async def test_lost_claim_response_is_retried_with_the_same_id():
    server = FakeAtlas(claims=[httpx.ReadTimeout("lost"), None])
    async with action(server) as attempt:
        attempt.mark_applied(provider_reference="re_1")
    first, second = server.sent("claims")
    assert first == second


async def test_exception_is_unknown_and_propagates():
    server = FakeAtlas()
    with pytest.raises(httpx.ReadTimeout):
        async with action(server):
            raise httpx.ReadTimeout("card 4111 timed out")
    [report] = server.sent("outcomes")
    assert (report["outcome"], report["reason"]) == ("unknown", "ReadTimeout")


async def test_marked_outcome_wins_over_a_later_exception():
    server = FakeAtlas()
    with pytest.raises(ZeroDivisionError):
        async with action(server) as attempt:
            attempt.mark_applied(provider_reference="re_1")
            _ = 1 / 0
    assert server.sent("outcomes")[0]["outcome"] == "applied"


async def test_forgetting_the_outcome_is_unknown_and_an_error():
    server = FakeAtlas()
    with pytest.raises(atlas.OutcomeNotReportedError):
        async with action(server):
            pass
    assert server.sent("outcomes")[0]["outcome"] == "unknown"


async def test_cancellation_is_reported_as_unknown():
    server, started = FakeAtlas(), asyncio.Event()

    async def work():
        async with action(server):
            started.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(work())
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert server.sent("outcomes")[0]["reason"] == "CancelledError"


@pytest.mark.parametrize(
    "answer",
    [
        httpx.ConnectError("refused"),
        refusal(409, "OUTCOME_CONFLICT"),
        httpx.Response(202, json={"state": "OUTCOME_UNKNOWN", "version": 3}),
    ],
)
async def test_unrecorded_success_is_an_error(answer):
    server = FakeAtlas(outcomes=answer)
    with pytest.raises(atlas.OutcomeNotRecordedError):
        async with action(server) as attempt:
            attempt.mark_applied(provider_reference="re_1")


async def test_unrecorded_outcome_does_not_hide_the_original_exception():
    server = FakeAtlas(outcomes=httpx.ConnectError("refused"))
    with pytest.raises(ZeroDivisionError) as caught:
        async with action(server):
            _ = 1 / 0
    assert "not final in Atlas" in caught.value.__notes__[0]


async def test_heartbeats_keep_the_lease_until_atlas_refuses():
    lease = {"lease_seconds": 0.3}
    server = FakeAtlas(
        claims=httpx.Response(201, json=CLAIM | lease),
        heartbeat=[httpx.Response(200, json=lease)] * 4 + [refusal(409, "LEASE_EXPIRED")],
    )
    async with action(server) as attempt:
        await asyncio.sleep(0.4)
        assert attempt.lease_is_valid  # longer than one lease
        await asyncio.sleep(0.4)
        assert not attempt.lease_is_valid
        attempt.mark_not_applied(reason="too late", retriable=True)
    assert len(server.sent("heartbeat")) == 5


async def test_expired_claim_is_reported_and_the_body_does_not_run():
    server = FakeAtlas(claims=httpx.Response(201, json=CLAIM | {"lease_seconds": 0.0}))
    with pytest.raises(atlas.LeaseLostError):
        async with action(server):
            pytest.fail("the body ran")
    [report] = server.sent("outcomes")
    assert (report["outcome"], report["retriable"]) == ("not_applied", True)


async def test_misuse():
    execution = action(FakeAtlas())
    async with execution as attempt:
        attempt.mark_unknown(reason="x")
        with pytest.raises(RuntimeError):
            attempt.mark_applied(provider_reference="re_1")
    with pytest.raises(RuntimeError):
        async with execution:
            pass


@pytest.mark.parametrize("reference", ["", "x" * 256, 42, None])
async def test_unusable_reference_can_still_be_corrected(reference):
    server = FakeAtlas()
    async with action(server) as attempt:
        with pytest.raises(ValueError):
            attempt.mark_applied(provider_reference=reference)
        attempt.mark_applied(provider_reference="re_1")
    assert server.sent("outcomes")[0]["outcome"] == "applied"


@pytest.mark.parametrize(("reason", "sent"), [("", "No reason given"), ("x" * 501, "x" * 500)])
async def test_unusable_reason_does_not_lose_the_outcome(reason, sent):
    server = FakeAtlas()
    async with action(server) as attempt:
        attempt.mark_unknown(reason=reason)
    assert server.sent("outcomes")[0]["reason"] == sent
