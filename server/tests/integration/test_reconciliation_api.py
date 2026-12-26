"""Settling unknown outcomes, on real PostgreSQL."""

import asyncio
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.modules.reconciliation.service import backoff, expire_lookups

FOUND = {"result": "found", "provider_reference": "re_9"}
ABSENT = {"result": "not_found", "absence_proven_after_seconds": 0}
FAILED = {"result": "failed", "reason": "ReadTimeout"}
EVIDENCE = {"reason": "Seen in the dashboard.", "evidence": "https://provider.test/re_9"}


def code(response):
    return response.status_code, response.json()["error"]["code"]


class Case:
    """One action whose outcome is unknown."""

    def __init__(self, api, session, sessions, project, operator):
        self.api, self.session, self.sessions = api, session, sessions
        self.agent, self.operator = project["headers"], operator["headers"]

    async def post(self, path, body=None, headers=None):
        return await self.api.post(path, json=body, headers=headers or self.agent)

    async def get(self, path=""):
        response = await self.api.get(f"/actions/{self.id}{path}", headers=self.agent)
        return response.json()

    async def sql(self, statement):
        await self.session.execute(text(statement))
        await self.session.commit()

    async def start(self, key="k1", outcome=None):
        body = {
            "name": "payments.refund",
            "operation_key": key,
            "agent": "refund-bot",
            "resource": {"type": "invoice", "id": "INV-104"},
            "input": {"amount": 100},
        }
        self.id = (await self.post("/actions", body)).json()["id"]
        await self.attempt(outcome or {"outcome": "unknown", "reason": "timeout"})

    async def attempt(self, outcome):
        claim = await self.post(
            f"/actions/{self.id}/claims", {"claim_request_id": str(uuid.uuid4())}
        )
        assert claim.status_code == 201, claim.text
        attempt = claim.json()
        await self.post(
            f"/actions/{self.id}/attempts/{attempt['attempt_id']}/outcomes",
            outcome | {"fencing_token": attempt["fencing_token"]},
        )

    async def due(self):
        await self.sql("UPDATE reconciliation_requests SET next_lookup_at = clock_timestamp()")

    async def look_up(self, headers=None, names=("payments.refund",)):
        response = await self.post(
            "/reconciliation/lookups", {"action_names": list(names)}, headers
        )
        return response.json()["lookup"]

    async def answer(self, lookup, body, headers=None, **changes):
        body = {"lookup_number": lookup["lookup_number"]} | body | changes
        path = f"/reconciliation/lookups/{lookup['request_id']}/answers"
        return await self.post(path, body, headers)

    async def resolve(self, outcome="applied", headers=None):
        path = f"/actions/{self.id}/manual-resolution"
        return await self.post(path, EVIDENCE | {"outcome": outcome}, headers or self.operator)

    async def unsettled(self):
        response = await self.api.get("/reconciliation", headers=self.agent)
        return response.json()["items"]

    async def event_types(self):
        return [event["type"] for event in (await self.get("/events"))["items"]]


@pytest.fixture
async def case(api, pg_engine, db_session, new_project, new_person):
    project = await new_project()
    operator = await new_person(project, "operator")
    sessions = async_sessionmaker(bind=pg_engine, expire_on_commit=False)
    case = Case(api, db_session, sessions, project, operator)
    await case.start()
    return case


async def test_an_unknown_outcome_is_visible_and_waits_a_moment(case):
    [item] = await case.unsettled()
    assert item["action"]["id"] == case.id
    assert item["lookup"]["status"] == "PENDING"
    assert (item["lookup"]["lookups"], item["lookup"]["overdue"]) == (0, False)
    assert await case.look_up() is None  # the provider may not show it yet
    await case.sql("UPDATE reconciliation_requests SET next_lookup_at = now() - interval '2 min'")
    [item] = await case.unsettled()
    assert item["lookup"]["overdue"] is True


async def test_found_means_applied(case):
    await case.due()
    lookup = await case.look_up()
    assert lookup["action"]["input"] == {"amount": 100}
    assert lookup["idempotency_key"] == f"atlas-{case.id}"
    assert (await case.get())["state"] == "RECONCILING"
    for _ in range(2):  # a lost response is repeated
        answered = await case.answer(lookup, FOUND)
        assert (answered.status_code, answered.json()["state"]) == (200, "SUCCEEDED")
    [receipt] = (await case.get("/receipts"))["items"]
    assert (receipt["source"], receipt["provider_reference"]) == ("lookup", "re_9")
    assert (await case.event_types())[-2:] == [
        "reconciliation.lookup_started",
        "reconciliation.resolved",
    ]
    assert await case.unsettled() == []


async def test_proven_absence_allows_a_new_attempt(case):
    await case.due()
    answered = await case.answer(await case.look_up(), ABSENT)
    assert answered.json()["state"] == "NOT_APPLIED"
    await case.attempt({"outcome": "unknown", "reason": "timeout"})
    await case.due()
    assert (await case.look_up())["lookup_number"] == 1  # a new request
    assert (await case.get())["state"] == "RECONCILING"


@pytest.mark.parametrize("seconds", [None, 3600])
async def test_absence_too_early_or_never_proven_settles_nothing(case, seconds):
    await case.due()
    body = ABSENT | {"absence_proven_after_seconds": seconds}
    answered = await case.answer(await case.look_up(), body)
    assert answered.json()["state"] == "OUTCOME_UNKNOWN"
    assert (await case.get("/receipts"))["items"] == []
    wait = await case.session.scalar(
        text("SELECT extract(epoch FROM next_lookup_at - now()) FROM reconciliation_requests")
    )
    # Not before the moment at which the answer would count.
    assert (wait > 3500) if seconds else (5 < wait < 11)


async def test_absence_against_earlier_proof_needs_a_person(case):
    await case.sql(
        "INSERT INTO receipts (id, tenant_id, project_id, action_id, source, effect,"
        " provider_reference) SELECT gen_random_uuid(), tenant_id, project_id, id, 'report',"
        " 'applied', 're_1' FROM actions"
    )
    await case.due()
    answered = await case.answer(await case.look_up(), ABSENT)
    assert answered.json()["state"] == "MANUAL_REVIEW"


async def test_lookups_back_off_and_end_with_a_person(case, monkeypatch):
    monkeypatch.setenv("ATLAS_MAX_LOOKUPS", "3")
    from app.shared.config import get_settings

    get_settings.cache_clear()
    try:
        for number in (1, 2, 3):
            await case.due()
            lookup = await case.look_up()
            assert lookup["lookup_number"] == number
            state = (await case.answer(lookup, FAILED)).json()["state"]
            assert state == ("OUTCOME_UNKNOWN" if number < 3 else "MANUAL_REVIEW")
            assert await case.look_up() is None
    finally:
        get_settings.cache_clear()
    [item] = await case.unsettled()
    assert (item["lookup"]["status"], item["lookup"]["last_reason"]) == ("EXHAUSTED", "ReadTimeout")
    assert item["lookup"]["next_lookup_at"] is None
    assert (await case.resolve()).json()["state"] == "SUCCEEDED"


def test_backoff_grows_to_an_hour():
    assert [backoff(n).total_seconds() for n in (1, 2, 3, 7, 50)] == [10, 30, 90, 3600, 3600]


async def test_one_caller_gets_each_lookup(case):
    await case.due()
    lookups = await asyncio.gather(*(case.look_up() for _ in range(8)))
    assert len([lookup for lookup in lookups if lookup]) == 1


async def test_lookups_are_only_for_the_asked_names(case):
    await case.due()
    assert await case.look_up(names=["crm.update"]) is None
    assert await case.look_up() is not None


async def test_crashed_lookup_is_taken_back(case):
    await case.due()
    stale = await case.look_up()
    assert await expire_lookups(case.sessions, 8) == 0
    await case.sql("UPDATE reconciliation_requests SET lease_expires_at = now()")
    counts = await asyncio.gather(*(expire_lookups(case.sessions, 8) for _ in range(4)))
    assert sum(counts) == 1
    assert (await case.get())["state"] == "OUTCOME_UNKNOWN"
    assert code(await case.answer(stale, FOUND)) == (409, "LOOKUP_NOT_CURRENT")
    await case.due()
    assert (await case.answer(await case.look_up(), FOUND)).json()["state"] == "SUCCEEDED"
    assert code(await case.answer(stale, FOUND)) == (409, "LOOKUP_NOT_CURRENT")


@pytest.mark.parametrize("stage", ["unknown", "looking"])
@pytest.mark.parametrize(
    ("outcome", "state"), [("applied", "SUCCEEDED"), ("not_applied", "NOT_APPLIED")]
)
async def test_operator_resolves_with_evidence(case, stage, outcome, state):
    lookup = None
    if stage == "looking":
        await case.due()
        lookup = await case.look_up()
    resolved = await case.resolve(outcome)
    assert (resolved.json()["state"], resolved.json()["state_reason"]) == (
        state,
        EVIDENCE["reason"],
    )
    [receipt] = (await case.get("/receipts"))["items"]
    assert (receipt["source"], receipt["effect"]) == ("operator", outcome)
    assert receipt["detail"] == EVIDENCE["evidence"]
    last = (await case.get("/events"))["items"][-1]
    assert (last["actor"]["type"], last["data"]["evidence"]) == ("user", EVIDENCE["evidence"])
    if lookup:
        assert code(await case.answer(lookup, FOUND)) == (409, "LOOKUP_NOT_CURRENT")
    assert code(await case.resolve()) == (409, "OUTCOME_NOT_IN_QUESTION")


async def test_concurrent_resolutions_have_one_winner(case):
    responses = await asyncio.gather(
        *(case.resolve(outcome) for outcome in ["applied", "not_applied"] * 4)
    )
    assert sorted(r.status_code for r in responses) == [200] + [409] * 7


async def test_only_operators_resolve(case, new_person, new_project):
    for path, body in (
        (f"/actions/{case.id}/manual-resolution", EVIDENCE | {"outcome": "applied"}),
        (f"/actions/{case.id}/reconciliation", None),
    ):
        assert code(await case.post(path, body)) == (403, "FORBIDDEN")
    missing = await case.post(
        f"/actions/{case.id}/manual-resolution",
        {"outcome": "applied", "reason": "x", "evidence": ""},
        case.operator,
    )
    assert missing.status_code == 422
    assert (await case.get())["state"] == "OUTCOME_UNKNOWN"


async def test_operator_can_ask_for_a_lookup_now(case):
    path = f"/actions/{case.id}/reconciliation"
    assert await case.look_up() is None
    assert (await case.post(path, headers=case.operator)).status_code == 202
    assert await case.look_up() is not None
    assert code(await case.post(path, headers=case.operator)) == (409, "OUTCOME_NOT_IN_QUESTION")


async def test_people_cannot_answer_lookups(case):
    refused = await case.post(
        "/reconciliation/lookups", {"action_names": ["payments.refund"]}, case.operator
    )
    assert code(refused) == (403, "FORBIDDEN")


async def test_other_projects_see_and_settle_nothing(case, new_project, new_person):
    globex = await new_project("globex")
    stranger = (await new_person(globex, "administrator", "eve@globex.test"))["headers"]
    await case.due()
    assert await case.look_up(globex["headers"]) is None
    lookup = await case.look_up()
    assert code(await case.answer(lookup, FOUND, globex["headers"])) == (404, "NOT_FOUND")
    assert code(await case.resolve(headers=stranger)) == (404, "NOT_FOUND")
    for path in ("receipts", "reconciliation"):
        response = await case.api.get(f"/actions/{case.id}/{path}", headers=stranger)
        assert code(response) == (404, "NOT_FOUND")
    listed = await case.api.get("/reconciliation", headers=stranger)
    assert listed.json()["items"] == []


async def test_unsettled_actions_are_paged_oldest_first(case):
    first = case.id
    for key in ("k2", "k3"):
        await case.start(key)
    page = (await case.api.get("/reconciliation?limit=2", headers=case.agent)).json()
    rest = await case.api.get(
        "/reconciliation", params={"cursor": page["next_cursor"]}, headers=case.agent
    )
    ids = [item["action"]["id"] for item in page["items"] + rest.json()["items"]]
    assert (ids[0], ids[2], len(set(ids))) == (first, case.id, 3)


async def test_reported_outcomes_leave_receipts(case):
    applied = {"outcome": "applied", "receipt": {"provider_reference": "re_1"}}
    await case.start("k2", applied)
    [receipt] = (await case.get("/receipts"))["items"]
    assert (receipt["source"], receipt["provider_reference"]) == ("report", "re_1")
