import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.actions import ActionState
from app.modules.attempts.models import AttemptStatus, Outcome
from app.shared.validation import Text


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


FencingToken = Annotated[int, Field(ge=1, le=2**31 - 1)]
Reason = Annotated[Text, Field(min_length=1, max_length=500)]


class ClaimCreate(_Request):
    claim_request_id: uuid.UUID


class Heartbeat(_Request):
    fencing_token: FencingToken


class Receipt(_Request):
    provider_reference: Annotated[Text, Field(min_length=1, max_length=255)]


class AppliedReport(_Request):
    fencing_token: FencingToken
    outcome: Literal["applied"]
    receipt: Receipt


class NotAppliedReport(_Request):
    fencing_token: FencingToken
    outcome: Literal["not_applied"]
    retriable: bool
    reason: Reason


class UnknownReport(_Request):
    fencing_token: FencingToken
    outcome: Literal["unknown"]
    reason: Reason


OutcomeReport = Annotated[
    AppliedReport | NotAppliedReport | UnknownReport, Field(discriminator="outcome")
]


class ClaimResponse(BaseModel):
    attempt_id: uuid.UUID
    fencing_token: int
    lease_expires_at: datetime
    # Time left when Atlas answered. Callers use this, because clocks differ.
    lease_seconds: float
    idempotency_key: str


class HeartbeatResponse(BaseModel):
    lease_expires_at: datetime
    lease_seconds: float


class OutcomeResponse(BaseModel):
    state: ActionState
    version: int


class AttemptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    number: int
    status: AttemptStatus
    claimed_at: datetime
    heartbeat_at: datetime | None
    lease_expires_at: datetime
    reported_at: datetime | None
    outcome: Outcome | None
    provider_reference: str | None
    retriable: bool | None
    reason: str | None


class AttemptList(BaseModel):
    items: list[AttemptResponse]
