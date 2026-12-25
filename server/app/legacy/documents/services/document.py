import logging
import uuid
from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.legacy.documents.models.document import Document, DocumentStatus
from app.legacy.documents.models.job import Job
from app.legacy.documents.queueing.redis_queue import JobQueue
from app.legacy.documents.repositories.document import DocumentRepository
from app.legacy.documents.schemas.document import DocumentUpdate
from app.legacy.documents.services.job import JobService
from app.legacy.documents.storage.s3 import ObjectStorage
from app.shared.config import get_settings

logger = logging.getLogger(__name__)

PDF_MAGIC = b"%PDF-"


class InvalidFileTypeError(Exception):
    """Bytes are not a PDF — rejected before any write."""


class FileTooLargeError(Exception):
    """Upload exceeds ATLAS_UPLOAD_MAX_BYTES — rejected before any write."""


class DocumentService:
    """Application-level operations on documents.

    Owns the transaction boundary: commit on success; on failure the
    session dependency (get_db) rolls back and the error propagates.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = DocumentRepository(session)

    async def _create_processing_document(
        self,
        *,
        title: str,
        source: str,
        file_name: str,
        mime_type: str | None,
        size_bytes: int | None,
        storage_path: str,
    ) -> Document:
        """Row for an uploaded PDF — NO commit; callers compose a larger txn."""
        document = Document(
            title=title,
            source=source,
            content="",  # OCR fills this
            status=DocumentStatus.PROCESSING,
            file_name=file_name,
            mime_type=mime_type,
            size_bytes=size_bytes,
            storage_path=storage_path,
        )
        await self._repository.add(document)
        return document

    async def get_document(self, document_id: int) -> Document | None:
        return await self._repository.get_by_id(document_id)

    async def ingest_upload(
        self,
        *,
        file_bytes: bytes,
        file_name: str,
        content_type: str | None,
        title: str | None,
        source: str | None,
        idempotency_key: str | None,
        storage: ObjectStorage,
        queue: JobQueue,
    ) -> tuple[Document, Job, bool]:
        """Upload → object + Document(processing) + Job(queued), one txn.

        The Redis push happens AFTER commit and is best-effort: the
        sweeper re-pushes due jobs, so a Redis outage costs latency,
        not durability (ADR-0001).
        """
        settings = get_settings()
        if not file_bytes.startswith(PDF_MAGIC):
            raise InvalidFileTypeError(file_name)
        if len(file_bytes) > settings.upload_max_bytes:
            raise FileTooLargeError(len(file_bytes))

        # Replay pre-check BEFORE the object PUT: a retried upload must not
        # write a fresh orphan object for a key that already exists. The
        # concurrent-first-upload race still falls through to the unique
        # index below — that path's orphan is the accepted crash-window cost.
        if idempotency_key is not None:
            existing = await JobService(self._session).get_by_idempotency_key(idempotency_key)
            if existing is not None:
                replayed = await self._repository.get_by_id(
                    (existing.payload or {}).get("document_id")
                )
                return replayed, existing, False

        key = f"{uuid.uuid4()}.pdf"
        await storage.put(key, file_bytes, content_type or "application/pdf")

        document = await self._create_processing_document(
            title=(title or file_name.rsplit(".", 1)[0] or file_name)[:512],
            source=(source or "upload")[:255],
            file_name=file_name[:255],
            mime_type=content_type,
            size_bytes=len(file_bytes),
            storage_path=key,
        )
        job, created = await JobService(self._session).create_internal(
            "ocr_document",
            payload={"document_id": document.id, "storage_path": key},
            idempotency_key=idempotency_key,
        )
        if created:
            try:
                await queue.push(str(job.id))
            except Exception:  # noqa: BLE001 - best-effort: the sweeper delivers
                logger.warning("queue push failed for job %s; sweeper will deliver", job.id)
            return document, job, True
        # Idempotent replay: fetch the ORIGINAL document via job payload.
        replayed = await self._repository.get_by_id((job.payload or {}).get("document_id"))
        return replayed, job, False

    async def list_documents(self, limit: int = 100, offset: int = 0) -> Sequence[Document]:
        return await self._repository.list(limit=limit, offset=offset)

    async def update_document(self, document_id: int, data: DocumentUpdate) -> Document | None:
        document = await self._repository.get_by_id(document_id)
        if document is None:
            return None

        for field, value in data.model_dump(exclude_unset=True).items():
            setattr(document, field, value)

        await self._repository.flush()
        await self._session.commit()  # transaction boundary
        await self._session.refresh(document)
        return document
