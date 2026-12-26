"""The outbox: saved with the change, delivered at least once."""

import asyncio
import hashlib
import hmac
import json
import uuid

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import admin
from app.modules.notifications.delivery import MAX_TRIES, deliver_events


class Receiver:
    def __init__(self):
        self.requests, self.status, self.error = [], 200, None

    async def __call__(self, request):
        await request.aread()
        self.requests.append(request)
        await asyncio.sleep(0.01)
        if self.error:
            raise self.error
        return httpx.Response(self.status)

    @property
    def events(self):
        return [json.loads(request.content) for request in self.requests]


class Outbox:
    def __init__(self, api, session, sessions, project, webhook):
        self.api, self.session, self.sessions, self.project = api, session, sessions, project
        self.webhook_id, self.secret = webhook.split()
        self.receiver = Receiver()

    async def register(self, key="k1", project=None):
        body = {
            "name": "payments.refund",
            "operation_key": key,
            "agent": "refund-bot",
            "resource": {"type": "invoice", "id": "INV-104"},
            "input": {"amount": 100},
        }
        headers = (project or self.project)["headers"]
        response = await self.api.post("/actions", json=body, headers=headers)
        return response.json()

    async def deliver(self):
        return await deliver_events(self.sessions, httpx.MockTransport(self.receiver))

    async def sql(self, statement):
        result = await self.session.execute(text(statement))
        rows = result.all() if result.returns_rows else None
        await self.session.commit()
        return rows

    async def list(self, headers=None, **params):
        response = await self.api.get(
            "/deliveries", params=params, headers=headers or self.project["headers"]
        )
        return response.json()["items"]


@pytest.fixture
async def outbox(api, pg_engine, db_session, new_project):
    project = await new_project()
    webhook = await db_session.run_sync(
        lambda session: admin.create_webhook(
            session, uuid.UUID(project["project_id"]), "https://hooks.test/atlas?token=t0p"
        )
    )
    await db_session.commit()
    sessions = async_sessionmaker(bind=pg_engine, expire_on_commit=False)
    return Outbox(api, db_session, sessions, project, webhook)


async def test_every_event_is_delivered_and_signed(outbox):
    action = await outbox.register()
    assert await outbox.deliver() == 2
    assert await outbox.deliver() == 0
    events = sorted(outbox.receiver.events, key=lambda event: event["sequence"])
    assert [event["type"] for event in events] == ["action.requested", "policy.allowed"]
    assert events[1]["to_state"] == "AUTHORIZED"
    assert events[0]["action"] == {
        "id": action["id"],
        "name": "payments.refund",
        "operation_key": "k1",
    }
    assert "amount" not in str(events)

    request = outbox.receiver.requests[0]
    timestamp, signature = (
        part.split("=")[1] for part in request.headers["atlas-signature"].split(",")
    )
    signed = f"{timestamp}.".encode() + request.content
    expected = hmac.new(outbox.secret.encode(), signed, hashlib.sha256).hexdigest()
    assert hmac.compare_digest(signature, expected)
    assert {item["status"] for item in await outbox.list()} == {"DELIVERED"}


async def test_event_and_outbox_share_the_transaction(outbox, monkeypatch):
    async def fail(*args, **kwargs):
        raise RuntimeError("crash before commit")

    monkeypatch.setattr("app.modules.audit.repository.enqueue", fail)
    with pytest.raises(RuntimeError):
        await outbox.register()
    [counts] = await outbox.sql(
        "SELECT (SELECT count(*) FROM actions), (SELECT count(*) FROM action_events),"
        " (SELECT count(*) FROM outbox_events)"
    )
    assert tuple(counts) == (0, 0, 0)


@pytest.mark.parametrize(
    ("status", "error", "shown"),
    [
        (500, None, "HTTP 500"),
        (302, None, "HTTP 302"),
        (200, httpx.ConnectError("https://hooks.test/atlas?token=t0p"), "ConnectError"),
    ],
)
async def test_failure_is_retried_later(outbox, status, error, shown):
    await outbox.register()
    outbox.receiver.status, outbox.receiver.error = status, error
    assert await outbox.deliver() == 2
    assert await outbox.deliver() == 0  # not yet due
    for item in await outbox.list():
        assert (item["status"], item["tries"], item["last_error"]) == ("PENDING", 1, shown)
    outbox.receiver.status, outbox.receiver.error = 200, None
    await outbox.sql("UPDATE outbox_events SET next_try_at = now()")
    assert await outbox.deliver() == 2
    ids = [event["id"] for event in outbox.receiver.events]
    assert len(ids) == 4 and len(set(ids)) == 2  # the same ID each time


async def test_exhausted_delivery_is_visible_and_can_be_retried(outbox, new_person):
    await outbox.register()
    await outbox.sql(f"UPDATE outbox_events SET tries = {MAX_TRIES - 1}")
    outbox.receiver.status = 500
    await outbox.deliver()
    failed = await outbox.list(status="FAILED")
    assert len(failed) == 2
    await outbox.sql("UPDATE outbox_events SET next_try_at = now()")
    assert await outbox.deliver() == 0

    path = f"/deliveries/{failed[0]['id']}/retry"
    refused = await outbox.api.post(path, headers=outbox.project["headers"])
    assert refused.status_code == 403
    operator = (await new_person(outbox.project, "operator"))["headers"]
    assert (await outbox.api.post(path, headers=operator)).status_code == 202
    assert (await outbox.api.post(path, headers=operator)).status_code == 404
    outbox.receiver.status = 200
    assert await outbox.deliver() == 1


async def test_competing_workers_do_not_send_twice(outbox):
    for n in range(15):
        await outbox.register(f"k{n}")
    while sum(await asyncio.gather(*(outbox.deliver() for _ in range(4)))):
        pass
    ids = [event["id"] for event in outbox.receiver.events]
    assert len(ids) == len(set(ids)) == 30


async def test_a_crashed_worker_leaves_the_event_for_another(outbox):
    await outbox.register()
    outbox.receiver.error = asyncio.CancelledError()  # stops between sending and saving
    with pytest.raises(asyncio.CancelledError):
        await outbox.deliver()
    outbox.receiver.error = None
    assert await outbox.deliver() == 0  # it may still be running
    await outbox.sql("UPDATE outbox_events SET next_try_at = now()")
    assert await outbox.deliver() == 2


async def test_only_this_projects_active_webhooks(outbox, new_project):
    globex = await new_project("globex")
    await outbox.register(project=globex)
    assert await outbox.deliver() == 0
    await outbox.register()
    await outbox.session.run_sync(
        lambda session: admin.disable_webhook(session, uuid.UUID(outbox.webhook_id))
    )
    await outbox.session.commit()
    assert await outbox.deliver() == 0
    await outbox.register("k2")
    assert len(await outbox.list()) == 2  # nothing new was queued
    assert await outbox.list(headers=globex["headers"]) == []
