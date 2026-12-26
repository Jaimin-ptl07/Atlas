"""Processes that die, and a database that goes away, at the worst moment."""

import threading
import uuid

import httpx
import pytest

from tests.support.stack import Api, Stack, clients, eventually, refund

APPLIED = {"outcome": "applied", "receipt": {"provider_reference": "re_1"}}
UNKNOWN = {"outcome": "unknown", "reason": "timeout"}


class Scene:
    def __init__(self, stack, http, operator):
        self.stack, self.http, self.operator = stack, http, operator

    def post(self, path, body=None, headers=None):
        reply = self.http.post(path, json=body, headers=headers)
        reply.raise_for_status()
        return reply.json()

    def register(self, amount=1000):
        return self.post("/actions", refund(amount))["id"]

    def attempt(self, action):
        claim = self.post(f"/actions/{action}/claims", {"claim_request_id": str(uuid.uuid4())})
        path = f"/actions/{action}/attempts/{claim['attempt_id']}/outcomes"
        return path, {"fencing_token": claim["fencing_token"]}

    def unknown(self):
        action = self.register()
        path, token = self.attempt(action)
        self.post(path, UNKNOWN | token)
        self.stack.sql(
            "UPDATE reconciliation_requests SET next_lookup_at = now() WHERE action_id = :id",
            id=action,
        )
        return action

    def lookup(self):
        lookup = self.post("/reconciliation/lookups", {"action_names": ["payments.refund"]})
        return lookup["lookup"]

    def state(self, action):
        return self.http.get(f"/actions/{action}").json()["state"]

    def events(self, action):
        items = self.http.get(f"/actions/{action}/events").json()["items"]
        return [event["type"] for event in items]


@pytest.fixture(scope="module")
def stack():
    with Stack() as stack:
        yield stack


@pytest.fixture(scope="module")
def survivor(stack):
    return Api(stack).wait_ready()


@pytest.fixture(scope="module")
def scene(stack, survivor):
    with clients(survivor, stack.agent) as http:
        yield Scene(stack, http, stack.sign_in(survivor))


@pytest.fixture(scope="module")
def victims(stack, survivor):
    """API processes to crash. The next one starts while the current one is in use."""
    ready = [Api(stack), Api(stack)]

    def take():
        ready.append(Api(stack))
        return ready.pop(0).wait_ready()

    return take


@pytest.fixture(autouse=True)
def consistent(stack):
    yield
    stack.check_invariants()


def registration(scene):
    body = refund()
    return "/actions", body, None, lambda: scene.post("/actions", body)["id"], "AUTHORIZED"


def claim(scene):
    action = scene.register()
    body = {"claim_request_id": str(uuid.uuid4())}
    return f"/actions/{action}/claims", body, None, lambda: action, "EXECUTING"


def report(scene):
    action = scene.register()
    path, token = scene.attempt(action)
    return path, APPLIED | token, None, lambda: action, "SUCCEEDED"


def decision(scene):
    action = scene.register(5000)
    [[approval]] = scene.stack.sql("SELECT id FROM approvals WHERE action_id = :id", id=action)
    body = {"decision": "approve", "reason": "Checked."}
    return f"/approvals/{approval}/decision", body, scene.operator, lambda: action, "AUTHORIZED"


def lookup_answer(scene):
    action = scene.unknown()
    lookup = scene.lookup()
    body = {
        "result": "found", "provider_reference": "re_1", "lookup_number": lookup["lookup_number"]
    }
    path = f"/reconciliation/lookups/{lookup['request_id']}/answers"
    return path, body, None, lambda: action, "SUCCEEDED"


def manual_resolution(scene):
    action = scene.unknown()
    body = {"outcome": "applied", "reason": "Seen.", "evidence": "re_1"}
    path = f"/actions/{action}/manual-resolution"
    return path, body, scene.operator, lambda: action, "SUCCEEDED"


@pytest.mark.parametrize("moment", ["before-commit", "after-commit"])
@pytest.mark.parametrize(
    "operation", [registration, claim, report, decision, lookup_answer, manual_resolution]
)
def test_api_dies_and_the_request_is_repeated(scene, victims, operation, moment):
    path, body, headers, action_id, state = operation(scene)
    [before] = scene.stack.sql("SELECT count(*) FROM action_events")
    victim = victims()
    with pytest.raises(httpx.TransportError):
        httpx.post(
            f"{victim.url}{path}",
            json=body,
            headers=(headers or scene.stack.agent) | {"X-Crash": moment},
            timeout=30,
        )
    assert victim.process.wait(10) == 1
    [after] = scene.stack.sql("SELECT count(*) FROM action_events")
    assert (after != before) is (moment == "after-commit")  # all of it, or nothing

    repeated = scene.http.post(path, json=body, headers=headers)
    # A person who repeats a recorded decision is told that it was made.
    by_person = operation in (decision, manual_resolution) and moment == "after-commit"
    assert repeated.is_success or (by_person and repeated.status_code == 409), repeated.text
    action = action_id()
    assert scene.state(action) == state
    events = scene.events(action)
    assert len(events) == len(set(events)), "something was recorded twice"


def test_lookup_handed_out_by_a_dying_api_is_not_lost(scene, victims):
    action = scene.unknown()
    victim = victims()
    with pytest.raises(httpx.TransportError):
        httpx.post(
            f"{victim.url}/reconciliation/lookups",
            json={"action_names": ["payments.refund"]},
            headers=scene.stack.agent | {"X-Crash": "after-commit"},
            timeout=30,
        )
    assert scene.state(action) == "RECONCILING"
    scene.stack.sql(
        "UPDATE reconciliation_requests SET lease_expires_at = now() WHERE status = 'RUNNING'"
    )
    worker = scene.stack.start_worker()
    eventually(lambda: scene.state(action) == "OUTCOME_UNKNOWN")
    worker.kill()


def test_atlas_is_down_when_the_outcome_is_reported(scene, survivor):
    action = scene.register()
    path, token = scene.attempt(action)
    survivor.process.kill()
    survivor.process.wait()
    with pytest.raises(httpx.TransportError):
        scene.http.post(path, json=APPLIED | token)
    survivor.start()
    survivor.wait_ready()
    assert scene.post(path, APPLIED | token)["state"] == "SUCCEEDED"


def test_database_is_away(scene, survivor):
    action = scene.register()
    body = {"claim_request_id": str(uuid.uuid4())}
    scene.stack.cable.pull()
    try:
        refused = scene.http.post(f"/actions/{action}/claims", json=body)
        assert (refused.status_code, refused.json()["error"]["code"]) == (503, "UNAVAILABLE")
        assert "atlas:" not in refused.text
        root = survivor.url.removesuffix("/api/v1")
        assert httpx.get(f"{root}/ready").status_code == 503
        assert httpx.get(f"{root}/health").status_code == 200
    finally:
        scene.stack.cable.plug_in()
    # No restart is needed.
    assert scene.http.post(f"/actions/{action}/claims", json=body).status_code == 201


def test_worker_dies_while_it_sends_an_event(scene):
    """The event arrives twice, with the same ID."""
    receiver = scene.stack.receiver
    scene.stack.sql("UPDATE outbox_events SET status = 'DELIVERED', delivered_at = now()")
    receiver.events.clear()
    receiver.hold = threading.Event()
    scene.register()
    worker = scene.stack.start_worker()
    eventually(lambda: len(receiver.events) == 2)
    worker.kill()
    worker.wait()
    receiver.hold.set()
    receiver.hold = None
    scene.stack.sql("UPDATE outbox_events SET next_try_at = now() WHERE status = 'PENDING'")
    worker = scene.stack.start_worker()
    waiting = "SELECT count(*) FROM outbox_events WHERE status = 'PENDING'"
    eventually(lambda: scene.stack.sql(waiting) == [(0,)])
    worker.kill()
    ids = [event["id"] for event in receiver.events]
    assert len(ids) == 4 and len(set(ids)) == 2
