import uuid
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.legacy.documents.models.job import Job, JobStatus


class JobRepository:
    """Database access for Job entities.

    Receives an AsyncSession; never creates or commits one — transaction
    boundaries belong to the service layer.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, job: Job) -> Job:
        self._session.add(job)
        await self._session.flush()  # assign server defaults, no commit
        return job

    async def get_by_id(self, job_id: object) -> Job | None:
        return await self._session.get(Job, job_id)

    async def get_by_idempotency_key(self, key: str) -> Job | None:
        result = await self._session.execute(
            select(Job).where(Job.idempotency_key == key)
        )
        return result.scalars().first()

    async def claim(self, job_id: object, lease_seconds: int) -> Job | None:
        """Atomically transition queued→running; None if someone else won."""
        statement = (
            update(Job)
            .where(
                Job.id == job_id,
                Job.status == JobStatus.QUEUED,
                Job.available_at <= func.now(),
            )
            .values(
                status=JobStatus.RUNNING,
                lease_expires_at=func.now() + timedelta(seconds=lease_seconds),
                attempts=Job.attempts + 1,
            )
            .returning(Job)
        )
        result = await self._session.execute(statement)
        return result.scalars().first()

    async def finish(self, job_id: object, *, values: dict) -> Job | None:
        """Transition write only a live claim holder may perform.

        Conditional on status='running': a zombie worker whose lease
        expired (and the job moved on) matches zero rows and changes
        nothing — its outcome is silently discarded.
        """
        statement = (
            update(Job)
            .where(Job.id == job_id, Job.status == JobStatus.RUNNING)
            .values(**values)
            .returning(Job)
        )
        result = await self._session.execute(statement)
        return result.scalars().first()

    async def retry(self, job_id: object, delay_seconds: int) -> Job | None:
        """Requeue with a delay; None if the claim was lost (not running)."""
        statement = (
            update(Job)
            .where(Job.id == job_id, Job.status == JobStatus.RUNNING)
            .values(
                status=JobStatus.QUEUED,
                lease_expires_at=None,
                available_at=func.now() + timedelta(seconds=delay_seconds),
            )
            .returning(Job)
        )
        result = await self._session.execute(statement)
        return result.scalars().first()

    async def reclaim_expired_leases(self) -> int:
        """Lapsed-lease running jobs with attempts left go back to queued."""
        statement = (
            update(Job)
            .where(
                Job.status == JobStatus.RUNNING,
                Job.lease_expires_at < func.now(),
                Job.attempts < Job.max_attempts,
            )
            .values(status=JobStatus.QUEUED, lease_expires_at=None, available_at=func.now())
        )
        result = await self._session.execute(statement)
        return result.rowcount or 0

    async def fail_expired_exhausted(self) -> list[Job]:
        """Lapsed-lease running jobs with no attempts left: terminal failed.

        A job that keeps killing the worker mid-run must still terminate —
        record_failure is never reached in that scenario.
        """
        statement = (
            update(Job)
            .where(
                Job.status == JobStatus.RUNNING,
                Job.lease_expires_at < func.now(),
                Job.attempts >= Job.max_attempts,
            )
            .values(
                status=JobStatus.FAILED,
                lease_expires_at=None,
                error="attempts exhausted (worker died mid-run)",
            )
            .returning(Job)
        )
        result = await self._session.execute(statement)
        return list(result.scalars().all())

    async def due_job_ids(self, limit: int = 100) -> list[uuid.UUID]:
        statement = (
            select(Job.id)
            .where(Job.status == JobStatus.QUEUED, Job.available_at <= func.now())
            .order_by(Job.available_at)
            .limit(limit)
        )
        result = await self._session.execute(statement)
        return list(result.scalars().all())
