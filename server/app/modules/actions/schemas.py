import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.modules.actions.domain.state_machine import ActionState


def _storable(value: str) -> str:
    if "\x00" in value:  # PostgreSQL cannot store it
        raise ValueError("must not contain a NUL character")
    return value


Text = Annotated[str, AfterValidator(_storable)]
ActionName = Annotated[Text, Field(min_length=1, max_length=200)]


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
    version: int
    created_at: datetime
    updated_at: datetime


class ActionDetail(ActionSummary):
    input: dict[str, Any] | None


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
