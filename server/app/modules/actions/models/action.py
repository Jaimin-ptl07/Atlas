import uuid
from datetime import datetime
from typing import Any, ClassVar

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.modules.actions.domain.state_machine import ActionState
from app.shared.database.base import Base


def provider_idempotency_key(action_id: uuid.UUID) -> str:
    """From the action, not the attempt: every retry must send the same one."""
    return f"atlas-{action_id}"


class Action(Base):
    """One logical business operation (ADR-0008). Attempts live elsewhere."""

    __tablename__ = "actions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    project_id: Mapped[uuid.UUID]
    agent_id: Mapped[uuid.UUID]
    name: Mapped[str] = mapped_column(String(200))
    operation_key: Mapped[str] = mapped_column(String(255))
    resource_type: Mapped[str] = mapped_column(String(100))
    resource_id: Mapped[str] = mapped_column(String(255))
    input_fingerprint: Mapped[str] = mapped_column(String(80))
    # Never the raw input: fields marked sensitive are replaced first (ADR-0015).
    stored_input: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True)
    )
    state: Mapped[ActionState] = mapped_column(
        Enum(
            ActionState,
            name="ck_actions_state",
            native_enum=False,
            create_constraint=True,
            length=32,
        ),
        default=ActionState.REQUESTED,
    )
    # Why the action is in this state, in words a policy author or reviewer wrote.
    state_reason: Mapped[str | None] = mapped_column(String(500))
    # Increases with every state change.
    version: Mapped[int] = mapped_column(BigInteger, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    @property
    def idempotency_key(self) -> str:
        return provider_idempotency_key(self.id)

    # Read updated_at back with the UPDATE: async sessions cannot load it lazily.
    __mapper_args__: ClassVar = {"eager_defaults": True}

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "agent_id"],
            ["agents.tenant_id", "agents.project_id", "agents.id"],
            name="fk_actions_agent",
        ),
        UniqueConstraint(
            "tenant_id", "project_id", "operation_key", name="uq_actions_operation_key"
        ),
        # Target for scoped foreign keys from events, attempts, and approvals.
        UniqueConstraint("tenant_id", "project_id", "id", name="uq_actions_scope"),
        CheckConstraint("operation_key <> ''", name="ck_actions_operation_key"),
        CheckConstraint(
            "input_fingerprint ~ '^v[0-9]+:[0-9a-f]{64}$'",
            name="ck_actions_input_fingerprint",
        ),
        CheckConstraint("version >= 1", name="ck_actions_version"),
        Index("ix_actions_created", "tenant_id", "project_id", "created_at", "id"),
        Index("ix_actions_state", "tenant_id", "project_id", "state", "created_at"),
        # For /metrics, which must not read finished actions.
        Index(
            "ix_actions_open",
            "state",
            "updated_at",
            postgresql_where=text(
                "state IN ('AWAITING_APPROVAL', 'EXECUTING', 'OUTCOME_UNKNOWN',"
                " 'RECONCILING', 'MANUAL_REVIEW')"
            ),
        ),
    )
