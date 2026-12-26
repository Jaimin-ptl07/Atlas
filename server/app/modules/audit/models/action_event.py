import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.database.base import Base


class ActionEvent(Base):
    """One entry in an action's history. Insert only: never update or delete.

    States are plain text so this module does not depend on `actions`.
    """

    __tablename__ = "action_events"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    project_id: Mapped[uuid.UUID]
    action_id: Mapped[uuid.UUID]
    # Order within one action, assigned while holding that action's row lock.
    sequence: Mapped[int] = mapped_column(BigInteger)
    event_type: Mapped[str] = mapped_column(String(100))
    # Both null when the event does not change state, such as late evidence.
    from_state: Mapped[str | None] = mapped_column(String(32))
    to_state: Mapped[str | None] = mapped_column(String(32))
    actor_type: Mapped[str] = mapped_column(String(20))
    actor_id: Mapped[str] = mapped_column(String(255))
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "action_id"],
            ["actions.tenant_id", "actions.project_id", "actions.id"],
            name="fk_action_events_action",
        ),
        UniqueConstraint("action_id", "sequence", name="uq_action_events_sequence"),
        CheckConstraint("sequence >= 1", name="ck_action_events_sequence"),
        CheckConstraint(
            "actor_type IN ('agent', 'user', 'system')",
            name="ck_action_events_actor_type",
        ),
    )
