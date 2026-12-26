"""Worker pipeline: claim → dispatch → record. Transport-fed, Postgres-true."""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from uuid import UUID

from app.legacy.documents.models.document import DocumentStatus
from app.legacy.documents.models.job import Job
from app.legacy.documents.queueing.redis_queue import JobQueue
from app.legacy.documents.services.job import JobService

logger = logging.getLogger(__name__)


@dataclass
class HandlerResult:
    """A handler's outcome: Job result payload + optional document text."""

    result: dict
    document_content: str | None = None


Handler = Callable[[Job], Awaitable[HandlerResult]]


class NonRetryableError(Exception):
    """The job can never succeed — skip retries, go terminal."""


@dataclass
class WorkerDeps:
    # Anything returning an async-context-manager session (async_sessionmaker
    # in production; tests wrap a shared fixture session).
    session_factory: Callable[..., object]
    queue: JobQueue
    handlers: dict[str, Handler] = field(default_factory=dict)


async def process_one(deps: WorkerDeps, job_id: UUID) -> str:
    """Run a single job end-to-end. Returns its terminal disposition."""
    async with deps.session_factory() as session:
        service = JobService(session)
        job = await service.claim(job_id)
        if job is None:
            return "not_claimed"  # duplicate wake-up or someone else won

        handler = deps.handlers.get(job.job_type)
        if handler is None:  # pragma: no cover - whitelist blocks this at create
            job = await service.record_failure(job, error=f"no handler: {job.job_type}", retryable=False)
            return "failed"
        try:
            outcome = await handler(job)
        except NonRetryableError as exc:
            job = await service.record_failure(job, error=str(exc), retryable=False)
            return "failed"
        except Exception as exc:  # noqa: BLE001 - the worker must survive its jobs
            logger.warning("job %s attempt %s failed: %s", job.id, job.attempts, exc)
            job = await service.record_failure(job, error=str(exc), retryable=True)
            return "requeued" if job.status.value == "queued" else "failed"

        job = await service.record_success(
            job,
            result=outcome.result,
            document_status=DocumentStatus.READY,
            document_content=outcome.document_content,
        )
        return "completed"


async def run_sweep_once(deps: WorkerDeps) -> int:
    """Crash recovery + retry delay delivery + Redis-loss repair, in one pass."""
    async with deps.session_factory() as session:
        service = JobService(session)
        reclaimed = await service.reclaim_expired()
        due = await service.due_job_ids()
    for job_id in due:
        try:
            await deps.queue.push(str(job_id))
        except Exception:  # noqa: BLE001 - Redis down: next sweep retries
            logger.warning("queue push failed for %s", job_id)
    if reclaimed:
        logger.info("sweeper reclaimed %s expired job(s)", reclaimed)
    return len(due)
