import uuid
from datetime import datetime
from typing import Annotated, Any, Self

from pydantic import BaseModel, ConfigDict, Field

from app.modules.actions.domain.state_machine import ActionState
from app.modules.actions.models import Action
from app.shared.validation import Text

ActionName = Annotated[Text, Field(min_length=1, max_length=200)]

SearchText = Annotated[Text, Field(min_length=1, max_length=255)]


class Resource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Annotated[Text, Field(min_length=1, max_length=100)]
    id: Annotated[Text, Field(min_length=1, max_length=255)]


class ActionCreate(BaseModel):
    # A misspelled optional field, such as sensitive_fields, must not be ignored.
    model_config = ConfigDict(extra="forbid")

    name: ActionName
    operation_key: Annotated[Text, Field(min_length=1, max_length=255)]
    agent: Annotated[Text, Field(min_length=1, max_length=200)]
    resource: Resource
    input: dict[str, Any]
    sensitive_fields: Annotated[
        list[str],
        Field(max_length=100, description="JSON Pointers to input fields Atlas must not store"),
    ] = []


class ActionSummary(BaseModel):
    id: uuid.UUID
    name: str
    operation_key: str
    agent_id: uuid.UUID
    resource: Resource
    input_fingerprint: str
    state: ActionState
    state_reason: str | None
    version: int
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, action: Action) -> Self:
        return cls(**cls._fields(action))

    @staticmethod
    def _fields(action: Action) -> dict[str, Any]:
        return {
            "id": action.id,
            "name": action.name,
            "operation_key": action.operation_key,
            "agent_id": action.agent_id,
            "resource": Resource(type=action.resource_type, id=action.resource_id),
            "input_fingerprint": action.input_fingerprint,
            "state": action.state,
            "state_reason": action.state_reason,
            "version": action.version,
            "created_at": action.created_at,
            "updated_at": action.updated_at,
        }


class ActionDetail(ActionSummary):
    input: dict[str, Any] | None

    @classmethod
    def of(cls, action: Action) -> Self:
        return cls(**cls._fields(action), input=action.stored_input)


class ActionPage(BaseModel):
    items: list[ActionSummary]
    next_cursor: str | None


class Actor(BaseModel):
    type: str
    id: str


class ActionEventResponse(BaseModel):
    sequence: int
    type: str
    from_state: ActionState | None
    to_state: ActionState | None
    actor: Actor
    data: dict[str, Any]
    created_at: datetime


class ActionEventList(BaseModel):
    items: list[ActionEventResponse]
