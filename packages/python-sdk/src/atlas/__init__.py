"""Atlas Python SDK: register an agent's actions and read their state."""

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
    NotFoundError,
    OperationKeyConflictError,
    OutcomeUnresolvedError,
)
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
    "AuthenticationError",
    "InvalidRequestError",
    "NotFoundError",
    "OperationKeyConflictError",
    "OutcomeUnresolvedError",
    "Resource",
]
