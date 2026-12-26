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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.database.base import Base


class RequestStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    RESOLVED = "RESOLVED"
    # Lookups did not settle it. A person has to.
    EXHAUSTED = "EXHAUSTED"


class LookupResult(StrEnum):
    FOUND = "found"
    NOT_FOUND = "not_found"
    FAILED = "failed"


class ReconciliationRequest(Base):
    """The work of settling one unknown outcome. An action may have several, in turn."""

    __tablename__ = "reconciliation_requests"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    project_id: Mapped[uuid.UUID]
    action_id: Mapped[uuid.UUID]
    status: Mapped[RequestStatus] = mapped_column(
        Enum(
            RequestStatus,
            name="ck_reconciliation_requests_status",
            native_enum=False,
            create_constraint=True,
            length=16,
        )
    )
    # How many lookups started. Also the fencing token of the running one.
    lookups: Mapped[int] = mapped_column(Integer, default=0)
    # Every timestamp comes from the PostgreSQL clock.
    unknown_since: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    next_lookup_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    lookup_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_result: Mapped[LookupResult | None] = mapped_column(
        Enum(
            LookupResult,
            name="ck_reconciliation_requests_last_result",
            native_enum=False,
            create_constraint=True,
            length=16,
            values_callable=lambda enum: [member.value for member in enum],
        )
    )
    last_reason: Mapped[str | None] = mapped_column(String(500))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "action_id"],
            ["actions.tenant_id", "actions.project_id", "actions.id"],
            name="fk_reconciliation_requests_action",
        ),
        CheckConstraint(
            "(status = 'RUNNING') = (lease_expires_at IS NOT NULL)",
            name="ck_reconciliation_requests_lease",
        ),
        CheckConstraint(
            "(status IN ('RESOLVED', 'EXHAUSTED')) = (closed_at IS NOT NULL)",
            name="ck_reconciliation_requests_closed",
        ),
        Index(
            "uq_reconciliation_requests_open",
            "action_id",
            unique=True,
            postgresql_where=text("status IN ('PENDING', 'RUNNING')"),
        ),
        Index("ix_reconciliation_requests_action", "action_id", "unknown_since"),
        Index(
            "ix_reconciliation_requests_due",
            "tenant_id",
            "project_id",
            "next_lookup_at",
            postgresql_where=text("status = 'PENDING'"),
        ),
        Index(
            "ix_reconciliation_requests_lease",
            "lease_expires_at",
            postgresql_where=text("status = 'RUNNING'"),
        ),
    )
