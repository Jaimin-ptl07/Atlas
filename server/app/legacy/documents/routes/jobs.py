from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.legacy.documents.schemas.job import JobResponse
from app.legacy.documents.services.job import JobService
from app.shared.database.session import get_db

router = APIRouter(prefix="/jobs", tags=["Jobs"])

SessionDep = Annotated[AsyncSession, Depends(get_db)]


def get_job_service(session: SessionDep) -> JobService:
    return JobService(session)


ServiceDep = Annotated[JobService, Depends(get_job_service)]


@router.get("/{job_id}", response_model=JobResponse)
async def get_job(job_id: UUID, service: ServiceDep) -> JobResponse:
    job = await service.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return JobResponse.model_validate(job)
