"""Policies, approvals, and roles, on real PostgreSQL."""

import asyncio
import uuid

import pytest
from sqlalchemy import text

from app import admin
from app.shared.auth import Role

ALLOW = {"decision": "allow", "reason": "Small."}
DENY = {"decision": "deny", "reason": "Too large."}
ASK = {"decision": "require_approval", "reason": "Needs a look."}
TIERS = [
    ALLOW | {"when": [{"field": "/input/amount", "op": "lte", "value": 2000}]},
    ASK | {"when": [{"field": "/input/amount", "op": "lte", "value": 10000}]},
    DENY,
]


def code(response):
    return response.status_code, response.json()["error"]["code"]


class World:
    def __init__(self, api, session, project, people):
        self.api, self.session, self.project = api, session, project
        self.agent = project["headers"]
        self.developer, self.operator, self.administrator = people

    async def register(self, amount=5000, key="k1", **extra):
        body = {
            "name": "payments.refund",
            "operation_key": key,
            "agent": "refund-bot",
            "resource": {"type": "invoice", "id": "INV-104"},
            "input": {"amount": amount},
        } | extra
        response = await self.api.post("/actions", json=body, headers=self.agent)
        assert response.status_code in (200, 201), response.text
        return response.json()

    async def claim(self, action):
        body = {"claim_request_id": str(uuid.uuid4())}
        path = f"/actions/{action['id']}/claims"
        return await self.api.post(path, json=body, headers=self.agent)

    async def pending(self):
        response = await self.api.get(
            "/approvals", params={"status": "PENDING"}, headers=self.operator
        )
        return response.json()["items"]

    async def decide(self, approval, decision="approve", headers=None):
        return await self.api.post(
            f"/approvals/{approval['id']}/decision",
            json={"decision": decision, "reason": "Checked."},
            headers=headers or self.operator,
        )

    async def publish(self, rules):
        [policy] = (await self.api.get("/policies", headers=self.agent)).json()["items"]
        response = await self.api.post(
            f"/policies/{policy['id']}/versions",
            json={"base_version": policy["current_version"], "rules": rules},
            headers=self.administrator,
        )
        assert response.status_code == 201, response.text

    async def get(self, action, path=""):
        return (await self.api.get(f"/actions/{action['id']}{path}", headers=self.agent)).json()

    async def event_types(self, action):
        return [event["type"] for event in (await self.get(action, "/events"))["items"]]

    async def expire_approvals(self):
        await self.session.execute(
            text("UPDATE approvals SET expires_at = clock_timestamp() - interval '1 second'")
        )
        await self.session.commit()


@pytest.fixture
async def world(api, db_session, new_project, new_person):
    project = await new_project(policies={"payments.refund": TIERS})
    people = [
        (await new_person(project, role, f"{role}@acme.test"))["headers"]
        for role in ("developer", "operator", "administrator")
    ]
    return World(api, db_session, project, people)


@pytest.mark.parametrize(
    ("amount", "state", "reason"),
    [
        (2000, "AUTHORIZED", "Small."),
        (2001, "AWAITING_APPROVAL", "Needs a look."),
        (10001, "DENIED", "Too large."),
    ],
)
async def test_policy_decides_at_registration(world, amount, state, reason):
    action = await world.register(amount)
    assert (action["state"], action["state_reason"]) == (state, reason)
    claimed = await world.claim(action)
    assert claimed.status_code == (201 if state == "AUTHORIZED" else 409)


async def test_no_policy_denies(world):
    action = await world.register(name="crm.delete")
    assert action["state"] == "DENIED"
    assert "No policy" in action["state_reason"]


async def test_policy_on_a_hidden_field_denies(world):
    action = await world.register(sensitive_fields=["/amount"])
    assert (action["state"], "hidden" in action["state_reason"]) == ("DENIED", True)


async def test_approve_then_run_once(world):
    action = await world.register()
    [approval] = await world.pending()
    assert approval["action"]["input"] == {"amount": 5000}
    assert approval["policy_reason"] == "Needs a look."
    decided = await world.decide(approval)
    assert decided.status_code == 200
    assert (decided.json()["status"], decided.json()["action"]["state"]) == (
        "APPROVED",
        "AUTHORIZED",
    )
    assert await world.pending() == []

    claim = (await world.claim(action)).json()
    assert await world.event_types(action) == [
        "action.requested",
        "approval.requested",
        "approval.approved",
        "attempt.claimed",
    ]
    events = (await world.get(action, "/events"))["items"]
    assert events[2]["actor"]["type"] == "user"
    assert events[3]["data"]["approval_id"] == approval["id"]

    # The approval is used up: a retry needs a new one.
    await world.api.post(
        f"/actions/{action['id']}/attempts/{claim['attempt_id']}/outcomes",
        json={"fencing_token": 1, "outcome": "not_applied", "retriable": True, "reason": "x"},
        headers=world.agent,
    )
    assert (await world.register())["state"] == "AWAITING_APPROVAL"
    [second] = await world.pending()
    assert second["id"] != approval["id"]


async def test_reject_is_final(world):
    action = await world.register()
    [approval] = await world.pending()
    assert (await world.decide(approval, "reject")).json()["action"]["state"] == "REJECTED"
    assert code(await world.claim(action)) == (409, "ACTION_NOT_CLAIMABLE")
    assert (await world.register())["state"] == "REJECTED"
    assert code(await world.decide(approval)) == (409, "APPROVAL_CLOSED")


async def test_concurrent_decisions_have_one_winner(world):
    await world.register()
    [approval] = await world.pending()
    responses = await asyncio.gather(
        *(world.decide(approval, d) for d in ["approve", "reject"] * 5)
    )
    assert sorted(r.status_code for r in responses) == [200] + [409] * 9


async def test_expired_request_cannot_be_approved_and_is_replaced_on_repeat(world):
    action = await world.register()
    [approval] = await world.pending()
    await world.expire_approvals()
    assert await world.pending() == []
    assert code(await world.decide(approval)) == (409, "APPROVAL_CLOSED")
    old = await world.api.get(f"/approvals/{approval['id']}", headers=world.operator)
    assert old.json()["status"] == "EXPIRED"
    assert (await world.get(action))["state"] == "AWAITING_APPROVAL"

    assert (await world.register())["id"] == action["id"]
    [fresh] = await world.pending()
    assert fresh["id"] != approval["id"]
    await world.register()  # a live request is not replaced
    assert [item["id"] for item in await world.pending()] == [fresh["id"]]


async def test_expired_approval_cannot_authorize_a_claim(world):
    action = await world.register()
    [approval] = await world.pending()
    await world.decide(approval)
    await world.expire_approvals()
    refused = await world.claim(action)
    assert code(refused) == (409, "ACTION_NOT_CLAIMABLE")
    assert refused.json()["error"]["details"] == {"state": "AWAITING_APPROVAL"}
    assert len(await world.pending()) == 1


async def test_changed_input_does_not_inherit_an_approval(world):
    await world.register()
    [approval] = await world.pending()
    await world.decide(approval)
    body = {
        "name": "payments.refund",
        "operation_key": "k1",
        "agent": "refund-bot",
        "resource": {"type": "invoice", "id": "INV-104"},
        "input": {"amount": 9000},
    }
    changed = await world.api.post("/actions", json=body, headers=world.agent)
    assert code(changed) == (409, "OPERATION_KEY_CONFLICT")
    other = await world.register(9000, key="k2")
    assert other["state"] == "AWAITING_APPROVAL"


@pytest.mark.parametrize(
    ("rules", "state"),
    [([DENY], "DENIED"), ([ASK], "AWAITING_APPROVAL"), ([], "DENIED")],
)
async def test_policy_is_checked_again_at_the_claim(world, rules, state):
    action = await world.register(100)
    await world.publish(rules)
    refused = await world.claim(action)
    assert refused.json()["error"]["details"] == {"state": state}
    assert (await world.get(action))["state"] == state


async def test_approval_is_bound_to_the_policy_version(world):
    action = await world.register()
    [approval] = await world.pending()
    await world.decide(approval)
    await world.publish([ASK])
    assert code(await world.claim(action)) == (409, "ACTION_NOT_CLAIMABLE")
    [fresh] = await world.pending()
    await world.decide(fresh)
    assert (await world.claim(action)).status_code == 201


async def test_policy_change_while_waiting(world):
    action = await world.register()
    [approval] = await world.pending()
    await world.publish([ASK])
    stale = await world.decide(approval)
    assert code(stale) == (409, "APPROVAL_SUPERSEDED")
    [fresh] = await world.pending()
    assert stale.json()["error"]["details"] == {"approval_id": fresh["id"]}
    await world.publish([DENY])
    assert code(await world.decide(fresh)) == (409, "APPROVAL_CLOSED")
    assert (await world.get(action))["state"] == "DENIED"


async def test_stopped_action_cannot_be_approved(world):
    """Late proof that an earlier attempt worked withdraws the open request."""
    action = await world.register(100)
    claim = (await world.claim(action)).json()
    await world.session.execute(
        text("UPDATE action_attempts SET status = 'EXPIRED'")
    )
    await world.session.execute(text("UPDATE actions SET state = 'NOT_APPLIED'"))
    await world.session.commit()
    await world.publish([ASK])
    await world.register(100)
    [approval] = await world.pending()
    late = await world.api.post(
        f"/actions/{action['id']}/attempts/{claim['attempt_id']}/outcomes",
        json={
            "fencing_token": 1,
            "outcome": "applied",
            "receipt": {"provider_reference": "re_1"},
        },
        headers=world.agent,
    )
    assert late.json()["state"] == "MANUAL_REVIEW"
    assert await world.pending() == []
    assert code(await world.decide(approval)) == (409, "APPROVAL_CLOSED")


async def test_only_operators_decide(world):
    await world.register()
    [approval] = await world.pending()
    for headers in (world.agent, world.developer):
        assert code(await world.decide(approval, headers=headers)) == (403, "FORBIDDEN")
    assert len(await world.pending()) == 1
    assert (await world.decide(approval, headers=world.administrator)).status_code == 200


async def test_only_administrators_publish_policies(world):
    body = {"action_name": "crm.update", "rules": [ALLOW]}
    for headers in (world.agent, world.developer, world.operator):
        refused = await world.api.post("/policies", json=body, headers=headers)
        assert code(refused) == (403, "FORBIDDEN")
    created = await world.api.post("/policies", json=body, headers=world.administrator)
    assert created.status_code == 201
    again = await world.api.post("/policies", json=body, headers=world.administrator)
    assert code(again) == (409, "POLICY_EXISTS")

    path = f"/policies/{created.json()['id']}"
    change = {"base_version": 1, "rules": [DENY]}
    responses = await asyncio.gather(
        *(
            world.api.post(f"{path}/versions", json=change, headers=world.administrator)
            for _ in range(5)
        )
    )
    assert sorted(r.status_code for r in responses) == [201] + [409] * 4
    detail = (await world.api.get(path, headers=world.developer)).json()
    assert [v["version"] for v in detail["versions"]] == [2, 1]
    assert detail["versions"][1]["rules"][0]["reason"] == "Small."


async def test_people_cannot_act_as_agents(world):
    action = await world.register(100)
    body = {"claim_request_id": str(uuid.uuid4())}
    claimed = await world.api.post(
        f"/actions/{action['id']}/claims", json=body, headers=world.administrator
    )
    assert code(claimed) == (403, "FORBIDDEN")


async def test_other_tenants_see_nothing(world, new_project, new_person):
    await world.register()
    [approval] = await world.pending()
    [policy] = (await world.api.get("/policies", headers=world.agent)).json()["items"]
    globex = await new_project("globex", policies={})
    stranger = (await new_person(globex, "administrator", "eve@globex.test"))["headers"]
    assert code(await world.decide(approval, headers=stranger)) == (404, "NOT_FOUND")
    for path in (f"/approvals/{approval['id']}", f"/policies/{policy['id']}"):
        assert code(await world.api.get(path, headers=stranger)) == (404, "NOT_FOUND")
    for path in ("/approvals", "/policies", "/actions"):
        assert (await world.api.get(path, headers=stranger)).json()["items"] == []
    publish = await world.api.post(
        f"/policies/{policy['id']}/versions",
        json={"base_version": 1, "rules": []},
        headers=stranger,
    )
    assert code(publish) == (404, "NOT_FOUND")
    borrowed = stranger | {"X-Atlas-Project": world.project["project_id"]}
    assert code(await world.api.get("/actions", headers=borrowed)) == (403, "FORBIDDEN")


async def test_sign_in_and_out(api, db_session, new_project, new_person):
    person = await new_person(await new_project(), "developer")
    me = (await api.get("/me", headers=person["headers"])).json()
    assert (me["email"], me["projects"][0]["role"]) == ("sam@acme.test", "developer")
    stored = (await db_session.execute(text("SELECT s::text, u::text FROM user_sessions s, users u"))).all()
    assert person["password"] not in str(stored)
    assert person["headers"]["Authorization"].rsplit("_", 1)[-1] not in str(stored)

    wrong = [
        {"email": "sam@acme.test", "password": "wrong"},
        {"email": "nobody@acme.test", "password": person["password"]},
    ]
    answers = [await api.post("/sessions", json=body) for body in wrong]
    assert [code(answer) for answer in answers] == [(401, "INVALID_CREDENTIALS")] * 2
    assert answers[0].json() == answers[1].json()

    assert (await api.delete("/sessions/current", headers=person["headers"])).status_code == 204
    assert code(await api.get("/me", headers=person["headers"])) == (401, "UNAUTHENTICATED")
    assert code(await api.get("/actions", headers=person["headers"])) == (401, "UNAUTHENTICATED")


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE user_sessions SET expires_at = clock_timestamp()",
        "UPDATE users SET disabled_at = clock_timestamp()",
    ],
)
async def test_expired_session_or_disabled_user(api, db_session, new_project, new_person, change):
    person = await new_person(await new_project(), "developer")
    await db_session.execute(text(change))
    await db_session.commit()
    assert code(await api.get("/actions", headers=person["headers"])) == (401, "UNAUTHENTICATED")
    if "disabled" in change:
        body = {"email": person["email"], "password": person["password"]}
        assert code(await api.post("/sessions", json=body)) == (401, "INVALID_CREDENTIALS")


async def test_roles_are_per_project(api, db_session, new_project, new_person):
    project = await new_project()
    person = await new_person(project, "administrator")

    def second_project(session):
        other = admin.create_project(session, uuid.UUID(project["tenant_id"]), "billing")
        admin.set_role(session, uuid.UUID(other), uuid.UUID(person["user_id"]), Role.DEVELOPER)
        return other

    other = await db_session.run_sync(second_project)
    await db_session.commit()
    assert code(await api.get("/actions", headers=person["headers"])) == (400, "PROJECT_REQUIRED")
    body = {"action_name": "crm.update", "rules": []}
    for project_id, status in ((project["project_id"], 201), (other, 403)):
        headers = person["headers"] | {"X-Atlas-Project": project_id}
        assert (await api.post("/policies", json=body, headers=headers)).status_code == status
