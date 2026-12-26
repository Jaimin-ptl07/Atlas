from collections.abc import AsyncGenerator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.shared.config import get_settings


def _to_sync_url(url: str) -> str:
    """Alembic/seed/admin tooling runs sync — same driver, sync adapter."""
    return url.replace("+psycopg_async", "+psycopg")


@lru_cache
def get_async_engine() -> AsyncEngine:
    """The async Engine is a process-wide factory+pool of DB connections.

    Creating it does NOT connect — connections are opened lazily and held
    in the engine's connection pool. Pool sizing comes from Settings
    (pool_size + max_overflow), so experiments can change it via env
    without code changes.
    """
    settings = get_settings()
    # hide_parameters: database errors are logged, and parameters hold action input.
    pool_kwargs: dict = {"pool_pre_ping": True, "hide_parameters": True}
    if not settings.database_url.startswith("sqlite"):
        # QueuePool sizing applies to real DB backends; SQLite's StaticPool
        # (test/CI convenience) rejects these args.
        pool_kwargs |= {
            "pool_size": settings.pool_size,
            "max_overflow": settings.max_overflow,
            # Callers give up after about 10 seconds, so waiting longer helps nobody.
            "pool_timeout": 5,
            "connect_args": {"connect_timeout": 5},
        }
    engine = create_async_engine(settings.database_url, **pool_kwargs)

    if settings.experiments_enabled:
        from app.experiments.metrics import attach_instrumentation, experiment_metrics

        attach_instrumentation(engine, experiment_metrics)

    return engine


@lru_cache
def get_async_session_factory() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(bind=get_async_engine(), expire_on_commit=False)


async def ping_database() -> None:
    """Run one trivial query; raises if the database cannot serve it."""
    async with get_async_engine().connect() as connection:
        await connection.execute(text("SELECT 1"))


async def dispose_async_engine() -> None:
    """Close the pool, if one was created. Later calls get a fresh engine."""
    if not get_async_engine.cache_info().currsize:
        return
    engine = get_async_engine()
    get_async_session_factory.cache_clear()
    get_async_engine.cache_clear()
    await engine.dispose()


async def get_db() -> AsyncGenerator[AsyncSession]:
    """FastAPI dependency: one AsyncSession per request, closed afterwards.

    Session lifecycle: request starts -> AsyncSession created (no
    connection yet) -> awaited by service/repository -> commit/rollback
    inside the service -> close() returns the connection to the pool.
    """
    db = get_async_session_factory()()
    try:
        yield db
    except Exception:
        await db.rollback()  # undo any uncommitted work before releasing
        raise
    finally:
        await db.close()  # returns the connection to the engine's pool


@lru_cache
def get_engine() -> Engine:
    """Sync engine for tooling only (seed scripts, admin tasks).

    The request path is fully async; Alembic migrations also run sync
    (see alembic/env.py) — psycopg's sync and async adapters share one
    wire protocol, so only the URL scheme differs.
    """
    settings = get_settings()
    return create_engine(_to_sync_url(settings.database_url), pool_pre_ping=True)
