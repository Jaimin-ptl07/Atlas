"""Many callers at once, against two API processes and three workers."""

import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.support.stack import Api, Stack, clients, eventually, refund

APPLIED = {"outcome": "applied", "receipt": {"provider_reference": "re_1"}}


class Crowd:
    def __init__(self, stack, first, second):
        self.stack, self._clients = stack, (first, second)

    def at_once(self, count, path, body):
        """Send `count` requests together; `body` makes each one's content."""
        def send(number):
            return self._clients[number % 2].post(path, json=body(number))

        with ThreadPoolExecutor(count) as pool:
            return list(pool.map(send, range(count)))

    def post(self, path, body):
        return self._clients[0].post(path, json=body)

    def claim(self):
        action = self.post("/actions", refund()).json()["id"]
        claim = self.post(f"/actions/{action}/claims", {"claim_request_id": str(uuid.uuid4())})
        attempt = claim.json()
        path = f"/actions/{action}/attempts/{attempt['attempt_id']}/outcomes"
        return action, path, APPLIED | {"fencing_token": attempt["fencing_token"]}


@pytest.fixture(scope="module")
def crowd():
    with Stack() as stack:
        apis = [Api(stack), Api(stack)]
        for _ in range(3):
            stack.start_worker()
        with (
            clients(apis[0].wait_ready(), stack.agent) as first,
            clients(apis[1].wait_ready(), stack.agent) as second,
        ):
            crowd = Crowd(stack, first, second)
            crowd.operator = stack.sign_in(apis[0])
            yield crowd


@pytest.fixture(autouse=True)
def consistent(crowd):
    yield
    crowd.stack.check_invariants()


@pytest.mark.parametrize("count", [10, 50, 100])
def test_identical_registrations(crowd, count):
    wanted = refund()
    replies = crowd.at_once(count, "/actions", lambda _: wanted)
    assert Counter(reply.status_code for reply in replies) == {201: 1, 200: count - 1}
    assert len({reply.json()["id"] for reply in replies}) == 1


def test_different_content_for_one_operation(crowd):
    key = uuid.uuid4().hex
    replies = crowd.at_once(50, "/actions", lambda number: refund(100 + number, key))
    assert Counter(reply.status_code for reply in replies) == {201: 1, 409: 49}


def test_claims_for_one_action(crowd):
    action = crowd.post("/actions", refund()).json()["id"]
    replies = crowd.at_once(
        100, f"/actions/{action}/claims", lambda _: {"claim_request_id": str(uuid.uuid4())}
    )
    assert Counter(reply.status_code for reply in replies) == {201: 1, 409: 99}


def test_decisions_on_one_request(crowd):
    action = crowd.post("/actions", refund(5000)).json()["id"]
    [[approval]] = crowd.stack.sql("SELECT id FROM approvals WHERE action_id = :id", id=action)

    def decide(number):
        decision = {"decision": ("approve", "reject")[number % 2], "reason": "Checked."}
        http = crowd._clients[number % 2]
        return http.post(f"/approvals/{approval}/decision", json=decision, headers=crowd.operator)

    with ThreadPoolExecutor(20) as pool:
        replies = list(pool.map(decide, range(20)))
    assert Counter(reply.status_code for reply in replies) == {200: 1, 409: 19}


def test_leases_expire_while_the_outcome_is_reported(crowd):
    claims = [crowd.claim() for _ in range(40)]
    crowd.stack.sql(
        "UPDATE action_attempts SET lease_expires_at = clock_timestamp() + interval '0.4 s'"
        " WHERE status = 'ACTIVE'"
    )
    # The workers sweep every 0.2 seconds, so some reports come before and some after.
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda claim: crowd.post(*claim[1:]).raise_for_status(), claims))
    states = crowd.stack.sql(
        "SELECT DISTINCT state FROM actions WHERE id = ANY(:ids)",
        ids=[uuid.UUID(action) for action, *_ in claims],
    )
    assert [state for (state,) in states] == ["SUCCEEDED"]


def test_three_workers_deliver_each_event_once(crowd):
    crowd.at_once(60, "/actions", lambda _: refund())
    waiting = "SELECT count(*) FROM outbox_events WHERE status = 'PENDING'"
    eventually(lambda: crowd.stack.sql(waiting) == [(0,)])
    received = Counter(event["id"] for event in crowd.stack.receiver.events)
    [[events]] = crowd.stack.sql("SELECT count(*) FROM action_events")
    assert len(received) == events
    assert set(received.values()) == {1}
