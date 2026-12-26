import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.auth import PrincipalDep
from app.shared.auth.models import Agent
from app.shared.database.session import get_db

router = APIRouter(prefix="/agents", tags=["Agents"])


class AgentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    created_at: datetime


class AgentList(BaseModel):
    items: list[AgentResponse]


@router.get("")
async def list_agents(
    principal: PrincipalDep, session: Annotated[AsyncSession, Depends(get_db)]
) -> AgentList:
    agents = await session.scalars(
        select(Agent)
        .where(
            Agent.tenant_id == principal.tenant_id, Agent.project_id == principal.project_id
        )
        .order_by(Agent.name)
    )
    return AgentList(items=[AgentResponse.model_validate(agent) for agent in agents])
