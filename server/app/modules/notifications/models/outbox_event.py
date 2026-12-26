import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.database.base import Base


class DeliveryStatus(StrEnum):
    PENDING = "PENDING"
    DELIVERED = "DELIVERED"
    # Tried too often. Stays until someone asks for another try.
    FAILED = "FAILED"


class OutboxEvent(Base):
    """One action event to deliver to one webhook, saved with the change it announces."""

    __tablename__ = "outbox_events"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID]
    project_id: Mapped[uuid.UUID]
    webhook_id: Mapped[uuid.UUID]
    action_event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("action_events.id", name="fk_outbox_events_action_event")
    )
    status: Mapped[DeliveryStatus] = mapped_column(
        Enum(
            DeliveryStatus,
            name="ck_outbox_events_status",
            native_enum=False,
            create_constraint=True,
            length=16,
        )
    )
    # Tries so far. Also the fencing token of the running try.
    tries: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    # While a try runs, this is when another worker may take over.
    next_try_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    last_error: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "project_id", "webhook_id"],
            ["webhooks.tenant_id", "webhooks.project_id", "webhooks.id"],
            name="fk_outbox_events_webhook",
        ),
        UniqueConstraint("webhook_id", "action_event_id", name="uq_outbox_events_event"),
        CheckConstraint(
            "(status = 'DELIVERED') = (delivered_at IS NOT NULL)",
            name="ck_outbox_events_delivered",
        ),
        Index(
            "ix_outbox_events_due", "next_try_at", postgresql_where=text("status = 'PENDING'")
        ),
        Index("ix_outbox_events_failed", "created_at", postgresql_where=text("status = 'FAILED'")),
        Index("ix_outbox_events_created", "tenant_id", "project_id", "created_at", "id"),
    )
