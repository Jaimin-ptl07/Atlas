"""Sign-in for people. Tokens are opaque and can be revoked at once."""

import asyncio
import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.auth.credentials import (
    generate_session_token,
    parse_session_token,
    secret_matches,
)
from app.shared.auth.models import Project, ProjectMember, User, UserSession
from app.shared.auth.passwords import UNKNOWN_USER_HASH, hash_password, password_matches
from app.shared.auth.throttle import check_failures, forget_failures, record_failure
from app.shared.database.clock import database_time

SESSION_LIFETIME = timedelta(hours=12)

# Each check uses 32 MiB and a CPU core for a moment.
_password_checks = asyncio.Semaphore(4)


async def sign_in(
    session: AsyncSession, email: str, password: str
) -> tuple[str, datetime] | None:
    """Return a new token and its expiry, or None if the email or password is wrong."""
    email = normalize_email(email)
    user = await session.scalar(select(User).where(User.email == email))
    stored = user.password_hash if user else UNKNOWN_USER_HASH
    user_id = user.id if user and user.disabled_at is None else None
    matches = await _check_password(session, email, password, stored)
    if user_id is None or not matches:
        return None
    session_id, token, secret_hash = generate_session_token()
    expires_at = await database_time(session) + SESSION_LIFETIME
    session.add(
        UserSession(
            id=session_id, user_id=user_id, secret_hash=secret_hash, expires_at=expires_at
        )
    )
    await session.commit()
    return token, expires_at


async def _check_password(
    session: AsyncSession, email: str, password: str, stored: str
) -> bool:
    """Raises TooManyFailuresError after too many wrong ones."""
    async with _password_checks:
        await check_failures(session, email)
        await session.rollback()  # do not hold a connection during the slow check
        matches = await asyncio.to_thread(password_matches, password, stored)
        if matches:
            await forget_failures(session, email)
        else:
            record_failure(session, email)
        await session.commit()
    return matches


async def change_password(
    session: AsyncSession, user: User, current: UserSession, old: str, new: str
) -> bool:
    """Set a new password and end the person's other sessions. False if `old` is wrong."""
    user_id, session_id = user.id, current.id
    if not await _check_password(session, user.email, old, user.password_hash):
        return False
    async with _password_checks:
        new_hash = await asyncio.to_thread(hash_password, new)
    await session.execute(update(User).where(User.id == user_id).values(password_hash=new_hash))
    await session.execute(
        update(UserSession)
        .where(
            UserSession.user_id == user_id,
            UserSession.id != session_id,
            UserSession.revoked_at.is_(None),
        )
        .values(revoked_at=func.clock_timestamp())
    )
    await session.commit()
    return True


async def find_session(session: AsyncSession, token: str) -> tuple[UserSession, User] | None:
    parsed = parse_session_token(token)
    if parsed is None:
        return None
    session_id, secret = parsed
    row = (
        await session.execute(
            select(UserSession, User)
            .join(User, User.id == UserSession.user_id)
            .where(
                UserSession.id == session_id,
                UserSession.revoked_at.is_(None),
                UserSession.expires_at > func.clock_timestamp(),
                User.disabled_at.is_(None),
            )
        )
    ).one_or_none()
    if row is None or not secret_matches(secret, row[0].secret_hash):
        return None
    return row[0], row[1]


async def sign_out(session: AsyncSession, user_session: UserSession) -> None:
    user_session.revoked_at = await database_time(session)
    await session.commit()


async def list_memberships(
    session: AsyncSession, user_id: uuid.UUID
) -> Sequence[tuple[ProjectMember, Project]]:
    rows = await session.execute(
        select(ProjectMember, Project)
        .join(Project, Project.id == ProjectMember.project_id)
        .where(ProjectMember.user_id == user_id)
        .order_by(Project.name, Project.id)
    )
    return [(member, project) for member, project in rows]


def normalize_email(email: str) -> str:
    return email.strip().lower()
