"""Reads that only the console needs."""

import pytest


def refund(key="k1", resource="INV-104", amount=100):
    return {
        "name": "payments.refund",
        "operation_key": key,
        "agent": "refund-bot",
        "resource": {"type": "invoice", "id": resource},
        "input": {"amount": amount},
    }


RULES = [
    {
        "when": [{"field": "/input/amount", "op": "lte", "value": 1000}],
        "decision": "allow",
        "reason": "Small.",
    },
    {"decision": "require_approval", "reason": "Large."},
]


@pytest.fixture
async def project(new_project):
    return await new_project(policies={"payments.refund": RULES})


async def test_overview_counts_only_this_project(api, project, new_project):
    empty = (await api.get("/overview", headers=project["headers"])).json()
    assert empty == {"states": [], "pending_approvals": 0}

    for key, amount in (("a", 1), ("b", 1), ("c", 5000)):
        await api.post("/actions", json=refund(key, amount=amount), headers=project["headers"])
    other = await new_project("globex")
    await api.post("/actions", json=refund(), headers=other["headers"])

    overview = (await api.get("/overview", headers=project["headers"])).json()
    counts = {item["state"]: item["count"] for item in overview["states"]}
    assert counts == {"AUTHORIZED": 2, "AWAITING_APPROVAL": 1}
    assert overview["pending_approvals"] == 1
    assert all(item["oldest_change_at"] for item in overview["states"])


async def test_project_directory(api, project, new_project, new_person):
    person = await new_person(project, "operator")
    await new_project("globex", agent="other-bot")
    body = (await api.get("/project", headers=person["headers"])).json()
    assert body["id"] == project["project_id"]
    assert [agent["name"] for agent in body["agents"]] == ["refund-bot"]
    assert [app["name"] for app in body["applications"]] == ["test"]
    [member] = body["members"]
    assert member == {"user_id": person["user_id"], "email": "sam@acme.test", "role": "operator"}
    assert "secret" not in str(body)


async def test_search_and_several_states(api, project):
    headers = project["headers"]
    for key, resource, amount in (
        ("case:1", "INV-1", 1),
        ("case:2", "INV-2", 5000),
        ("other%", "case:9", 1),
    ):
        await api.post("/actions", json=refund(key, resource, amount), headers=headers)

    async def found(**params):
        items = (await api.get("/actions", params=params, headers=headers)).json()["items"]
        return {item["operation_key"] for item in items}

    assert await found(search="case:") == {"case:1", "case:2", "other%"}
    assert await found(search="INV-2") == {"case:2"}
    assert await found(search="%") == set()  # a wildcard is plain text
    assert await found(search="ase") == set()
    assert await found(state=["AUTHORIZED", "AWAITING_APPROVAL"]) == {"case:1", "case:2", "other%"}
    assert await found(state="AWAITING_APPROVAL") == {"case:2"}
    assert await found(state="AUTHORIZED", search="case:1") == {"case:1"}


@pytest.mark.parametrize("path", ["/overview", "/project"])
async def test_needs_a_credential(api, path):
    assert (await api.get(path)).status_code == 401
