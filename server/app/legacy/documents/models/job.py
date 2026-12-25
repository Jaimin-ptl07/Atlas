import uuid
from datetime import datetime
from enum import Enum

from sqlalchemy import DateTime, Index, Integer, Text, Uuid, func, text
from sqlalchemy import Enum as SaEnum
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.database.base import Base


class JobStatus(str, Enum):
    """Job lifecycle states. v1 only ever writes QUEUED — the others exist
    so the API contract is stable when the worker milestone lands."""

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class Job(Base):
    """A unit of asynchronous work, persisted before anything processes it.

    v1 columns only (id, job_type, status, timestamps) — payload/result/
    error arrive with the milestones that need them.
    """

    __tablename__ = "jobs"
    __table_args__ = (
        # Sweeper scans: partial indexes keep them cheap at any table size.
        Index("ix_jobs_claimable", "available_at", postgresql_where=text("status = 'queued'")),
        Index("ix_jobs_leased", "lease_expires_at", postgresql_where=text("status = 'running'")),
    )

    # UUID (client-generated): externally visible ids must not be enumerable,
    # and idempotency keys will map onto this shape later.
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    job_type: Mapped[str] = mapped_column(Text, nullable=False)

    # Client-supplied idempotency key: UNIQUE, but nullable — jobs submitted
    # without one never collide (Postgres allows many NULLs in a unique
    # index). The unique index is what makes concurrent retries safe: the
    # second insert blocks on the index entry, then fails 23505 after the
    # winner commits.
    idempotency_key: Mapped[str | None] = mapped_column(Text, nullable=True, unique=True)

    # What the job works on / leaves behind. payload is written once at
    # creation ({document_id, storage_path}); result on completion.
    payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Retry bookkeeping: attempts increments on claim; a retryable failure
    # requeues with available_at = now + delay. available_at starts at
    # creation time (immediately due).
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3, server_default="3")
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Set on claim (lease); NULL when not running. Sweeper requeues expired.
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # native_enum=False + create_constraint=True -> VARCHAR + CHECK
    # constraint: database-level status validity without PostgreSQL native
    # ENUM's ALTER TYPE pain when the state machine evolves. (create_constraint
    # defaults to False since SQLAlchemy 1.4 — without it there is NO check.)
    # Stored as lowercase values ("queued").
    status: Mapped[JobStatus] = mapped_column(
        SaEnum(
            JobStatus,
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=lambda e: [member.value for member in e],
        ),
        default=JobStatus.QUEUED,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
