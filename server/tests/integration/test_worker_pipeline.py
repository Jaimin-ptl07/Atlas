"""Full lifecycle through process_one with a FAKE handler — no Azure here."""

from datetime import UTC, datetime, timedelta

from app.legacy.documents.models.document import DocumentStatus
from app.legacy.documents.models.job import JobStatus
from app.legacy.documents.services.document import DocumentService
from app.legacy.documents.services.job import JobService
from app.legacy.documents.worker.pipeline import (
    HandlerResult,
    NonRetryableError,
    WorkerDeps,
    process_one,
    run_sweep_once,
)
from tests.doubles import FakeQueue


class _session_ctx:
    """process_one opens its own session per job; tests reuse the fixture session."""

    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *exc):
        return False


async def _seed(db_session):
    doc = await DocumentService(db_session)._create_processing_document(
        title="t", source="upload", file_name="t.pdf", mime_type="application/pdf",
        size_bytes=10, storage_path="t.pdf",
    )
    job, _ = await JobService(db_session).create_internal(
        "ocr_document", payload={"document_id": doc.id, "storage_path": "t.pdf"}
    )
    await db_session.refresh(doc)
    return doc, job


def _deps(db_session, handler):
    return WorkerDeps(
        session_factory=lambda: _session_ctx(db_session),
        queue=FakeQueue(),
        handlers={"ocr_document": handler},
    )


async def test_happy_path_completes(db_session):
    doc, job = await _seed(db_session)

    async def handler(job):
        return HandlerResult(result={"pages": 3}, document_content="extracted words")

    assert await process_one(_deps(db_session, handler), job.id) == "completed"
    await db_session.refresh(job)
    await db_session.refresh(doc)
    assert job.status is JobStatus.COMPLETED
    assert job.result == {"pages": 3}
    assert doc.status is DocumentStatus.READY
    assert doc.content == "extracted words"


async def test_retryable_error_requeues(db_session):
    doc, job = await _seed(db_session)

    async def handler(job):
        raise RuntimeError("azure 503")

    assert await process_one(_deps(db_session, handler), job.id) == "requeued"
    await db_session.refresh(job)
    assert job.status is JobStatus.QUEUED
    assert job.attempts == 1
    await db_session.refresh(doc)
    assert doc.status is DocumentStatus.PROCESSING


async def test_non_retryable_error_fails_immediately(db_session):
    doc, job = await _seed(db_session)

    async def handler(job):
        raise NonRetryableError("encrypted pdf")

    assert await process_one(_deps(db_session, handler), job.id) == "failed"
    await db_session.refresh(job)
    await db_session.refresh(doc)
    assert job.status is JobStatus.FAILED
    assert job.error == "encrypted pdf"
    assert doc.status is DocumentStatus.FAILED


async def test_retry_exhaustion_fails(db_session):
    doc, job = await _seed(db_session)

    async def handler(job):
        raise RuntimeError("always down")

    deps = _deps(db_session, handler)
    for _ in range(3):
        assert await process_one(deps, job.id) in ("requeued", "failed")
        # make it immediately due again (skip the 30s delay)
        from sqlalchemy import update

        from app.legacy.documents.models.job import Job

        await db_session.execute(
            update(Job)
            .where(Job.id == job.id)
            .values(available_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        await db_session.commit()
    await db_session.refresh(job)
    assert job.status is JobStatus.FAILED
    assert job.attempts == 3
    await db_session.refresh(doc)
    assert doc.status is DocumentStatus.FAILED


async def test_duplicate_wake_up_is_harmless(db_session):
    _doc, job = await _seed(db_session)

    async def handler(job):
        return HandlerResult(result={})

    deps = _deps(db_session, handler)
    assert await process_one(deps, job.id) == "completed"
    assert await process_one(deps, job.id) == "not_claimed"


async def test_unknown_job_type_fails(db_session):
    job, _ = await JobService(db_session).create_internal("ocr_document")
    deps = WorkerDeps(session_factory=lambda: _session_ctx(db_session), queue=FakeQueue(), handlers={})
    assert await process_one(deps, job.id) == "failed"


async def test_sweeper_reclaims_expired_lease_and_pushes_due(db_session):
    _doc, job = await _seed(db_session)
    await JobService(db_session).claim(job.id)  # now running
    job.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)  # worker died
    await db_session.commit()

    queue = FakeQueue()
    deps = WorkerDeps(session_factory=lambda: _session_ctx(db_session), queue=queue, handlers={})
    pushed = await run_sweep_once(deps)
    assert pushed >= 1
    assert str(job.id) in queue.items
    await db_session.refresh(job)
    assert job.status is JobStatus.QUEUED
