"""GET /jobs/{id} is the observability surface; creation is internal (ADR-0004)."""

import pytest

from app.legacy.documents.models.job import JobStatus
from app.legacy.documents.services.job import UnknownJobTypeError


@pytest.fixture
async def seeded_job(db_session):
    from app.legacy.documents.services.job import JobService

    service = JobService(db_session)
    job, _created = await service.create_internal(
        "ocr_document", payload={"document_id": 1, "storage_path": "x.pdf"}
    )
    return job


async def test_get_job_returns_pipeline_fields(client, seeded_job):
    resp = await client.get(f"/jobs/{seeded_job.id}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == JobStatus.QUEUED.value
    assert body["attempts"] == 0
    assert body["max_attempts"] == 3
    assert body["error"] is None
    assert body["result"] is None


async def test_get_missing_job_404(client):
    import uuid

    resp = await client.get(f"/jobs/{uuid.uuid4()}")
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Job not found"


async def test_post_jobs_is_gone(client):
    # 404, not 405: the collection route is deleted entirely — only
    # GET /jobs/{id} exists, so no path shape matches POST /jobs.
    resp = await client.post("/jobs", json={"job_type": "ocr_document"})
    assert resp.status_code == 404


async def test_unknown_job_type_rejected(db_session):
    from app.legacy.documents.services.job import JobService

    with pytest.raises(UnknownJobTypeError):
        await JobService(db_session).create_internal("make_coffee")


async def test_status_check_constraint_rejects_invalid_value(db_session):
    """The DB itself enforces status validity — the reason for native_enum=False."""
    from sqlalchemy.exc import DBAPIError

    from app.legacy.documents.models.job import Job

    db_session.add(Job(job_type="t", status="bogus"))  # type: ignore[arg-type]
    with pytest.raises(DBAPIError):
        await db_session.flush()
    await db_session.rollback()


async def test_concurrent_same_key_creates_exactly_one_job(pg_engine, db_session):
    """The race that matters: two simultaneous creates, one job.

    Ported from the M3 POST /jobs race test — the unique-index contention
    lives in create_internal now, so the race is proven at the service
    seam with two production-like sessions.
    """
    import asyncio

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.legacy.documents.services.job import JobService

    factory = async_sessionmaker(bind=pg_engine, expire_on_commit=False)

    async def _create() -> tuple:
        async with factory() as session:
            return await JobService(session).create_internal(
                "ocr_document", idempotency_key="race-1"
            )

    (job_a, created_a), (job_b, created_b) = await asyncio.gather(_create(), _create())

    assert sorted([created_a, created_b]) == [False, True]  # one winner, one replay
    assert job_a.id == job_b.id

    count = (await db_session.execute(text("SELECT count(*) FROM jobs"))).scalar_one()
    assert count == 1
