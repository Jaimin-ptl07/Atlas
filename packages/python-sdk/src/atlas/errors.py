"""Every error the SDK raises for a failed call derives from AtlasError."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from atlas.models import Action


class AtlasError(Exception):
    pass


class AtlasUnavailableError(AtlasError):
    """Atlas gave no usable answer, so whether it recorded the request is unknown.

    Do not perform the operation. Repeating the call with the same operation key
    is safe.
    """

    def __init__(self, reason: str, *, request_id: str) -> None:
        super().__init__(f"Atlas is unavailable: {reason} (request {request_id})")
        self.request_id = request_id


class AtlasAPIError(AtlasError):
    """Atlas refused the request."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        details: dict[str, Any],
        request_id: str,
    ) -> None:
        super().__init__(f"{code}: {message} (request {request_id})")
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details
        self.request_id = request_id


class AuthenticationError(AtlasAPIError):
    """The API key is missing, wrong, or revoked."""


class NotFoundError(AtlasAPIError):
    """The object does not exist in this key's project."""


class InvalidRequestError(AtlasAPIError):
    """The request can never succeed as written; `code` and `details` say why."""


class OperationKeyConflictError(AtlasAPIError):
    """The operation key already belongs to an action with different content."""


class ActionNotRunnableError(AtlasError):
    """The action must not be performed now. `action.state` says why."""

    def __init__(self, action: Action) -> None:
        reason = f" ({action.state_reason})" if action.state_reason else ""
        super().__init__(f"Action {action.id} must not run: it is {action.state}{reason}")
        self.action = action


class ActionNotAuthorizedError(ActionNotRunnableError):
    """No current policy decision permits the action."""


class ActionDeniedError(ActionNotRunnableError):
    """Policy denied the action. Final."""


class ApprovalPendingError(ActionNotRunnableError):
    """A person has to decide first."""


class ActionRejectedError(ActionNotRunnableError):
    """A reviewer rejected the action. Final."""


class ActionInProgressError(ActionNotRunnableError):
    """Another caller is performing the action."""


class ActionAlreadySucceededError(ActionNotRunnableError):
    """The effect already happened. Doing it again would duplicate it."""


class ActionFailedError(ActionNotRunnableError):
    """The action did not happen and cannot succeed. Final."""


class OutcomeUnresolvedError(ActionNotRunnableError):
    """The effect may have happened. Never retry before Atlas resolves it."""


class LeaseLostError(ActionNotRunnableError):
    """The claim ran out before the action started. It was not performed."""


class OutcomeNotReportedError(AtlasError):
    """The `async with` body ended without a mark_ call, so Atlas recorded "unknown"."""

    def __init__(self, action: Action) -> None:
        super().__init__(
            f"Action {action.id} ended without an outcome. Call attempt.mark_applied, "
            "mark_not_applied, or mark_unknown."
        )
        self.action = action


class OutcomeNotRecordedError(AtlasError):
    """The action was performed, but Atlas did not take the outcome as final.

    Never perform it again on your own. Atlas treats the outcome as unknown.
    """

    def __init__(self, action: Action, reason: str) -> None:
        super().__init__(f"The outcome of action {action.id} is not final in Atlas: {reason}")
        self.action = action


class InvalidSignatureError(AtlasError):
    """A webhook request did not come from Atlas, or is an old copy."""
