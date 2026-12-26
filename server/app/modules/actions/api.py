import base64
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.actions.domain.fingerprint import InvalidActionInputError
from app.modules.actions.domain.state_machine import ActionState
from app.modules.actions.models import Action
from app.modules.actions.schemas import (
    ActionCreate,
    ActionDetail,
    ActionEventList,
    ActionEventResponse,
    ActionName,
    ActionPage,
    ActionSummary,
    Actor,
    Resource,
)
from app.modules.actions.service import (
    ActionNotFoundError,
    ActionService,
    NewAction,
    OperationKeyConflictError,
    UnknownAgentError,
)
from app.shared.auth import PrincipalDep
from app.shared.database.session import get_db
from app.shared.errors import ApiError

router = APIRouter(prefix="/actions", tags=["Actions"])


def _service(
    principal: PrincipalDep, session: Annotated[AsyncSession, Depends(get_db)]
) -> ActionService:
    return ActionService(session, principal)


ServiceDep = Annotated[ActionService, Depends(_service)]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={status.HTTP_200_OK: {"model": ActionSummary, "description": "Identical repeat"}},
)
async def register_action(
    body: ActionCreate, service: ServiceDep, response: Response
) -> ActionSummary:
    try:
        action, created = await service.register(
            NewAction(
                name=body.name,
                operation_key=body.operation_key,
                agent=body.agent,
                resource_type=body.resource.type,
                resource_id=body.resource.id,
                input=body.input,
                sensitive_fields=body.sensitive_fields,
            )
        )
    except InvalidActionInputError as exc:
        raise ApiError(422, "INVALID_ACTION_INPUT", str(exc)) from None
    except UnknownAgentError:
        raise ApiError(
            422, "UNKNOWN_AGENT", "This project has no agent with that name."
        ) from None
    except OperationKeyConflictError as exc:
        raise ApiError(
            409,
            "OPERATION_KEY_CONFLICT",
            "This operation key belongs to an action with a different name, resource, or input.",
            details={"action_id": str(exc.action_id)},
        ) from None
    if not created:
        response.status_code = status.HTTP_200_OK
    return ActionSummary(**_summary(action))


@router.get("")
async def list_actions(
    service: ServiceDep,
    state: ActionState | None = None,
    name: Annotated[ActionName | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: str | None = None,
) -> ActionPage:
    before = _decode_cursor(cursor) if cursor is not None else None
    actions, more = await service.list(limit=limit, state=state, name=name, before=before)
    return ActionPage(
        items=[ActionSummary(**_summary(action)) for action in actions],
        next_cursor=_encode_cursor(actions[-1]) if more else None,
    )


@router.get("/{action_id}")
async def get_action(action_id: uuid.UUID, service: ServiceDep) -> ActionDetail:
    try:
        action = await service.get(action_id)
    except ActionNotFoundError:
        raise _not_found() from None
    return ActionDetail(**_summary(action), input=action.stored_input)


@router.get("/{action_id}/events")
async def list_action_events(action_id: uuid.UUID, service: ServiceDep) -> ActionEventList:
    try:
        events = await service.events(action_id)
    except ActionNotFoundError:
        raise _not_found() from None
    return ActionEventList(
        items=[
            ActionEventResponse(
                sequence=event.sequence,
                type=event.event_type,
                from_state=event.from_state,
                to_state=event.to_state,
                actor=Actor(type=event.actor_type, id=event.actor_id),
                data=event.data,
                created_at=event.created_at,
            )
            for event in events
        ]
    )


def _summary(action: Action) -> dict:
    return {
        "id": action.id,
        "name": action.name,
        "operation_key": action.operation_key,
        "agent_id": action.agent_id,
        "resource": Resource(type=action.resource_type, id=action.resource_id),
        "input_fingerprint": action.input_fingerprint,
        "state": action.state,
        "version": action.version,
        "created_at": action.created_at,
        "updated_at": action.updated_at,
    }


def _not_found() -> ApiError:
    return ApiError(404, "NOT_FOUND", "No such action.")


def _encode_cursor(action: Action) -> str:
    position = f"{action.created_at.isoformat()}|{action.id}"
    return base64.urlsafe_b64encode(position.encode()).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        created_at, _, action_id = base64.urlsafe_b64decode(cursor).decode().partition("|")
        position = datetime.fromisoformat(created_at), uuid.UUID(action_id)
        if position[0].tzinfo is None:
            raise ValueError("cursor time has no zone")
    except ValueError:
        raise ApiError(422, "INVALID_REQUEST", "The cursor is not valid.") from None
    return position
