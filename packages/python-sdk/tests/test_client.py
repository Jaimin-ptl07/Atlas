import asyncio
import json
import uuid

import httpx
import pytest

import atlas
from atlas import Atlas, Resource

KEY = "atlas_test_secret"
ACTION = {
    "id": "6f0c0000-0000-4000-8000-000000000001",
    "name": "payments.refund",
    "operation_key": "case:1042:refund:1",
    "agent_id": "6f0c0000-0000-4000-8000-000000000002",
    "resource": {"type": "invoice", "id": "INV-104"},
    "input_fingerprint": "v1:" + "0" * 64,
    "state": "REQUESTED",
    "version": 1,
    "created_at": "2027-01-11T09:00:00.123456Z",
    "updated_at": "2027-01-11T09:00:00Z",
    "added_later": True,
}


class Server:
    """Answers with each item in turn: a response, or an exception to raise."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def connect(server, **options):
    return Atlas(
        "http://atlas.test/", api_key=KEY, transport=httpx.MockTransport(server), **options
    )


async def register(client, **overrides):
    values = {
        "name": "payments.refund",
        "operation_key": "case:1042:refund:1",
        "agent": "refund-bot",
        "resource": Resource("invoice", "INV-104"),
        "input": {"amount": 2000},
    }
    return await client.register_action(**(values | overrides))


def refusal(status, code, details=None):
    body = {"error": {"code": code, "message": "No.", "details": details or {}}}
    return httpx.Response(status, json=body)


@pytest.fixture(autouse=True)
def sleeps(monkeypatch):
    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr("atlas.client.asyncio.sleep", sleep)
    return slept


async def test_register_sends_the_documented_request():
    server = Server(httpx.Response(201, json=ACTION))
    async with connect(server) as client:
        action = await register(client, sensitive_fields=["/amount"])
    [request] = server.requests
    assert (request.method, str(request.url)) == ("POST", "http://atlas.test/api/v1/actions")
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert json.loads(request.content) == {
        "name": "payments.refund",
        "operation_key": "case:1042:refund:1",
        "agent": "refund-bot",
        "resource": {"type": "invoice", "id": "INV-104"},
        "input": {"amount": 2000},
        "sensitive_fields": ["/amount"],
    }
    assert action.id == uuid.UUID(ACTION["id"])
    assert action.state is atlas.ActionState.REQUESTED
    assert action.created_at.utcoffset().total_seconds() == 0


async def test_retries_reuse_the_same_request(sleeps):
    server = Server(
        httpx.ReadTimeout("slow"), httpx.Response(503), httpx.Response(200, json=ACTION)
    )
    async with connect(server) as client:
        await register(client)
    assert len({r.headers["x-request-id"] for r in server.requests}) == 1
    assert len({r.content for r in server.requests}) == 1
    assert len(server.requests) == 3
    assert 0 < sleeps[0] <= 0.25 < sleeps[1] * 2 <= 1.0


@pytest.mark.parametrize("failure", [httpx.ConnectError("refused"), httpx.Response(503)])
async def test_unavailable_after_bounded_retries(failure):
    server = Server(*[failure] * 3)
    async with connect(server) as client:
        with pytest.raises(atlas.AtlasUnavailableError) as caught:
            await register(client)
    assert len(server.requests) == 3
    assert caught.value.request_id == server.requests[0].headers["x-request-id"]


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(500, text="Internal Server Error"),
        httpx.Response(200, text="<html>hunter2</html>"),
        httpx.Response(200, json=["hunter2"]),
        httpx.Response(200, json={"id": "hunter2"}),
        httpx.Response(302, headers={"location": "http://elsewhere.test"}),
        httpx.Response(404, text="hunter2"),
        httpx.Response(404, json={"error": "hunter2"}),
    ],
)
async def test_unusable_answers_are_not_retried_or_quoted(answer):
    server = Server(answer)
    async with connect(server) as client:
        with pytest.raises(atlas.AtlasUnavailableError) as caught:
            await register(client)
    assert len(server.requests) == 1
    assert "hunter2" not in str(caught.value)


@pytest.mark.parametrize(
    ("status", "code", "error"),
    [
        (400, "INVALID_REQUEST", atlas.InvalidRequestError),
        (401, "UNAUTHENTICATED", atlas.AuthenticationError),
        (403, "FORBIDDEN", atlas.AtlasAPIError),
        (404, "NOT_FOUND", atlas.NotFoundError),
        (409, "OPERATION_KEY_CONFLICT", atlas.OperationKeyConflictError),
        (409, "SOMETHING_NEW", atlas.AtlasAPIError),
        (422, "UNKNOWN_AGENT", atlas.InvalidRequestError),
    ],
)
async def test_refusals_map_to_typed_errors(status, code, error):
    server = Server(refusal(status, code, {"action_id": "x"}))
    async with connect(server) as client:
        with pytest.raises(atlas.AtlasError) as caught:
            await register(client)
    assert type(caught.value) is error
    assert (caught.value.status_code, caught.value.code) == (status, code)
    assert caught.value.details == {"action_id": "x"}
    assert len(server.requests) == 1


async def test_cancelling_a_call_is_not_swallowed():
    started = asyncio.Event()

    async def hang(_request):
        started.set()
        await asyncio.Event().wait()

    async with connect(hang) as client:
        call = asyncio.create_task(register(client))
        await started.wait()
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call


async def test_reads():
    event = {
        "sequence": 1,
        "type": "action.requested",
        "from_state": None,
        "to_state": "REQUESTED",
        "actor": {"type": "agent", "id": "a"},
        "data": {},
        "created_at": ACTION["created_at"],
    }
    agent = {"id": ACTION["agent_id"], "name": "bot", "created_at": ACTION["created_at"]}
    server = Server(
        httpx.Response(200, json=ACTION | {"input": {"amount": 2000}, "state": "PAUSED"}),
        httpx.Response(200, json={"items": [ACTION], "next_cursor": "abc="}),
        httpx.Response(200, json={"items": [event]}),
        httpx.Response(200, json={"items": [agent]}),
    )
    async with connect(server) as client:
        action = await client.get_action(ACTION["id"])
        page = await client.list_actions(state=atlas.ActionState.REQUESTED, cursor="abc=")
        [first] = await client.list_action_events(ACTION["id"])
        [bot] = await client.list_agents()
    assert (action.input, action.state) == ({"amount": 2000}, "PAUSED")
    assert "2000" not in repr(action)
    assert (page.items[0].operation_key, page.next_cursor) == ("case:1042:refund:1", "abc=")
    assert (first.sequence, first.from_state, first.to_state) == (1, None, "REQUESTED")
    assert bot.name == "bot"
    assert dict(server.requests[1].url.params) == {
        "state": "REQUESTED",
        "limit": "50",
        "cursor": "abc=",
    }
    with pytest.raises(ValueError):
        await client.get_action("../agents")


async def test_input_that_is_not_json_never_leaves_the_process():
    server = Server()
    async with connect(server) as client:
        for value in (object(), float("nan")):
            with pytest.raises((TypeError, ValueError)):
                await register(client, input={"a": value})
        with pytest.raises(TypeError, match="JSON Pointers"):
            await register(client, sensitive_fields="/amount")
    assert server.requests == []


@pytest.mark.parametrize(
    "options",
    [
        {"endpoint": "localhost:8000"},
        {"api_key": ""},
        {"api_key": "hunter2\n"},
        {"max_retries": -1},
    ],
)
def test_invalid_configuration(options):
    with pytest.raises(ValueError) as caught:
        Atlas(**({"endpoint": "http://atlas.test", "api_key": KEY} | options))
    assert "hunter2" not in str(caught.value)


async def test_trace_context_is_propagated():
    from opentelemetry.sdk.trace import TracerProvider

    server = Server(httpx.Response(201, json=ACTION))
    tracer = TracerProvider().get_tracer("test")
    async with connect(server) as client:
        with tracer.start_as_current_span("agent step") as span:
            await register(client)
    trace_id = format(span.get_span_context().trace_id, "032x")
    assert trace_id in server.requests[0].headers["traceparent"]
