"""Registering and reading actions through the API, on real PostgreSQL."""

import asyncio
import json
import uuid

import pytest
from sqlalchemy import func, select, text

from app import admin
from app.modules.actions import Action
from app.modules.audit import ActionEvent
from app.shared.auth.models import ApiKey


def body(**overrides):
    return {
        "name": "payments.refund",
        "operation_key": "case:1042:refund:1",
        "agent": "refund-bot",
        "resource": {"type": "invoice", "id": "INV-104"},
        "input": {"amount": 2000, "currency": "EUR"},
    } | overrides


def code(response):
    return response.status_code, response.json()["error"]["code"]


async def count(session, model):
    return await session.scalar(select(func.count()).select_from(model))


async def test_register_creates_action_and_first_event(api, new_project):
    project = await new_project()
    headers = project["headers"] | {"X-Request-ID": "req-1"}
    created = await api.post("/actions", json=body(), headers=headers)
    assert created.status_code == 201
    assert created.headers["x-request-id"] == "req-1"
    action = created.json()
    assert (action["state"], action["version"]) == ("AUTHORIZED", 2)
    assert action["agent_id"] == project["agent_id"]
    assert action["input_fingerprint"].startswith("v1:93d66907f818")

    detail = await api.get(f"/actions/{action['id']}", headers=project["headers"])
    assert detail.json() == action | {"input": {"amount": 2000, "currency": "EUR"}}

    events = await api.get(f"/actions/{action['id']}/events", headers=project["headers"])
    [event, decision] = events.json()["items"]
    assert (decision["type"], decision["to_state"]) == ("policy.allowed", "AUTHORIZED")
    assert decision["data"]["policy_version"] == 1
    del event["created_at"]
    assert event == {
        "sequence": 1,
        "type": "action.requested",
        "from_state": None,
        "to_state": "REQUESTED",
        "actor": {"type": "agent", "id": project["agent_id"]},
        "data": {"api_key_id": str(project["key_id"]), "request_id": "req-1"},
    }


async def test_identical_repeat_returns_the_same_action(api, new_project, db_session):
    headers = (await new_project())["headers"]
    first = await api.post("/actions", json=body(), headers=headers)
    # Key order is not part of the intent.
    again = body(input={"currency": "EUR", "amount": 2000})
    second = await api.post("/actions", json=again, headers=headers)
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json() == second.json()
    assert (await count(db_session, Action), await count(db_session, ActionEvent)) == (1, 2)


@pytest.mark.parametrize(
    "changed",
    [
        {"input": {"amount": 2001, "currency": "EUR"}},
        {"name": "payments.capture"},
        {"resource": {"type": "invoice", "id": "INV-105"}},
    ],
)
async def test_changed_intent_is_a_conflict(api, new_project, changed):
    headers = (await new_project())["headers"]
    original = (await api.post("/actions", json=body(), headers=headers)).json()
    conflict = await api.post("/actions", json=body(**changed), headers=headers)
    assert code(conflict) == (409, "OPERATION_KEY_CONFLICT")
    assert conflict.json()["error"]["details"] == {"action_id": original["id"]}
    unchanged = (await api.get(f"/actions/{original['id']}", headers=headers)).json()
    assert unchanged["input"] == body()["input"]
    assert unchanged["version"] == 2


async def test_concurrent_identical_registrations_create_one_action(
    api, new_project, db_session
):
    headers = (await new_project())["headers"]
    responses = await asyncio.gather(
        *(api.post("/actions", json=body(), headers=headers) for _ in range(20))
    )
    assert sorted(r.status_code for r in responses) == [200] * 19 + [201]
    assert len({r.json()["id"] for r in responses}) == 1
    assert (await count(db_session, Action), await count(db_session, ActionEvent)) == (1, 2)


async def test_concurrent_different_registrations_have_one_winner(api, new_project, db_session):
    headers = (await new_project())["headers"]
    responses = await asyncio.gather(
        *(
            api.post("/actions", json=body(input={"amount": n}), headers=headers)
            for n in range(10)
        )
    )
    assert sorted(r.status_code for r in responses) == [201] + [409] * 9
    assert await count(db_session, Action) == 1


@pytest.mark.parametrize(("outcome", "status"), [("commit", 200), ("rollback", 201)])
async def test_registration_waits_for_an_uncommitted_duplicate(
    api, new_project, db_session, outcome, status
):
    project = await new_project()
    fingerprint = "v1:93d66907f818654d6bcb86fe777feced042719c0027638ffe053c9f22d9e7099"
    db_session.add(
        Action(
            tenant_id=uuid.UUID(project["tenant_id"]),
            project_id=uuid.UUID(project["project_id"]),
            agent_id=uuid.UUID(project["agent_id"]),
            name="payments.refund",
            operation_key="case:1042:refund:1",
            resource_type="invoice",
            resource_id="INV-104",
            input_fingerprint=fingerprint,
        )
    )
    await db_session.flush()  # holds the operation key, uncommitted
    request = asyncio.create_task(api.post("/actions", json=body(), headers=project["headers"]))
    done, _ = await asyncio.wait({request}, timeout=0.5)
    assert not done
    await getattr(db_session, outcome)()
    assert (await asyncio.wait_for(request, 5)).status_code == status
    assert await count(db_session, Action) == 1


async def test_failed_event_leaves_no_action(api, new_project, db_session, monkeypatch):
    headers = (await new_project())["headers"]

    async def fail(*_args, **_kwargs):
        raise RuntimeError("event write failed")

    monkeypatch.setattr("app.modules.actions.service.append_event", fail)
    with pytest.raises(RuntimeError, match="event write failed"):
        await api.post("/actions", json=body(), headers=headers)
    assert await count(db_session, Action) == 0


async def test_other_projects_cannot_see_an_action(api, new_project):
    ours = await new_project("acme")
    theirs = await new_project("globex", agent="other-bot")
    action = (await api.post("/actions", json=body(), headers=ours["headers"])).json()

    for path in (f"/actions/{action['id']}", f"/actions/{action['id']}/events"):
        assert code(await api.get(path, headers=theirs["headers"])) == (404, "NOT_FOUND")
    listed = await api.get("/actions", headers=theirs["headers"])
    assert listed.json() == {"items": [], "next_cursor": None}
    agents = await api.get("/agents", headers=theirs["headers"])
    assert [agent["name"] for agent in agents.json()["items"]] == ["other-bot"]

    # Another tenant's agent is unknown, and the same key there is a separate action.
    borrowed = await api.post("/actions", json=body(), headers=theirs["headers"])
    assert code(borrowed) == (422, "UNKNOWN_AGENT")
    own = await api.post("/actions", json=body(agent="other-bot"), headers=theirs["headers"])
    assert own.status_code == 201
    assert own.json()["id"] != action["id"]


async def test_projects_of_one_tenant_are_separate(api, new_project, db_session):
    project = await new_project()
    action = (await api.post("/actions", json=body(), headers=project["headers"])).json()

    def second_project(session):
        project_id = admin.create_project(session, uuid.UUID(project["tenant_id"]), "billing")
        return admin.create_key(session, uuid.UUID(project_id), "test")

    key = await db_session.run_sync(second_project)
    await db_session.commit()
    headers = {"Authorization": f"Bearer {key}"}
    assert code(await api.get(f"/actions/{action['id']}", headers=headers)) == (404, "NOT_FOUND")
    assert (await api.get("/actions", headers=headers)).json()["items"] == []


ENDPOINTS = [
    ("POST", "/actions"),
    ("GET", "/actions"),
    ("GET", f"/actions/{uuid.uuid4()}"),
    ("GET", f"/actions/{uuid.uuid4()}/events"),
    ("GET", "/agents"),
]


@pytest.mark.parametrize(("method", "path"), ENDPOINTS)
async def test_every_endpoint_needs_a_valid_key(api, new_project, db_session, method, path):
    key = (await new_project())["key"]
    wrong_secret = key[:-4] + ("AAAA" if key[-4:] != "AAAA" else "BBBB")
    unknown_id = f"atlas_{uuid.uuid4().hex}_{key.split('_', 2)[2]}"
    payload = body() if method == "POST" else None
    answers = []
    for header in (None, "Bearer nonsense", f"Bearer {wrong_secret}", f"Bearer {unknown_id}"):
        headers = {"Authorization": header} if header else {}
        response = await api.request(method, path, json=payload, headers=headers)
        assert code(response) == (401, "UNAUTHENTICATED")
        assert response.headers["www-authenticate"] == "Bearer"
        answers.append(response.json())
    assert all(answer == answers[0] for answer in answers)
    assert await count(db_session, Action) == 0


async def test_revoked_key_stops_working(api, new_project, db_session):
    project = await new_project()
    assert (await api.get("/actions", headers=project["headers"])).status_code == 200
    await db_session.run_sync(admin.revoke_key, project["key_id"])
    await db_session.commit()
    assert code(await api.get("/actions", headers=project["headers"])) == (401, "UNAUTHENTICATED")


async def test_key_secret_is_not_stored(new_project, db_session):
    project = await new_project()
    stored = await db_session.scalar(select(ApiKey))
    assert project["key"].split("_", 2)[2] not in repr(vars(stored))


async def test_sensitive_fields_are_never_stored(api, new_project, db_session):
    headers = (await new_project())["headers"]
    secret = "4111-1111"
    request = body(
        input={"amount": 1, "card": {"number": secret}}, sensitive_fields=["/card/number"]
    )
    created = await api.post("/actions", json=request, headers=headers)
    detail = await api.get(f"/actions/{created.json()['id']}", headers=headers)
    assert detail.json()["input"] == {"amount": 1, "card": {"number": {"$atlas": "redacted"}}}
    rows = await db_session.execute(
        text("SELECT actions::text FROM actions UNION ALL SELECT e::text FROM action_events e")
    )
    assert secret not in str(rows.all())

    # The hidden value still counts as intent.
    request["input"]["card"]["number"] = "4222-2222"
    changed = await api.post("/actions", json=request, headers=headers)
    assert code(changed) == (409, "OPERATION_KEY_CONFLICT")


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"input": {"amount": 20.5}}, "INVALID_ACTION_INPUT"),
        ({"input": {"amount": 2**53}}, "INVALID_ACTION_INPUT"),
        ({"input": {"note": "hunter2\x00"}}, "INVALID_ACTION_INPUT"),
        ({"input": {"note": "\ud800"}}, "INVALID_ACTION_INPUT"),
        ({"sensitive_fields": ["/amuont"]}, "INVALID_ACTION_INPUT"),
        ({"agent": "stranger"}, "UNKNOWN_AGENT"),
        ({"operation_key": ""}, "INVALID_REQUEST"),
        ({"operation_key": "hunter2\x00"}, "INVALID_REQUEST"),
        ({"operation_key": "hunter2" * 50}, "INVALID_REQUEST"),
        ({"input": ["hunter2"]}, "INVALID_REQUEST"),
        ({"sensitive_feilds": ["/amount"]}, "INVALID_REQUEST"),
        ({"\ud800": 1}, "INVALID_REQUEST"),
    ],
)
async def test_invalid_registrations(api, new_project, db_session, overrides, expected):
    headers = (await new_project())["headers"]
    # json.dumps escapes the invalid Unicode that httpx cannot encode.
    response = await api.post(
        "/actions",
        content=json.dumps(body(**overrides)),
        headers=headers | {"Content-Type": "application/json"},
    )
    assert code(response) == (422, expected)
    assert "hunter2" not in response.text
    assert await count(db_session, Action) == 0


@pytest.mark.parametrize(
    "raw",
    [b"{", b"[" * 100_000, b'{"input": {"a": ' + b"9" * 5000 + b"}}"],
    ids=["truncated", "deep", "huge-integer"],
)
async def test_unreadable_json_is_a_client_error(api, new_project, raw):
    headers = (await new_project())["headers"] | {"Content-Type": "application/json"}
    response = await api.post("/actions", content=raw, headers=headers)
    assert response.status_code in (400, 422)
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


async def test_listing_pages_filters_and_orders(api, new_project, db_session):
    headers = (await new_project())["headers"]
    for n in range(5):
        name = "payments.refund" if n % 2 else "crm.update"
        request = body(operation_key=f"key-{n}", name=name)
        assert (await api.post("/actions", json=request, headers=headers)).status_code == 201
    # Equal timestamps: only the ID keeps pages from skipping or repeating rows.
    await db_session.execute(text("UPDATE actions SET created_at = '2027-01-11T09:00:00Z'"))
    await db_session.commit()

    seen, params = [], {"limit": 2}
    while True:
        page = (await api.get("/actions", params=params, headers=headers)).json()
        seen.append([item["operation_key"] for item in page["items"]])
        if page["next_cursor"] is None:
            break
        params["cursor"] = page["next_cursor"]
    assert [len(keys) for keys in seen] == [2, 2, 1]
    assert {key for keys in seen for key in keys} == {f"key-{n}" for n in range(5)}

    await db_session.execute(
        text("UPDATE actions SET created_at = '2027-01-12T09:00:00Z' WHERE operation_key = 'key-3'")
    )
    await db_session.commit()
    refunds = await api.get("/actions", params={"name": "payments.refund"}, headers=headers)
    assert [item["operation_key"] for item in refunds.json()["items"]] == ["key-3", "key-1"]
    for state, expected in (("AUTHORIZED", 2), ("DENIED", 3), ("SUCCEEDED", 0)):
        listed = await api.get("/actions", params={"state": state}, headers=headers)
        assert len(listed.json()["items"]) == expected


@pytest.mark.parametrize(
    "params",
    [{"cursor": "nonsense"}, {"cursor": "é"}, {"state": "DONE"}, {"limit": 101}, {"name": "\x00"}],
)
async def test_invalid_listing_parameters(api, new_project, params):
    headers = (await new_project())["headers"]
    response = await api.get("/actions", params=params, headers=headers)
    assert code(response) == (422, "INVALID_REQUEST")


async def test_unknown_paths_and_methods_use_the_envelope(api):
    assert code(await api.get("/nothing")) == (404, "NOT_FOUND")
    assert code(await api.delete("/actions")) == (405, "METHOD_NOT_ALLOWED")
