"""Sign-in for people. Tokens are opaque and can be revoked at once."""

import asyncio
import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.auth.credentials import (
    generate_session_token,
    parse_session_token,
    secret_matches,
)
from app.shared.auth.models import Project, ProjectMember, User, UserSession
from app.shared.auth.passwords import UNKNOWN_USER_HASH, password_matches
from app.shared.database.clock import database_time

SESSION_LIFETIME = timedelta(hours=12)

# Each check uses 32 MiB and a CPU core for a moment.
_password_checks = asyncio.Semaphore(4)


async def sign_in(
    session: AsyncSession, email: str, password: str
) -> tuple[str, datetime] | None:
    """Return a new token and its expiry, or None if the email or password is wrong."""
    user = await session.scalar(select(User).where(User.email == normalize_email(email)))
    stored = user.password_hash if user else UNKNOWN_USER_HASH
    user_id = user.id if user and user.disabled_at is None else None
    await session.rollback()  # do not hold a connection during the slow check
    async with _password_checks:
        matches = await asyncio.to_thread(password_matches, password, stored)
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
