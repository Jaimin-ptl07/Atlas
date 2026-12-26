"""Invariants that PostgreSQL itself must enforce, whatever the service does."""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.modules.actions import Action, compute_fingerprint
from app.modules.audit import ActionEvent
from app.shared.auth.models import Agent, Project, Tenant


async def _scope(session, name="acme"):
    tenant = Tenant(name=name)
    session.add(tenant)
    await session.flush()
    project = Project(tenant_id=tenant.id, name="support")
    session.add(project)
    await session.flush()
    agent = Agent(tenant_id=tenant.id, project_id=project.id, name="refund-bot")
    session.add(agent)
    await session.flush()
    return {"tenant_id": tenant.id, "project_id": project.id, "agent_id": agent.id}


def _action(scope, **overrides):
    values = {
        "name": "payments.refund",
        "operation_key": "case:1042:refund:1",
        "resource_type": "invoice",
        "resource_id": "INV-104",
        "input_fingerprint": compute_fingerprint(
            action_name="payments.refund",
            resource_type="invoice",
            resource_id="INV-104",
            action_input={"amount": 2000},
        ),
    }
    return Action(**(scope | values | overrides))


async def _rejected_by(session, constraint, *rows):
    session.add_all(rows)
    with pytest.raises(IntegrityError, match=constraint):
        await session.flush()
    await session.rollback()


async def test_new_action_defaults(db_session):
    action = _action(await _scope(db_session))
    db_session.add(action)
    await db_session.commit()
    await db_session.refresh(action)
    assert (action.state.value, action.version) == ("REQUESTED", 1)
    assert action.created_at.tzinfo is not None


async def test_operation_key_is_unique_within_a_project(db_session):
    scope = await _scope(db_session)
    db_session.add(_action(scope))
    await db_session.flush()
    await _rejected_by(db_session, "uq_actions_operation_key", _action(scope))


async def test_operation_key_can_repeat_across_tenants(db_session):
    db_session.add(_action(await _scope(db_session, "acme")))
    db_session.add(_action(await _scope(db_session, "globex")))
    await db_session.flush()


async def test_action_cannot_use_another_tenants_agent(db_session):
    ours = await _scope(db_session, "acme")
    theirs = await _scope(db_session, "globex")
    await _rejected_by(
        db_session, "fk_actions_agent", _action(ours | {"agent_id": theirs["agent_id"]})
    )


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"operation_key": ""}, "ck_actions_operation_key"),
        ({"input_fingerprint": "abc"}, "ck_actions_input_fingerprint"),
        ({"version": 0}, "ck_actions_version"),
    ],
)
async def test_invalid_actions_are_rejected(db_session, overrides, constraint):
    scope = await _scope(db_session)
    await _rejected_by(db_session, constraint, _action(scope, **overrides))


async def test_undefined_state_is_rejected(db_session):
    action = _action(await _scope(db_session))
    db_session.add(action)
    await db_session.flush()
    with pytest.raises(IntegrityError, match="ck_actions_state"):
        await db_session.execute(text("UPDATE actions SET state = 'RETRYING'"))


async def test_event_scope_and_sequence(db_session):
    scope = await _scope(db_session)
    action = _action(scope)
    db_session.add(action)
    await db_session.commit()
    action_id = action.id  # a rollback below expires the instance

    def event(**overrides):
        values = {
            "tenant_id": scope["tenant_id"],
            "project_id": scope["project_id"],
            "action_id": action_id,
            "sequence": 1,
            "event_type": "action.requested",
            "to_state": "REQUESTED",
            "actor_type": "agent",
            "actor_id": str(scope["agent_id"]),
        }
        return ActionEvent(**(values | overrides))

    db_session.add(event())
    await db_session.commit()
    await _rejected_by(db_session, "uq_action_events_sequence", event())
    await _rejected_by(
        db_session, "fk_action_events_action", event(sequence=2, tenant_id=uuid.uuid4())
    )
    await _rejected_by(
        db_session, "ck_action_events_actor_type", event(sequence=2, actor_type="robot")
    )
