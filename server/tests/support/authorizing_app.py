"""Atlas plus a route that authorizes an action. For tests only: never in app/.

Policies (week 6) are what authorizes an action, so without this nothing could
be claimed. Run with ``uvicorn tests.support.authorizing_app:app``.
"""

import uuid
from typing import Annotated

from fastapi import Depends
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import create_app
from app.modules.actions import Action, ActionState
from app.shared.database.session import get_db

app = create_app()


@app.post("/test/authorize/{action_id}")
async def authorize(
    action_id: uuid.UUID, session: Annotated[AsyncSession, Depends(get_db)]
) -> None:
    await session.execute(
        update(Action).where(Action.id == action_id).values(state=ActionState.AUTHORIZED)
    )
    await session.commit()
