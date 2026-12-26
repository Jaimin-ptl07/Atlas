"""Atlas Python SDK: run an agent's actions once, and know what happened."""

from importlib.metadata import version

from atlas.client import Atlas
from atlas.errors import (
    ActionAlreadySucceededError,
    ActionDeniedError,
    ActionFailedError,
    ActionInProgressError,
    ActionNotAuthorizedError,
    ActionNotRunnableError,
    ActionRejectedError,
    ApprovalPendingError,
    AtlasAPIError,
    AtlasError,
    AtlasUnavailableError,
    AuthenticationError,
    InvalidRequestError,
    LeaseLostError,
    NotFoundError,
    OperationKeyConflictError,
    OutcomeNotRecordedError,
    OutcomeNotReportedError,
    OutcomeUnresolvedError,
)
from atlas.execution import Attempt
from atlas.models import Action, ActionEvent, ActionPage, ActionState, Agent, Resource

__version__ = version("atlas-sdk")

__all__ = [
    "Action",
    "ActionAlreadySucceededError",
    "ActionDeniedError",
    "ActionEvent",
    "ActionFailedError",
    "ActionInProgressError",
    "ActionNotAuthorizedError",
    "ActionNotRunnableError",
    "ActionPage",
    "ActionRejectedError",
    "ActionState",
    "Agent",
    "ApprovalPendingError",
    "Atlas",
    "AtlasAPIError",
    "AtlasError",
    "AtlasUnavailableError",
    "Attempt",
    "AuthenticationError",
    "InvalidRequestError",
    "LeaseLostError",
    "NotFoundError",
    "OperationKeyConflictError",
    "OutcomeNotRecordedError",
    "OutcomeNotReportedError",
    "OutcomeUnresolvedError",
    "Resource",
]
