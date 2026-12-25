import logging
import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.legacy.documents.models.document import Document, DocumentStatus
from app.legacy.documents.models.job import Job, JobStatus
from app.legacy.documents.repositories.job import JobRepository
from app.shared.config import get_settings

logger = logging.getLogger(__name__)

UNIQUE_VIOLATION = "23505"

KNOWN_JOB_TYPES: frozenset[str] = frozenset({"ocr_document"})


class UnknownJobTypeError(ValueError):
    """No handler exists for this job_type — refuse at creation, not at consume."""


def _sqlstate(error: IntegrityError) -> str:
    orig = getattr(error, "orig", None)
    return getattr(orig, "sqlstate", "") or ""


class JobService:
    """Application-level operations on jobs.

    Owns the transaction boundary. Creation is deliberately tiny: one
    INSERT inside a short transaction, commit, refresh, release the
    connection — the request never waits on processing work.

    Idempotency: a retried create with the same Idempotency-Key hits the
    unique index (the loser's INSERT blocks until the winner commits,
    then fails 23505), rolls back, and returns the winner's job.

    Creation is internal (ADR-0004): jobs are born inside document
    upload, never via the API.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = JobRepository(session)

    async def create_internal(
        self,
        job_type: str,
        payload: dict | None = None,
        idempotency_key: str | None = None,
    ) -> tuple[Job, bool]:
        """Create (or idempotently replay) a Job. Returns (job, created)."""
        if job_type not in KNOWN_JOB_TYPES:
            raise UnknownJobTypeError(job_type)
        job = Job(job_type=job_type, payload=payload, idempotency_key=idempotency_key)
        try:
            await self._repository.add(job)
            await self._session.commit()  # transaction boundary
        except IntegrityError as exc:
            if idempotency_key is None or _sqlstate(exc) != UNIQUE_VIOLATION:
                raise  # a different integrity problem — not ours to absorb
            await self._session.rollback()  # clear the failed transaction
            existing = await self._repository.get_by_idempotency_key(idempotency_key)
            if existing is None:  # pragma: no cover - defensive
                raise
            return existing, False
        await self._session.refresh(job)  # reload server-generated columns
        return job, True

    async def get_job(self, job_id: object) -> Job | None:
        return await self._repository.get_by_id(job_id)

    async def get_by_idempotency_key(self, key: str) -> Job | None:
        return await self._repository.get_by_idempotency_key(key)

    async def claim(self, job_id: object) -> Job | None:
        job = await self._repository.claim(job_id, get_settings().job_lease_seconds)
        if job is not None:
            await self._session.commit()
        return job

    async def _lost_claim(self, job: Job) -> Job:
        """A zombie write lost its claim: discard, resync, touch nothing."""
        logger.info("job %s: claim lost before outcome — write discarded", job.id)
        await self._session.rollback()
        await self._session.refresh(job)
        return job

    async def record_success(
        self,
        job: Job,
        *,
        result: dict,
        document_status: DocumentStatus | None = None,
        document_content: str | None = None,
    ) -> Job:
        """Job completed AND document outcome — one transaction (the invariant).

        Only a live claim holder may write: if the lease lapsed and another
        worker already moved the job on, this outcome is discarded.
        """
        updated = await self._repository.finish(
            job.id, values={"status": JobStatus.COMPLETED, "result": result, "error": None}
        )
        if updated is None:
            return await self._lost_claim(job)
        await self._apply_document(job, status=document_status, content=document_content)
        await self._session.commit()
        await self._session.refresh(job)
        return job

    async def record_failure(self, job: Job, *, error: str, retryable: bool) -> Job:
        """Retryable + attempts left → queued after delay; else terminal failed."""
        terminal = (not retryable) or job.attempts >= job.max_attempts
        if not terminal:
            updated = await self._repository.retry(
                job.id, get_settings().job_retry_delay_seconds
            )
            if updated is None:
                return await self._lost_claim(job)
            await self._session.commit()
            await self._session.refresh(job)
            return job
        updated = await self._repository.finish(
            job.id, values={"status": JobStatus.FAILED, "error": error[:2000]}
        )
        if updated is None:
            return await self._lost_claim(job)
        await self._apply_document(job, status=DocumentStatus.FAILED)
        await self._session.commit()
        await self._session.refresh(job)
        return job

    async def reclaim_expired(self) -> int:
        requeued = await self._repository.reclaim_expired_leases()
        doomed = await self._repository.fail_expired_exhausted()
        for job in doomed:
            await self._apply_document(job, status=DocumentStatus.FAILED)
        if doomed:
            logger.warning("%s exhausted job(s) terminally failed by reclaim", len(doomed))
        await self._session.commit()
        return requeued

    async def due_job_ids(self, limit: int = 100) -> list[uuid.UUID]:
        return await self._repository.due_job_ids(limit)

    async def _apply_document(
        self, job: Job, *, status: DocumentStatus | None, content: str | None = None
    ) -> None:
        document_id = (job.payload or {}).get("document_id")
        if status is None or document_id is None:
            return
        document = await self._session.get(Document, document_id)
        if document is not None:
            document.status = status
            if content is not None:
                document.content = content
