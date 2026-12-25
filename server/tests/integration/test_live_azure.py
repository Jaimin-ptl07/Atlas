"""One real PDF through real Azure. Opt-in: ATLAS_LIVE_AZURE=1 and a real
invoice PDF at server/tests/fixtures/live_sample.pdf (never committed)."""

import os
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.live_azure,
    pytest.mark.skipif(os.environ.get("ATLAS_LIVE_AZURE") != "1", reason="set ATLAS_LIVE_AZURE=1"),
    pytest.mark.skipif(
        not Path(__file__).parents[1].joinpath("fixtures/live_sample.pdf").exists(),
        reason="place a real PDF at tests/fixtures/live_sample.pdf",
    ),
]


class _NoopQueue:
    async def push(self, job_id): ...

    async def clear(self): ...

    async def close(self): ...


class _Factory:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *exc):
        return False


async def test_live_ocr_end_to_end(db_session):
    from app.legacy.documents.services.document import DocumentService
    from app.legacy.documents.storage.s3 import get_object_storage
    from app.legacy.documents.worker.handlers import default_handlers
    from app.legacy.documents.worker.pipeline import WorkerDeps, process_one
    from app.shared.config import get_settings

    get_object_storage.cache_clear()
    storage = get_object_storage()
    await storage.ensure_bucket()
    pdf = Path(__file__).parents[1].joinpath("fixtures/live_sample.pdf").read_bytes()

    doc, job, created = await DocumentService(db_session).ingest_upload(
        file_bytes=pdf, file_name="live_sample.pdf", content_type="application/pdf",
        title="live", source=None, idempotency_key=None,
        storage=storage, queue=_NoopQueue(),
    )
    assert created

    deps = WorkerDeps(
        session_factory=lambda: _Factory(db_session),
        queue=_NoopQueue(),
        handlers=default_handlers(storage, get_settings()),
    )
    outcome = await process_one(deps, job.id)
    await db_session.refresh(job)
    await db_session.refresh(doc)
    assert outcome == "completed", f"job error: {job.error}"
    assert doc.status.value == "ready"
    assert len(doc.content) > 0
    assert job.result["pages"] >= 1
