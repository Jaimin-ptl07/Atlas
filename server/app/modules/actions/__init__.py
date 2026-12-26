"""Logical business operations: identity, input fingerprint, and lifecycle state.

Claims and outcomes arrive in week 5 of the blueprint roadmap.
"""

from app.modules.actions.api import router
from app.modules.actions.domain.fingerprint import (
    InvalidActionInputError,
    compute_fingerprint,
)
from app.modules.actions.domain.state_machine import (
    TERMINAL_STATES,
    ActionState,
    IllegalTransitionError,
    ensure_transition,
)
from app.modules.actions.models import Action

__all__ = [
    "TERMINAL_STATES",
    "Action",
    "ActionState",
    "IllegalTransitionError",
    "InvalidActionInputError",
    "compute_fingerprint",
    "ensure_transition",
    "router",
]
