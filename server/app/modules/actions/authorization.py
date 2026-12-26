"""Whether an action may run: current policy, plus a person's approval if needed.

Every function here runs under the action's row lock, in the caller's transaction.
"""

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.actions.domain.state_machine import ActionState
from app.modules.actions.models import Action
from app.modules.actions.transitions import lock_action, transition_action
from app.modules.approvals import (
    Approval,
    ApprovalStatus,
    get_approval,
    get_open_approval,
    open_approval,
)
from app.modules.audit import append_event
from app.modules.policies import Decision, Facts, PolicyVerdict, evaluate_policy
from app.shared.auth import Principal
from app.shared.auth.models import Agent
from app.shared.database.clock import database_time


class ApprovalNotFoundError(Exception):
    pass


class ApprovalClosedError(Exception):
    """Already decided, expired, or withdrawn."""


class ApprovalSupersededError(Exception):
    """The policy changed since the request. A new request replaced it."""

    def __init__(self, approval_id: uuid.UUID) -> None:
        super().__init__("The policy changed")
        self.approval_id = approval_id


async def refresh_authorization(session: AsyncSession, action: Action) -> None:
    """Give an action that waits for a decision a fresh one, if it needs it.

    Called when the caller registers the action again, and before a claim. An
    AUTHORIZED action is left alone: the claim re-evaluates it.
    """
    if action.state == ActionState.AWAITING_APPROVAL:
        approval = await get_open_approval(session, action.id)
        if approval is not None and approval.expires_at > await database_time(session):
            return
    elif action.state not in (ActionState.REQUESTED, ActionState.NOT_APPLIED):
        return
    await _apply(session, action, await _evaluate(session, action))


async def authorize_claim(session: AsyncSession, action: Action) -> dict[str, Any] | None:
    """Re-evaluate an AUTHORIZED action just before its claim.

    Returns what permitted it, for the claim's event. Returns None if it is no
    longer permitted; the action has then moved to its new state.
    """
    decided = await _evaluate(session, action)
    if decided.verdict.decision == Decision.REQUIRE_APPROVAL:
        approval = await get_open_approval(session, action.id)
        if (
            approval is not None
            and approval.status == ApprovalStatus.APPROVED
            and approval.expires_at > await database_time(session)
            and approval.input_fingerprint == action.input_fingerprint
            and approval.policy_version_id == decided.version_id
        ):
            approval.status = ApprovalStatus.CONSUMED
            return _policy_data(decided) | {"approval_id": str(approval.id)}
    elif decided.verdict.decision == Decision.ALLOW:
        return _policy_data(decided)
    await _apply(session, action, decided)
    return None


async def decide_approval(
    session: AsyncSession,
    principal: Principal,
    approval_id: uuid.UUID,
    *,
    approve: bool,
    reason: str,
) -> tuple[Approval, Action]:
    """Record a person's decision, once, and commit."""
    scope = (principal.tenant_id, principal.project_id)
    approval = await get_approval(session, *scope, approval_id)
    if approval is None:
        raise ApprovalNotFoundError
    action = await lock_action(
        session, tenant_id=scope[0], project_id=scope[1], action_id=approval.action_id
    )
    # Read again: the lock is what makes this the only decision.
    approval = await get_approval(session, *scope, approval_id)
    now = await database_time(session)
    if (
        action is None
        or approval is None
        or approval.status != ApprovalStatus.PENDING
        or approval.expires_at <= now
        or action.state != ActionState.AWAITING_APPROVAL
    ):
        raise ApprovalClosedError

    data: dict[str, Any] = {"approval_id": str(approval.id), "reason": reason}
    actor = {"actor_type": "user", "actor_id": str(principal.user_id)}
    if approve:
        decided = await _evaluate(session, action)
        changed = decided.version_id != approval.policy_version_id
        if changed and decided.verdict.decision == Decision.REQUIRE_APPROVAL:
            await _apply(session, action, decided)
            replacement = await get_open_approval(session, action.id)
            assert replacement is not None
            await session.commit()
            raise ApprovalSupersededError(replacement.id)
        if decided.verdict.decision == Decision.DENY:
            await _apply(session, action, decided)
            await session.commit()
            raise ApprovalClosedError

    approval.status = ApprovalStatus.APPROVED if approve else ApprovalStatus.REJECTED
    approval.decided_at = now
    approval.decided_by = principal.user_id
    approval.decision_reason = reason
    if approve:
        # The full period starts now, so a late decision still leaves time to act.
        approval.expires_at = now + (approval.expires_at - approval.requested_at)
    await transition_action(
        session,
        action,
        ActionState.AUTHORIZED if approve else ActionState.REJECTED,
        event_type="approval.approved" if approve else "approval.rejected",
        data=data,
        state_reason=reason,
        **actor,
    )
    await session.commit()
    return approval, action


async def _evaluate(session: AsyncSession, action: Action) -> PolicyVerdict:
    agent = await session.get_one(Agent, action.agent_id)
    return await evaluate_policy(
        session,
        tenant_id=action.tenant_id,
        project_id=action.project_id,
        action_name=action.name,
        facts=Facts(
            agent=agent.name,
            resource_type=action.resource_type,
            resource_id=action.resource_id,
            stored_input=action.stored_input or {},
        ),
    )


async def _apply(session: AsyncSession, action: Action, decided: PolicyVerdict) -> None:
    """Move the action to the state the policy decided."""
    data = _policy_data(decided)
    match decided.verdict.decision:
        case Decision.ALLOW:
            target, event_type = ActionState.AUTHORIZED, "policy.allowed"
        case Decision.DENY:
            target, event_type = ActionState.DENIED, "policy.denied"
        case Decision.REQUIRE_APPROVAL:
            target, event_type = ActionState.AWAITING_APPROVAL, "approval.requested"
            approval = await _open(session, action, decided)
            data["approval_id"] = str(approval.id)
    if action.state == target:  # a new request replaced an expired or outdated one
        await append_event(
            session,
            tenant_id=action.tenant_id,
            project_id=action.project_id,
            action_id=action.id,
            event_type=event_type,
            actor_type="system",
            actor_id="policy",
            data=data,
        )
        return
    await transition_action(
        session,
        action,
        target,
        event_type=event_type,
        actor_type="system",
        actor_id="policy",
        data=data,
        state_reason=decided.verdict.reason,
    )


async def _open(session: AsyncSession, action: Action, decided: PolicyVerdict) -> Approval:
    assert decided.version_id is not None  # only a rule can require approval
    return await open_approval(
        session,
        tenant_id=action.tenant_id,
        project_id=action.project_id,
        action_id=action.id,
        policy_version_id=decided.version_id,
        input_fingerprint=action.input_fingerprint,
        policy_reason=decided.verdict.reason,
        ttl_seconds=decided.verdict.approval_ttl_seconds,
        now=await database_time(session),
    )


def _policy_data(decided: PolicyVerdict) -> dict[str, Any]:
    return {
        "decision": decided.verdict.decision,
        "reason": decided.verdict.reason,
        "policy_id": str(decided.policy_id) if decided.policy_id else None,
        "policy_version": decided.version,
    }
