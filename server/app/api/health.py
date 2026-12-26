import asyncio
import logging

from fastapi import APIRouter, Response, status
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from app.shared.database.session import ping_database

logger = logging.getLogger(__name__)

READY_TIMEOUT_SECONDS = 2.0


class HealthResponse(BaseModel):
    status: str
    desc: str


router = APIRouter(
    prefix="",
    tags=["Health"],
)


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """Liveness: the process answers. Never checks dependencies."""
    return HealthResponse(status="ok", desc="All systems operational")


@router.get(
    "/ready",
    response_model=HealthResponse,
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": HealthResponse}},
)
async def ready(response: Response) -> HealthResponse:
    """Readiness: PostgreSQL answers a query within the timeout."""
    try:
        async with asyncio.timeout(READY_TIMEOUT_SECONDS):
            await ping_database()
    except (SQLAlchemyError, OSError) as exc:  # OSError includes TimeoutError
        # Type only: driver messages can contain host and user names.
        logger.warning("Readiness check failed: %s", type(exc).__name__)
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthResponse(status="not_ready", desc="Database is unavailable")
    return HealthResponse(status="ready", desc="Service is ready")
