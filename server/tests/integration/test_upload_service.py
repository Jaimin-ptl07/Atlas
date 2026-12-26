import pytest
from sqlalchemy import func, select

from app.legacy.documents.services.document import (
    DocumentService,
    FileTooLargeError,
    InvalidFileTypeError,
)
from tests.doubles import FakeQueue, InMemoryStorage

PDF_BYTES = b"%PDF-1.4\n%% Atlas test pdf\n"


async def _ingest(db_session, *, key=None, data=PDF_BYTES, name="inv.pdf", fail_push=False):
    storage, queue = InMemoryStorage(), FakeQueue()
    queue.fail_on_push = fail_push
    doc, job, created = await DocumentService(db_session).ingest_upload(
        file_bytes=data, file_name=name, content_type="application/pdf",
        title=None, source=None, idempotency_key=key, storage=storage, queue=queue,
    )
    return doc, job, created, storage, queue


async def test_ingest_creates_processing_doc_and_queued_job(db_session):
    doc, job, created, storage, queue = await _ingest(db_session)
    assert created is True
    assert doc.status.value == "processing"
    assert doc.content == ""
    assert doc.title == "inv"  # filename minus extension
    assert doc.source == "upload"
    assert doc.storage_path and doc.storage_path.endswith(".pdf")
    assert storage.objects[doc.storage_path][0] == PDF_BYTES
    assert job.job_type == "ocr_document"
    assert job.payload["document_id"] == doc.id
    assert job.status.value == "queued"
    assert queue.items == [str(job.id)]


async def test_idempotent_replay_returns_original_pair(db_session):
    doc1, job1, created1, storage1, _ = await _ingest(db_session, key="k-1")
    doc2, job2, created2, storage2, _ = await _ingest(db_session, key="k-1", data=b"%PDF-1.4 other file")
    assert created1 is True
    assert created2 is False
    assert doc2.id == doc1.id
    assert job2.id == job1.id
    # The replay must not have written a second (orphan) object.
    assert len(storage1.objects) == 1
    assert len(storage2.objects) == 0


async def test_replay_with_different_file_creates_no_second_rows(db_session):
    from app.legacy.documents.models.document import Document
    from app.legacy.documents.models.job import Job

    await _ingest(db_session, key="k-2")
    await _ingest(db_session, key="k-2", data=b"%PDF-1.4 evil twin", name="twin.pdf")
    assert await db_session.scalar(select(func.count()).select_from(Document)) == 1
    assert await db_session.scalar(select(func.count()).select_from(Job)) == 1


async def test_rejects_non_pdf_bytes(db_session):
    with pytest.raises(InvalidFileTypeError):
        await _ingest(db_session, data=b"<html>not a pdf</html>", name="fake.pdf")


async def test_rejects_oversize(db_session, monkeypatch):
    from app.shared.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setenv("ATLAS_UPLOAD_MAX_BYTES", "10")
    try:
        with pytest.raises(FileTooLargeError):
            await _ingest(db_session)
    finally:
        get_settings.cache_clear()


async def test_redis_outage_does_not_break_upload(db_session):
    _, _, created, _, queue = await _ingest(db_session, fail_push=True)
    assert created is True  # 202-path semantics: sweeper will deliver
    assert queue.items == []
