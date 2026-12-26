import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.database.base import Base


class AttemptStatus(StrEnum):
    ACTIVE = "ACTIVE"
    FINISHED = "FINISHED"
    EXPIRED = "EXPIRED"


class Outcome(StrEnum):
    APPLIED = "applied"
    NOT_APPLIED = "not_applied"
    UNKNOWN = "unknown"


class ActionAttempt(Base):
    """One claimed execution of an action (ADR-0008).

    The outcome columns hold what the attempt itself reported, even too late to
    decide the action's state.
    """

    __tablename__ = "action_attempts"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    project_id: Mapped[uuid.UUID]
    action_id: Mapped[uuid.UUID]
    # Also the fencing token: increases with every claim of the same action.
    number: Mapped[int] = mapped_column(Integer)
    claim_request_id: Mapped[uuid.UUID]
    status: Mapped[AttemptStatus] = mapped_column(
        Enum(
            AttemptStatus,
            name="ck_action_attempts_status",
            native_enum=False,
            create_constraint=True,
            length=16,
        )
    )
    # Every timestamp comes from the PostgreSQL clock, never from a process.
    claimed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[Outcome | None] = mapped_column(
        Enum(
            Outcome,
            name="ck_action_attempts_outcome",
            native_enum=False,
            create_constraint=True,
            length=16,
            values_callable=lambda enum: [member.value for member in enum],
        )
    )
    provider_reference: Mapped[str | None] = mapped_column(String(255))
    retriable: Mapped[bool | None]
    reason: Mapped[str | None] = mapped_column(String(500))

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "action_id"],
            ["actions.tenant_id", "actions.project_id", "actions.id"],
            name="fk_action_attempts_action",
        ),
        UniqueConstraint("action_id", "number", name="uq_action_attempts_number"),
        UniqueConstraint(
            "action_id", "claim_request_id", name="uq_action_attempts_claim_request"
        ),
        CheckConstraint("number >= 1", name="ck_action_attempts_number"),
        CheckConstraint(
            "(status = 'ACTIVE' AND outcome IS NULL)"
            " OR (status = 'FINISHED' AND outcome IS NOT NULL)"
            " OR status = 'EXPIRED'",
            name="ck_action_attempts_status_outcome",
        ),
        CheckConstraint(
            "(outcome IS NULL) = (reported_at IS NULL)"
            " AND (outcome IS NOT DISTINCT FROM 'applied') = (provider_reference IS NOT NULL)"
            " AND (outcome IS NOT DISTINCT FROM 'not_applied') = (retriable IS NOT NULL)",
            name="ck_action_attempts_report",
        ),
        Index(
            "uq_action_attempts_active",
            "action_id",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
        Index(
            "ix_action_attempts_lease",
            "lease_expires_at",
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )
