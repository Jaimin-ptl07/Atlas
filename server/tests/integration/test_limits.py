"""What production adds around the API: limits, passwords, logs, and metrics."""

import json
import logging
import re
import uuid

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import admin
from app.main import create_app
from app.shared.auth.throttle import MAX_FAILURES, delete_old_records
from app.shared.config import Settings
from app.shared.database.session import get_db
from app.shared.observability.logging import JsonFormatter


def code(response):
    return response.status_code, response.json()["error"]["code"]


@pytest.fixture
async def production(pg_engine, db_session, monkeypatch, fresh_settings):
    """The application as production configures it."""
    monkeypatch.setenv("ATLAS_ENVIRONMENT", "production")
    monkeypatch.setenv("ATLAS_DATABASE_URL", "postgresql+psycopg_async://unused/unused")
    monkeypatch.setenv("ATLAS_METRICS_ENABLED", "true")
    monkeypatch.setenv("ATLAS_EXPERIMENTS_ENABLED", "false")  # a developer's .env may set it
    monkeypatch.setenv("ATLAS_REQUESTS_PER_SECOND", "5")
    monkeypatch.setenv("ATLAS_MAX_REQUEST_BYTES", "2000")
    monkeypatch.setattr("app.api.metrics.get_async_engine", lambda: pg_engine)
    app = create_app()
    factory = async_sessionmaker(bind=pg_engine, expire_on_commit=False)

    async def _get_db():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = _get_db
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_every_endpoint_asks_who_is_calling(production):
    """Also covers endpoints that somebody adds later."""
    paths = (await production.get("/openapi.json")).json()["paths"]
    assert not any(path.startswith(("/documents", "/jobs", "/experiment")) for path in paths)
    checked = 0
    for path, methods in paths.items():
        for method in methods:
            if path in ("/health", "/ready") or (path, method) == ("/api/v1/sessions", "post"):
                continue
            url = re.sub(r"\{\w+\}", str(uuid.uuid4()), path)
            response = await production.request(method, url, json={})
            assert code(response) == (401, "UNAUTHENTICATED"), f"{method} {path}"
            checked += 1
    assert checked > 25


async def test_large_requests_are_refused(production, new_project):
    headers = (await new_project())["headers"]
    declared = await production.post("/api/v1/actions", content=b" " * 2001, headers=headers)

    async def chunks():
        for _ in range(30):
            yield b" " * 100

    streamed = await production.post("/api/v1/actions", content=chunks(), headers=headers)
    for response in (declared, streamed):
        assert code(response) == (413, "CONTENT_TOO_LARGE")


async def test_rate_limit_is_per_credential(production, new_project):
    mine = (await new_project())["headers"]
    theirs = (await new_project("globex"))["headers"]
    answers = [await production.get("/api/v1/agents", headers=mine) for _ in range(20)]
    limited = [answer for answer in answers if answer.status_code == 429]
    assert 0 < len(limited) <= 10
    assert code(limited[0]) == (429, "RATE_LIMITED")
    assert limited[0].headers["retry-after"] == "1"
    assert (await production.get("/api/v1/agents", headers=theirs)).status_code == 200
    # Knowing the public part of a key is not enough to use up its allowance.
    assert (await production.get("/health")).status_code == 200


async def test_password_guessing_is_slowed_down(api, new_project, new_person, db_session):
    person = await new_person(await new_project(), "developer")
    for email in (person["email"], "nobody@acme.test"):
        wrong = {"email": email.upper(), "password": "guess"}
        for _ in range(MAX_FAILURES):
            assert code(await api.post("/sessions", json=wrong)) == (401, "INVALID_CREDENTIALS")
        assert code(await api.post("/sessions", json=wrong)) == (429, "TOO_MANY_FAILURES")
    right = {"email": person["email"], "password": person["password"]}
    assert (await api.post("/sessions", json=right)).status_code == 429
    stored = (await db_session.execute(text("SELECT f::text FROM sign_in_failures f"))).all()
    assert "acme" not in str(stored)
    await db_session.execute(
        text("UPDATE sign_in_failures SET created_at = created_at - interval '15 min'")
    )
    await db_session.commit()
    assert (await api.post("/sessions", json=right)).status_code == 201
    left = "SELECT count(*) FROM sign_in_failures"
    assert await db_session.scalar(text(left)) == MAX_FAILURES  # only the unknown email's


async def test_changing_a_password_ends_other_sessions(api, new_project, new_person):
    person = await new_person(await new_project(), "developer")
    old = {"email": person["email"], "password": person["password"]}
    other = {"Authorization": f"Bearer {(await api.post('/sessions', json=old)).json()['token']}"}

    async def change(current, new):
        body = {"current_password": current, "new_password": new}
        return await api.post("/me/password", json=body, headers=person["headers"])

    assert code(await change("wrong", "correct horse battery")) == (403, "INVALID_CREDENTIALS")
    assert (await change(person["password"], "too short")).status_code == 422
    assert (await change(person["password"], "correct horse battery")).status_code == 204
    assert (await api.get("/me", headers=person["headers"])).status_code == 200
    assert (await api.get("/me", headers=other)).status_code == 401
    assert (await api.post("/sessions", json=old)).status_code == 401
    new = old | {"password": "correct horse battery"}
    assert (await api.post("/sessions", json=new)).status_code == 201


async def test_admin_can_reset_disable_and_remove(api, new_project, new_person, db_session):
    project = await new_project()
    person = await new_person(project, "operator")
    user_id, project_id = uuid.UUID(person["user_id"]), uuid.UUID(project["project_id"])

    async def run(function, *arguments):
        result = await db_session.run_sync(function, *arguments)
        await db_session.commit()
        return result

    password = await run(admin.reset_password, user_id)
    assert (await api.get("/me", headers=person["headers"])).status_code == 401
    session = await api.post("/sessions", json={"email": person["email"], "password": password})
    headers = {"Authorization": f"Bearer {session.json()['token']}"}
    await run(admin.remove_role, project_id, user_id)
    assert (await api.get("/actions", headers=headers)).status_code == 403
    await run(admin.disable_user, user_id)
    assert (await api.get("/me", headers=headers)).status_code == 401


async def test_old_sign_in_records_are_deleted(pg_engine, new_project, new_person, db_session):
    await new_person(await new_project(), "developer")
    sessions = async_sessionmaker(bind=pg_engine)
    assert await delete_old_records(sessions) == 0
    await db_session.execute(text("UPDATE user_sessions SET expires_at = now() - interval '2 d'"))
    await db_session.commit()
    assert await delete_old_records(sessions) == 1


async def test_metrics(production, new_project, db_session):
    project = await new_project()
    body = {
        "name": "payments.refund",
        "operation_key": "k1",
        "agent": "refund-bot",
        "resource": {"type": "invoice", "id": "INV-104"},
        "input": {"amount": 100},
    }
    action = await production.post("/api/v1/actions", json=body, headers=project["headers"])
    path = f"/api/v1/actions/{action.json()['id']}"
    claim = {"claim_request_id": str(uuid.uuid4())}
    await production.post(f"{path}/claims", json=claim, headers=project["headers"])
    await db_session.execute(
        text("UPDATE action_attempts SET lease_expires_at = now() - interval '90 s'")
    )
    await db_session.commit()
    metrics = (await production.get("/metrics")).text
    assert 'atlas_open_actions{state="EXECUTING"} 1.0' in metrics
    assert float(re.search(r"^atlas_lease_overdue_seconds (\S+)", metrics, re.MULTILINE)[1]) >= 90
    assert "atlas_lookup_overdue_seconds 0.0" in metrics
    assert 'route="/api/v1/actions/{action_id}/claims",status="201"' in metrics
    assert action.json()["id"] not in metrics
    assert "acme" not in metrics


async def test_access_log_has_no_addresses_or_credentials(production, new_project, caplog):
    headers = (await new_project())["headers"] | {
        "X-Request-ID": "r1",
        "traceparent": f"00-{'a' * 32}-{'b' * 16}-01",
    }
    with caplog.at_level(logging.INFO, "app.access"):
        await production.get("/api/v1/actions?search=case:1042", headers=headers)
    [record] = [record for record in caplog.records if record.name == "app.access"]
    line = JsonFormatter().format(record)
    entry = json.loads(line)
    assert (entry["route"], entry["status"], entry["trace_id"]) == ("/api/v1/actions", 200, "a" * 32)
    assert "1042" not in line
    assert headers["Authorization"].split("_")[-1] not in line


def test_secrets_can_come_from_files(tmp_path, monkeypatch):
    monkeypatch.delenv("ATLAS_DATABASE_URL", raising=False)
    (tmp_path / "atlas_database_url").write_text("postgresql+psycopg_async://a:b@db/atlas\n")
    settings = Settings(_env_file=None, _secrets_dir=tmp_path, environment="production")
    assert settings.database_url == "postgresql+psycopg_async://a:b@db/atlas"
