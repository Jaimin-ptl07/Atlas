from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.health import router as health_router
from app.api.metrics import router as metrics_router
from app.api.v1.router import router as v1_router
from app.legacy.documents.queueing.redis_queue import get_job_queue
from app.legacy.documents.routes.documents import router as documents_router
from app.legacy.documents.routes.jobs import router as jobs_router
from app.shared.config import get_settings
from app.shared.database.session import dispose_async_engine
from app.shared.errors import install_error_handlers
from app.shared.observability import (
    AccessLogMiddleware,
    RequestIDMiddleware,
    configure_logging,
)
from app.shared.security import BodyLimitMiddleware, RateLimitMiddleware


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
    """Release long-lived clients on shutdown.

    Clients are created lazily on first use, so the process can start (and
    answer /health) while a dependency is down.
    """
    try:
        yield
    finally:
        try:
            if get_job_queue.cache_info().currsize:
                queue = get_job_queue()
                get_job_queue.cache_clear()
                await queue.close()
        finally:
            await dispose_async_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_format)

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        debug=settings.debug,
        lifespan=lifespan,
    )

    # The last one added runs first.
    app.add_middleware(BodyLimitMiddleware, max_bytes=settings.max_request_bytes)
    app.add_middleware(RateLimitMiddleware, per_second=settings.requests_per_second)
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestIDMiddleware)
    install_error_handlers(app)
    app.include_router(health_router)
    app.include_router(v1_router)

    if settings.metrics_enabled:
        app.include_router(metrics_router)

    # Frozen M4 pipeline (ADR-0012): unversioned paths, no new features, no sign-in.
    if settings.serves_documents:
        app.include_router(documents_router)
        app.include_router(jobs_router)

    if settings.experiments_enabled:
        from app.experiments.routes import router as experiment_router

        app.include_router(experiment_router)

    return app


app = create_app()
