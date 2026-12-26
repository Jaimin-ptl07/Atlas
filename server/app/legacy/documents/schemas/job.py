from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.legacy.documents.models.job import JobStatus


class JobResponse(BaseModel):
    """API representation of a Job — the observability contract (ADR-0004)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    job_type: str
    status: JobStatus
    attempts: int
    max_attempts: int
    error: str | None
    result: dict | None
    available_at: datetime
    created_at: datetime
    updated_at: datetime
