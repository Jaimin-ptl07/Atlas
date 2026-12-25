"""State-machine transitions on real Postgres — the heart of durability."""

from datetime import UTC, datetime, timedelta

import pytest

from app.legacy.documents.models.document import Document, DocumentStatus
from app.legacy.documents.models.job import Job, JobStatus
from app.legacy.documents.services.document import DocumentService
from app.legacy.documents.services.job import JobService


@pytest.fixture
async def doc_and_job(db_session):
    """A processing document paired with its queued OCR job."""
    doc = await DocumentService(db_session)._create_processing_document(
        title="t", source="upload", file_name="t.pdf", mime_type="application/pdf",
        size_bytes=10, storage_path="x.pdf",
    )
    job, _ = await JobService(db_session).create_internal(
        "ocr_document", payload={"document_id": doc.id, "storage_path": "x.pdf"}
    )
    await db_session.refresh(doc)
    return doc, job


async def test_claim_transitions_to_running_with_lease(db_session, doc_and_job):
    _doc, job = doc_and_job
    claimed = await JobService(db_session).claim(job.id)
    assert claimed is not None
    assert claimed.status is JobStatus.RUNNING
    assert claimed.attempts == 1
    assert claimed.lease_expires_at is not None


async def test_second_claim_of_same_job_returns_none(db_session, doc_and_job):
    _doc, job = doc_and_job
    assert await JobService(db_session).claim(job.id) is not None
    assert await JobService(db_session).claim(job.id) is None


async def test_record_success_completes_job_and_document(db_session, doc_and_job):
    doc, job = doc_and_job
    service = JobService(db_session)
    await service.claim(job.id)
    await service.record_success(
        job, result={"pages": 2}, document_status=DocumentStatus.READY, document_content="ocr text"
    )
    await db_session.refresh(job)
    await db_session.refresh(doc)
    assert job.status is JobStatus.COMPLETED
    assert job.result == {"pages": 2}
    assert doc.status is DocumentStatus.READY
    assert doc.content == "ocr text"


async def test_retryable_failure_requeues_with_delay(db_session, doc_and_job):
    doc, job = doc_and_job
    service = JobService(db_session)
    await service.claim(job.id)
    updated = await service.record_failure(job, error="azure 500", retryable=True)
    assert updated.status is JobStatus.QUEUED
    assert updated.available_at > datetime.now(UTC)
    await db_session.refresh(doc)
    assert doc.status is DocumentStatus.PROCESSING  # not terminal yet


async def test_attempts_exhaustion_fails_job_and_document(db_session, doc_and_job):
    doc, job = doc_and_job
    service = JobService(db_session)
    for _ in range(3):  # max_attempts
        assert await service.claim(job.id) is not None
        job = await service.record_failure(job, error="azure 500", retryable=True)
        if job.status is JobStatus.QUEUED:
            # Fast-forward past the 30s retry delay so the next claim is due.
            from sqlalchemy import update

            from app.legacy.documents.models.job import Job

            await db_session.execute(
                update(Job)
                .where(Job.id == job.id)
                .values(available_at=datetime.now(UTC) - timedelta(seconds=1))
            )
            await db_session.commit()
    assert job.status is JobStatus.FAILED
    assert job.error == "azure 500"
    assert job.attempts == 3
    await db_session.refresh(doc)
    assert doc.status is DocumentStatus.FAILED


async def test_non_retryable_failure_is_immediately_terminal(db_session, doc_and_job):
    doc, job = doc_and_job
    service = JobService(db_session)
    await service.claim(job.id)
    job = await service.record_failure(job, error="corrupt pdf", retryable=False)
    assert job.status is JobStatus.FAILED
    await db_session.refresh(doc)
    assert doc.status is DocumentStatus.FAILED


async def test_reclaim_expired_lease_requeues(db_session, doc_and_job):
    _doc, job = doc_and_job
    service = JobService(db_session)
    await service.claim(job.id)
    # Simulate worker death: backdate the lease beyond the lease window.
    job.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await db_session.commit()
    assert await service.reclaim_expired() == 1
    await db_session.refresh(job)
    assert job.status is JobStatus.QUEUED
    assert job.lease_expires_at is None


async def test_due_job_ids_lists_only_due_queued(db_session, doc_and_job):
    _doc, job = doc_and_job
    service = JobService(db_session)
    assert job.id in await service.due_job_ids()


async def test_zombie_success_cannot_overwrite_completed(db_session, pg_engine, doc_and_job):
    """Two workers on one job (expired lease): the loser's late success is a no-op."""
    doc, job = doc_and_job
    service = JobService(db_session)
    await service.claim(job.id)  # this session's worker instance goes zombie-slow

    # A SECOND worker (fresh session) completes the job and flips the document.
    from sqlalchemy import update
    from sqlalchemy.ext.asyncio import async_sessionmaker

    factory = async_sessionmaker(bind=pg_engine, expire_on_commit=False)
    async with factory() as other:
        await other.execute(
            update(Job)
            .where(Job.id == job.id)
            .values(status=JobStatus.COMPLETED, result={"pages": 9})
        )
        await other.execute(
            update(Document)
            .where(Document.id == doc.id)
            .values(status=DocumentStatus.READY, content="winner text")
        )
        await other.commit()

    # The zombie finishes last and tries to record ITS success.
    await service.record_success(
        job, result={"pages": 1}, document_status=DocumentStatus.READY, document_content="zombie"
    )
    await db_session.refresh(job)
    await db_session.refresh(doc)
    assert job.status is JobStatus.COMPLETED
    assert job.result == {"pages": 9}  # winner's result stands
    assert doc.content == "winner text"  # zombie never touched the document


async def test_zombie_retry_cannot_resurrect_completed(db_session, pg_engine, doc_and_job):
    _, job = doc_and_job
    service = JobService(db_session)
    await service.claim(job.id)

    from sqlalchemy import update
    from sqlalchemy.ext.asyncio import async_sessionmaker

    factory = async_sessionmaker(bind=pg_engine, expire_on_commit=False)
    async with factory() as other:
        await other.execute(
            update(Job).where(Job.id == job.id).values(status=JobStatus.COMPLETED)
        )
        await other.commit()

    updated = await service.record_failure(job, error="zombie's error", retryable=True)
    await db_session.refresh(updated)
    assert updated.status is JobStatus.COMPLETED  # not requeued by the loser


async def test_reclaim_terminally_fails_exhausted_jobs(db_session, doc_and_job):
    """A job that keeps killing the worker must still reach a terminal state."""
    doc, job = doc_and_job
    service = JobService(db_session)
    await service.claim(job.id)  # attempts -> 1
    from sqlalchemy import update

    from app.legacy.documents.models.job import Job

    # Worker died twice more at the Azure call: attempts exhausted, lease lapsed.
    await db_session.execute(
        update(Job)
        .where(Job.id == job.id)
        .values(
            attempts=3,
            lease_expires_at=datetime.now(UTC) - timedelta(seconds=1),
        )
    )
    await db_session.commit()

    assert await service.reclaim_expired() == 0  # NOT requeued
    await db_session.refresh(job)
    await db_session.refresh(doc)
    assert job.status is JobStatus.FAILED
    assert doc.status is DocumentStatus.FAILED
