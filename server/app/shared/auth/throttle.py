"""Slow down password guessing, across processes and restarts."""

import hashlib
from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.shared.auth.models import SignInFailure, UserSession

MAX_FAILURES = 10
WINDOW = timedelta(minutes=15)


class TooManyFailuresError(Exception):
    pass


def _digest(email: str) -> str:
    # Also counted for unknown emails, so the answer does not reveal who has an account.
    return hashlib.sha256(email.encode()).hexdigest()


async def check_failures(session: AsyncSession, email: str) -> None:
    failures = await session.scalar(
        select(func.count()).where(
            SignInFailure.email_hash == _digest(email),
            SignInFailure.created_at > func.clock_timestamp() - WINDOW,
        )
    )
    if failures >= MAX_FAILURES:
        raise TooManyFailuresError


def record_failure(session: AsyncSession, email: str) -> None:
    session.add(SignInFailure(email_hash=_digest(email)))


async def forget_failures(session: AsyncSession, email: str) -> None:
    await session.execute(
        delete(SignInFailure).where(SignInFailure.email_hash == _digest(email))
    )


async def delete_old_records(sessions: async_sessionmaker[AsyncSession]) -> int:
    """Run by the worker."""
    async with sessions() as session, session.begin():
        now = func.clock_timestamp()
        failures = await session.execute(
            delete(SignInFailure).where(SignInFailure.created_at < now - timedelta(days=1))
        )
        ended = await session.execute(
            delete(UserSession).where(UserSession.expires_at < now - timedelta(days=1))
        )
    return failures.rowcount + ended.rowcount
