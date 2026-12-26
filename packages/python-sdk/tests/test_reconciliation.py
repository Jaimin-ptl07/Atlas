import asyncio
import hashlib
import hmac
import json
import time
from datetime import timedelta

import httpx
import pytest

import atlas
from atlas import Atlas
from tests.test_client import ACTION, KEY, refusal

TASK = {
    "request_id": "6f0c0000-0000-4000-8000-00000000000b",
    "lookup_number": 2,
    "lease_seconds": 60.0,
    "idempotency_key": "atlas-1",
    "action": ACTION | {"state": "RECONCILING", "input": {"amount": 1}},
}


class Provider:
    def __init__(self, answer, absence_proven_after=None):
        self.answer, self.absence_proven_after = answer, absence_proven_after

    async def find(self, action, idempotency_key):
        assert (action.input, idempotency_key) == ({"amount": 1}, "atlas-1")
        if isinstance(self.answer, Exception):
            raise self.answer
        if self.answer == "hang":
            await asyncio.sleep(60)
        return self.answer


class Server:
    def __init__(self, *tasks, answer=None):
        self.tasks, self.answers, self.reply = list(tasks), [], answer

    def __call__(self, request):
        body = json.loads(request.content)
        if request.url.path.endswith("/lookups"):
            self.names = body["action_names"]
            task = self.tasks.pop(0) if self.tasks else None
            return task if isinstance(task, httpx.Response) else httpx.Response(
                200, json={"lookup": task}
            )
        self.answers.append(body)
        return self.reply or httpx.Response(200, json={"state": "SUCCEEDED", "version": 5})


def connect(server):
    transport = httpx.MockTransport(server)
    return Atlas("http://atlas.test", api_key=KEY, transport=transport, max_retries=0)


@pytest.mark.parametrize(
    ("provider", "answer"),
    [
        (Provider("re_1"), {"result": "found", "provider_reference": "re_1"}),
        (Provider(None), {"result": "not_found", "absence_proven_after_seconds": None}),
        (
            Provider(None, timedelta(minutes=2)),
            {"result": "not_found", "absence_proven_after_seconds": 120.0},
        ),
        (Provider(ValueError("card 4111")), {"result": "failed", "reason": "ValueError"}),
        (
            Provider(""),
            {"result": "failed", "reason": "The lookup returned an invalid reference"},
        ),
    ],
)
async def test_answers(provider, answer):
    server = Server(TASK)
    async with connect(server) as client:
        assert await client.look_up_next({ACTION["name"]: provider}) is True
        assert await client.look_up_next({ACTION["name"]: provider}) is False
    assert server.names == [ACTION["name"]]
    assert server.answers == [answer | {"lookup_number": 2}]


async def test_a_slow_provider_is_not_waited_for():
    server = Server(TASK | {"lease_seconds": 0.05})
    async with connect(server) as client:
        await client.look_up_next({ACTION["name"]: Provider("hang")})
    assert server.answers[0]["reason"] == "TimeoutError"


async def test_an_outcome_settled_meanwhile_is_fine():
    server = Server(TASK, answer=refusal(409, "LOOKUP_NOT_CURRENT"))
    async with connect(server) as client:
        assert await client.look_up_next({ACTION["name"]: Provider("re_1")}) is True


async def test_run_lookups_survives_outages_but_not_a_refused_key():
    server = Server(TASK, httpx.Response(503), None, TASK, refusal(401, "UNAUTHENTICATED"))
    async with connect(server) as client:
        with pytest.raises(atlas.AuthenticationError):
            await client.run_lookups({ACTION["name"]: Provider("re_1")}, poll_seconds=0)
    assert len(server.answers) == 2


BODY = b'{"id": "e1"}'


def sign(body=BODY, secret="whsec_1", at=None):
    at = int(time.time() if at is None else at)
    digest = hmac.new(secret.encode(), f"{at}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={at},v1={digest}"


def test_webhook_signature():
    assert atlas.verify_webhook(BODY, sign(), secret="whsec_1") == {"id": "e1"}


@pytest.mark.parametrize(
    "signature",
    [
        "",
        "t=1,v1=x",
        sign(secret="other"),
        sign(body=b"{}"),
        sign(at=time.time() - 301),
        sign(at=time.time() + 400),
    ],
)
def test_wrong_webhook_signature(signature):
    with pytest.raises(atlas.InvalidSignatureError):
        atlas.verify_webhook(BODY, signature, secret="whsec_1")
