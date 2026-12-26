"""Read-only facts about the caller's project, for the console."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.actions import ActionState, count_actions
from app.modules.approvals import count_pending_approvals
from app.shared.auth import PrincipalDep, Role
from app.shared.auth.models import Agent, ApiKey, Project, ProjectMember, User
from app.shared.database.session import get_db

router = APIRouter(tags=["Project"])

SessionDep = Annotated[AsyncSession, Depends(get_db)]


class Named(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    created_at: datetime


class Application(Named):
    revoked_at: datetime | None


class Member(BaseModel):
    user_id: uuid.UUID
    email: str
    role: Role


class ProjectDirectory(BaseModel):
    """Names for the IDs that actions, events, and approvals carry."""

    id: uuid.UUID
    name: str
    agents: list[Named]
    applications: list[Application]
    members: list[Member]


class StateCount(BaseModel):
    state: ActionState
    count: int
    # When the action that has been in this state longest last changed.
    oldest_change_at: datetime


class Overview(BaseModel):
    states: list[StateCount]
    pending_approvals: int


@router.get("/project")
async def get_project(principal: PrincipalDep, session: SessionDep) -> ProjectDirectory:
    project = await session.get_one(Project, principal.project_id)

    def in_project(model):
        return select(model).where(
            model.tenant_id == principal.tenant_id, model.project_id == principal.project_id
        )

    agents = await session.scalars(in_project(Agent).order_by(Agent.name))
    keys = await session.scalars(in_project(ApiKey).order_by(ApiKey.created_at, ApiKey.id))
    members = await session.execute(
        select(ProjectMember.role, User)
        .join(User, User.id == ProjectMember.user_id)
        .where(
            ProjectMember.tenant_id == principal.tenant_id,
            ProjectMember.project_id == principal.project_id,
        )
        .order_by(User.email)
    )
    return ProjectDirectory(
        id=project.id,
        name=project.name,
        agents=[Named.model_validate(agent) for agent in agents],
        applications=[Application.model_validate(key) for key in keys],
        members=[Member(user_id=user.id, email=user.email, role=role) for role, user in members],
    )


@router.get("/overview")
async def get_overview(principal: PrincipalDep, session: SessionDep) -> Overview:
    counts = await count_actions(session, principal)
    return Overview(
        states=[
            StateCount(state=state, count=count, oldest_change_at=oldest)
            for state, count, oldest in counts
        ],
        pending_approvals=await count_pending_approvals(
            session, principal.tenant_id, principal.project_id
        ),
    )
