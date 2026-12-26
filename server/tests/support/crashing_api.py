"""The real API, able to die at an exact point.

A request with the header `X-Crash: before-commit` or `after-commit` ends the whole
process at its first commit, as a power cut would: nothing is cleaned up or answered.
"""

import os
from contextvars import ContextVar

from sqlalchemy.ext.asyncio import AsyncSession

from app.main import app as real_app

_crash: ContextVar[str | None] = ContextVar("crash", default=None)
_commit = AsyncSession.commit


async def _commit_or_die(session: AsyncSession) -> None:
    if _crash.get() == "before-commit":
        os._exit(1)
    await _commit(session)
    if _crash.get() == "after-commit":
        os._exit(1)


AsyncSession.commit = _commit_or_die


async def app(scope, receive, send):
    headers = dict(scope.get("headers", ()))
    _crash.set(headers.get(b"x-crash", b"").decode() or None)
    await real_app(scope, receive, send)
