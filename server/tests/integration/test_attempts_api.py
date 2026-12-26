"""Claims, leases, and outcome reports, on real PostgreSQL."""

import asyncio
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.modules.attempts import expire_leases
from app.workers.loop import Job, run_worker

APPLIED = {"outcome": "applied", "receipt": {"provider_reference": "re_1"}}
NOT_APPLIED = {"outcome": "not_applied", "retriable": True, "reason": "declined"}
FAILED = NOT_APPLIED | {"retriable": False}
UNKNOWN = {"outcome": "unknown", "reason": "timeout"}


class Flow:
    """One action, and the calls an agent makes on it."""

    def __init__(self, api, session, sessions, headers):
        self.api, self.session, self.sessions, self.headers = api, session, sessions, headers

    async def register(self):
        body = {
            "name": "payments.refund",
            "operation_key": "k1",
            "agent": "refund-bot",
            "resource": {"type": "invoice", "id": "INV-104"},
            "input": {"amount": 2000},
        }
        created = await self.api.post("/actions", json=body, headers=self.headers)
        self.path = f"/actions/{created.json()['id']}"

    async def sql(self, statement):
        await self.session.execute(text(statement))
        await self.session.commit()

    async def set_state(self, state):
        await self.sql(f"UPDATE actions SET state = '{state}'")

    async def post(self, path, body):
        return await self.api.post(f"{self.path}{path}", json=body, headers=self.headers)

    async def get(self, path=""):
        return (await self.api.get(f"{self.path}{path}", headers=self.headers)).json()

    async def claim(self, claim_request_id=None):
        body = {"claim_request_id": str(claim_request_id or uuid.uuid4())}
        return await self.post("/claims", body)

    async def beat(self, claim, **overrides):
        body = {"fencing_token": claim["fencing_token"]} | overrides
        return await self.post(f"/attempts/{claim['attempt_id']}/heartbeat", body)

    async def report(self, claim, outcome, **overrides):
        body = outcome | {"fencing_token": claim["fencing_token"]} | overrides
        return await self.post(f"/attempts/{claim['attempt_id']}/outcomes", body)

    async def run_out_lease(self):
        await self.sql(
            "UPDATE action_attempts SET lease_expires_at = clock_timestamp() - interval '1 second'"
            " WHERE status = 'ACTIVE'"
        )

    async def expire(self):
        await self.run_out_lease()
        assert await expire_leases(self.sessions) == 1

    async def state(self):
        return (await self.get())["state"]

    async def events(self):
        return (await self.get("/events"))["items"]


@pytest.fixture
async def flow(api, pg_engine, db_session, new_project):
    headers = (await new_project())["headers"]
    sessions = async_sessionmaker(bind=pg_engine, expire_on_commit=False)
    flow = Flow(api, db_session, sessions, headers)
    await flow.register()
    return flow


def code(response):
    return response.status_code, response.json()["error"]["code"]


async def test_claim_starts_an_attempt(flow):
    response = await flow.claim()
    assert response.status_code == 201
    claim = response.json()
    assert claim["fencing_token"] == 1
    assert claim["lease_seconds"] == 60
    assert claim["idempotency_key"] == f"atlas-{flow.path.split('/')[-1]}"
    action = await flow.get()
    assert (action["state"], action["version"]) == ("EXECUTING", 3)
    event = (await flow.events())[-1]
    assert (event["type"], event["from_state"], event["to_state"]) == (
        "attempt.claimed",
        "AUTHORIZED",
        "EXECUTING",
    )
    assert event["data"]["attempt_id"] == claim["attempt_id"]


async def test_concurrent_claims_have_one_winner(flow):
    responses = await asyncio.gather(*(flow.claim() for _ in range(20)))
    assert sorted(r.status_code for r in responses) == [201] + [409] * 19
    losers = [r.json()["error"] for r in responses if r.status_code == 409]
    assert all(error["code"] == "ACTION_NOT_CLAIMABLE" for error in losers)
    assert all(error["details"] == {"state": "EXECUTING"} for error in losers)
    assert len((await flow.get("/attempts"))["items"]) == 1


async def test_repeated_claim_request_returns_the_same_attempt(flow):
    request_id = uuid.uuid4()
    responses = await asyncio.gather(*(flow.claim(request_id) for _ in range(10)))
    assert sorted(r.status_code for r in responses) == [200] * 9 + [201]
    assert len({r.json()["attempt_id"] for r in responses}) == 1
    # Once the lease is gone, a repeat must not look like permission to run.
    await flow.run_out_lease()
    assert code(await flow.claim(request_id)) == (409, "LEASE_EXPIRED")


@pytest.mark.parametrize(
    "state",
    [
        "DENIED",
        "REJECTED",
        "EXECUTING",
        "SUCCEEDED",
        "FAILED",
        "OUTCOME_UNKNOWN",
        "RECONCILING",
        "MANUAL_REVIEW",
    ],
)
async def test_only_authorized_actions_can_be_claimed(flow, state):
    await flow.set_state(state)
    refused = await flow.claim()
    assert code(refused) == (409, "ACTION_NOT_CLAIMABLE")
    assert refused.json()["error"]["details"] == {"state": state}
    assert (await flow.get("/attempts"))["items"] == []


@pytest.mark.parametrize(
    ("outcome", "state"),
    [
        (APPLIED, "SUCCEEDED"),
        (NOT_APPLIED, "NOT_APPLIED"),
        (FAILED, "FAILED"),
        (UNKNOWN, "OUTCOME_UNKNOWN"),
    ],
)
async def test_current_attempt_decides_the_state(flow, outcome, state):
    claim = (await flow.claim()).json()
    first = await flow.report(claim, outcome)
    assert (first.status_code, first.json()) == (200, {"state": state, "version": 4})
    # The response may have been lost: the same report changes nothing.
    again = await flow.report(claim, outcome)
    assert (again.status_code, again.json()) == (200, first.json())
    assert len(await flow.events()) == 4
    different = UNKNOWN if outcome is not UNKNOWN else APPLIED
    assert code(await flow.report(claim, different)) == (409, "OUTCOME_CONFLICT")
    assert await flow.state() == state
    [attempt] = (await flow.get("/attempts"))["items"]
    assert (attempt["status"], attempt["outcome"]) == ("FINISHED", outcome["outcome"])
    retry = await flow.claim()
    if state == "NOT_APPLIED":  # retriable, and policy still allows it
        assert (retry.status_code, retry.json()["fencing_token"]) == (201, 2)
    else:
        assert code(retry) == (409, "ACTION_NOT_CLAIMABLE")


async def test_concurrent_different_reports_have_one_winner(flow):
    claim = (await flow.claim()).json()
    responses = await asyncio.gather(
        *(flow.report(claim, o) for o in (APPLIED, NOT_APPLIED, FAILED, UNKNOWN))
    )
    assert sorted(r.status_code for r in responses) == [200, 409, 409, 409]
    assert len(await flow.events()) == 4


async def test_heartbeat_extends_only_a_live_lease(flow):
    claim = (await flow.claim()).json()
    extended = (await flow.beat(claim)).json()
    assert extended["lease_expires_at"] > claim["lease_expires_at"]
    await flow.run_out_lease()
    assert code(await flow.beat(claim)) == (409, "LEASE_EXPIRED")


async def test_heartbeat_after_the_report_is_refused(flow):
    claim = (await flow.claim()).json()
    await flow.report(claim, APPLIED)
    assert code(await flow.beat(claim)) == (409, "LEASE_EXPIRED")


async def test_expired_lease_is_an_unknown_outcome_not_a_retry(flow):
    claim = (await flow.claim()).json()
    assert await expire_leases(flow.sessions) == 0  # still live
    await flow.expire()
    assert await flow.state() == "OUTCOME_UNKNOWN"
    assert code(await flow.claim()) == (409, "ACTION_NOT_CLAIMABLE")
    event = (await flow.events())[-1]
    assert (event["type"], event["actor"]["type"]) == ("attempt.lease_expired", "system")
    assert event["data"]["attempt_id"] == claim["attempt_id"]
    assert await expire_leases(flow.sessions) == 0


async def test_several_workers_expire_a_lease_once(flow):
    await flow.claim()
    await flow.run_out_lease()
    counts = await asyncio.gather(*(expire_leases(flow.sessions) for _ in range(5)))
    assert sum(counts) == 1
    assert (await flow.get())["version"] == 4


async def test_report_before_the_worker_runs_still_counts(flow):
    claim = (await flow.claim()).json()
    await flow.run_out_lease()
    assert (await flow.report(claim, APPLIED)).status_code == 200
    assert await expire_leases(flow.sessions) == 0
    assert await flow.state() == "SUCCEEDED"


async def test_report_and_expiry_racing_leave_one_result(flow):
    claim = (await flow.claim()).json()
    await flow.run_out_lease()
    reported, _ = await asyncio.gather(flow.report(claim, APPLIED), expire_leases(flow.sessions))
    assert reported.status_code == 200
    assert await flow.state() == "SUCCEEDED"


@pytest.mark.parametrize("lookup_running", [False, True])
@pytest.mark.parametrize(
    ("report", "state"),
    [(APPLIED, "SUCCEEDED"), (NOT_APPLIED, "NOT_APPLIED"), (FAILED, "NOT_APPLIED")],
)
async def test_late_report_settles_an_unknown_outcome(flow, report, state, lookup_running):
    claim = (await flow.claim()).json()
    await flow.expire()
    if lookup_running:
        await flow.sql("UPDATE reconciliation_requests SET next_lookup_at = now()")
        body = {"action_names": ["payments.refund"]}
        await flow.api.post("/reconciliation/lookups", json=body, headers=flow.headers)
        assert await flow.state() == "RECONCILING"
    for _ in range(2):
        late = await flow.report(claim, report)
        assert (late.status_code, late.json()["state"]) == (200, state)
    types = [event["type"] for event in await flow.events()]
    assert types[-2:] == ["attempt.reported_late", "reconciliation.resolved"]
    [receipt] = (await flow.get("/receipts"))["items"]
    assert (receipt["source"], receipt["attempt_id"]) == ("report", claim["attempt_id"])


async def test_late_unknown_report_settles_nothing(flow):
    claim = (await flow.claim()).json()
    await flow.expire()
    late = await flow.report(claim, UNKNOWN)
    assert (late.status_code, late.json()["state"]) == (202, "OUTCOME_UNKNOWN")
    assert (await flow.get("/receipts"))["items"] == []


async def test_late_report_of_an_older_attempt_does_not_settle_the_newer_one(flow):
    stale = (await flow.claim()).json()
    await flow.expire()
    await flow.set_state("AUTHORIZED")
    await flow.claim()
    await flow.expire()
    late = await flow.report(stale, APPLIED)
    assert (late.status_code, late.json()["state"]) == (202, "OUTCOME_UNKNOWN")
    assert len((await flow.get("/receipts"))["items"]) == 1


@pytest.mark.parametrize("state", ["NOT_APPLIED", "AWAITING_APPROVAL", "AUTHORIZED"])
async def test_late_proof_of_the_effect_stops_a_retry(flow, state):
    claim = (await flow.claim()).json()
    await flow.expire()
    await flow.set_state(state)  # as reconciliation and policy will do
    assert (await flow.report(claim, APPLIED)).json()["state"] == "MANUAL_REVIEW"
    assert code(await flow.claim()) == (409, "ACTION_NOT_CLAIMABLE")


async def test_late_denial_does_not_stop_a_retry(flow):
    claim = (await flow.claim()).json()
    await flow.expire()
    await flow.set_state("AUTHORIZED")
    assert (await flow.report(claim, NOT_APPLIED)).json()["state"] == "AUTHORIZED"


@pytest.mark.parametrize(
    ("second", "state"),
    [(APPLIED, "SUCCEEDED"), (NOT_APPLIED, "MANUAL_REVIEW"), (FAILED, "MANUAL_REVIEW")],
)
async def test_late_proof_while_a_second_attempt_runs(flow, second, state):
    stale = (await flow.claim()).json()
    await flow.expire()
    await flow.set_state("AUTHORIZED")
    current = (await flow.claim()).json()
    assert current["fencing_token"] == 2
    assert current["idempotency_key"] == stale["idempotency_key"]

    late = await flow.report(stale, APPLIED)
    assert (late.status_code, late.json()["state"]) == (202, "EXECUTING")
    assert (await flow.events())[-1]["data"]["possible_duplicate"] is True
    decided = await flow.report(current, second)
    assert (decided.status_code, decided.json()["state"]) == (200, state)
    assert (await flow.events())[-1]["data"]["possible_duplicate"] is True


async def test_wrong_fencing_token_is_refused(flow):
    claim = (await flow.claim()).json()
    for response in (
        await flow.beat(claim, fencing_token=2),
        await flow.report(claim, APPLIED, fencing_token=2),
    ):
        assert code(response) == (409, "FENCING_TOKEN_MISMATCH")
    assert await flow.state() == "EXECUTING"


async def test_other_projects_cannot_touch_attempts(flow, new_project):
    claim = (await flow.claim()).json()
    flow.headers = (await new_project("globex"))["headers"]
    for response in (
        await flow.claim(),
        await flow.beat(claim),
        await flow.report(claim, APPLIED),
        await flow.api.get(f"{flow.path}/attempts", headers=flow.headers),
    ):
        assert code(response) == (404, "NOT_FOUND")
    flow.headers = {}
    for response in (
        await flow.claim(),
        await flow.beat(claim),
        await flow.report(claim, APPLIED),
        await flow.api.get(f"{flow.path}/attempts"),
    ):
        assert code(response) == (401, "UNAUTHENTICATED")


@pytest.mark.parametrize(
    "body",
    [
        {"outcome": "applied"},
        {"outcome": "applied", "receipt": {"provider_reference": ""}},
        {"outcome": "applied", "receipt": {"provider_reference": "a\x00"}},
        {"outcome": "not_applied", "reason": "declined"},
        {"outcome": "unknown"},
        {"outcome": "succeeded"},
        {"outcome": "unknown", "reason": "x" * 501},
        UNKNOWN | {"fencing_token": 2**31},
    ],
)
async def test_invalid_reports(flow, body):
    claim = (await flow.claim()).json()
    response = await flow.post(
        f"/attempts/{claim['attempt_id']}/outcomes", {"fencing_token": 1} | body
    )
    assert code(response) == (422, "INVALID_REQUEST")
    assert await flow.state() == "EXECUTING"


async def test_database_allows_one_active_attempt(flow):
    await flow.claim()
    with pytest.raises(IntegrityError, match="uq_action_attempts_active"):
        await flow.sql(
            "INSERT INTO action_attempts (id, tenant_id, project_id, action_id, number,"
            " claim_request_id, status, claimed_at, lease_expires_at)"
            " SELECT gen_random_uuid(), tenant_id, project_id, action_id, 2,"
            " gen_random_uuid(), 'ACTIVE', now(), now() FROM action_attempts"
        )
    await flow.session.rollback()


async def test_worker_loop_survives_errors_and_stops():
    calls, stop = [], asyncio.Event()

    async def sweep():
        calls.append(1)
        if len(calls) == 1:
            raise OSError("database is down")
        if len(calls) == 2:
            return 5  # there may be more, so no waiting
        stop.set()
        return 0

    async def broken():
        raise RuntimeError

    jobs = [Job("Sweep", sweep, 0.01), Job("Broken", broken, 60)]
    await asyncio.wait_for(run_worker(jobs, stop), 5)
    assert len(calls) == 3
