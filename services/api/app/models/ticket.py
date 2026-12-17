"""Ticket aggregate: the ticket itself plus its predictive and audit records."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlmodel import Field, SQLModel

from app.models.base import (
    jsonb_column,
    timestamp_column,
    utcnow,
    uuid_primary_key,
)
from app.models.enums import Priority, TicketEventType, TicketStatus


class Ticket(SQLModel, table=True):
    __tablename__ = "tickets"
    __table_args__ = (
        Index("ix_tickets_status_created_at", "status", "created_at"),
        Index("ix_tickets_open_sla", "status", "sla_deadline"),
        Index("ix_tickets_intent", "current_intent"),
    )

    id: uuid.UUID = Field(sa_column=uuid_primary_key())
    customer_id: str = Field(sa_column=Column(String(64), nullable=False, index=True))
    subject: str = Field(sa_column=Column(String(255), nullable=False))
    description: str = Field(sa_column=Column(Text, nullable=False))

    priority: Priority = Field(
        default=Priority.MEDIUM,
        sa_column=Column(String(20), nullable=False, index=True),
    )
    status: TicketStatus = Field(
        default=TicketStatus.NEW,
        sa_column=Column(String(30), nullable=False, index=True),
    )

    # The priority the model suggested, kept separately so an operator override
    # never destroys the evidence of what the model originally said.
    ai_suggested_priority: str | None = Field(
        default=None,
        sa_column=Column(String(20), nullable=True),
    )
    # Who set the current priority: "provisional" (nobody yet), "model" or
    # "operator". Classification may only replace a provisional value.
    priority_source: str = Field(
        default="provisional",
        sa_column=Column(String(20), nullable=False, server_default="provisional"),
    )
    # The intent currently in force — the model's prediction until a human
    # corrects it, at which point this becomes the corrected value.
    current_intent: str | None = Field(
        default=None,
        sa_column=Column(String(100), nullable=True),
    )

    assigned_agent_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )

    source: str = Field(
        default="api",
        sa_column=Column(String(40), nullable=False, server_default="api"),
    )
    external_ref: str | None = Field(
        default=None,
        sa_column=Column(String(128), nullable=True, unique=True),
    )

    sla_deadline: datetime = Field(sa_column=timestamp_column(default_now=False))
    first_response_at: datetime | None = Field(
        default=None,
        sa_column=timestamp_column(nullable=True, default_now=False),
    )
    resolved_at: datetime | None = Field(
        default=None,
        sa_column=timestamp_column(nullable=True, default_now=False),
    )

    created_at: datetime = Field(sa_column=timestamp_column())
    updated_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(
            DateTime(timezone=True),
            nullable=False,
            server_default=func.now(),
            onupdate=utcnow,
        ),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Ticket(id={self.id}, status={self.status}, priority={self.priority})"


class Prediction(SQLModel, table=True):
    """An immutable model output.

    Rows are never updated. A human correction is recorded as a `TicketEvent`
    of type `prediction_overridden`, which points back at this row. That pairing
    is what makes the correction usable as future training data.
    """

    __tablename__ = "predictions"
    __table_args__ = (
        # One prediction per ticket per model version. This makes a re-delivered
        # RQ job a no-op at the database level rather than only in application code.
        UniqueConstraint("ticket_id", "model_version", name="uq_predictions_ticket_model"),
        Index("ix_predictions_intent", "predicted_intent"),
    )

    id: uuid.UUID = Field(sa_column=uuid_primary_key())
    ticket_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    predicted_intent: str = Field(sa_column=Column(String(100), nullable=False))
    confidence: float = Field(sa_column=Column(Float, nullable=False))
    # Runner-up intent and its score: useful for reviewers when the model is unsure.
    runner_up_intent: str | None = Field(
        default=None, sa_column=Column(String(100), nullable=True)
    )
    runner_up_confidence: float | None = Field(
        default=None, sa_column=Column(Float, nullable=True)
    )
    is_low_confidence: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default=text("false")),
    )
    model_version: str = Field(sa_column=Column(String(64), nullable=False))
    created_at: datetime = Field(sa_column=timestamp_column())


class TicketEvent(SQLModel, table=True):
    """Append-only audit trail.

    Written in the same transaction as the state change it describes. Nothing in
    the application updates or deletes a row here.
    """

    __tablename__ = "ticket_events"
    __table_args__ = (Index("ix_ticket_events_ticket_created", "ticket_id", "created_at"),)

    id: uuid.UUID = Field(sa_column=uuid_primary_key())
    ticket_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=False,
        ),
    )
    actor_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    event_type: TicketEventType = Field(
        sa_column=Column(String(40), nullable=False, index=True),
    )
    payload: dict[str, Any] = Field(default_factory=dict, sa_column=jsonb_column(default={}))
    created_at: datetime = Field(sa_column=timestamp_column())


class Assignment(SQLModel, table=True):
    """Assignment history.

    The current owner also lives on `Ticket.assigned_agent_id` so the common
    query does not need a join; this table preserves who held it and when.
    """

    __tablename__ = "assignments"
    __table_args__ = (Index("ix_assignments_ticket_assigned_at", "ticket_id", "assigned_at"),)

    id: uuid.UUID = Field(sa_column=uuid_primary_key())
    ticket_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    agent_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )
    assigned_by_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    assigned_at: datetime = Field(default_factory=utcnow, sa_column=timestamp_column())
    unassigned_at: datetime | None = Field(
        default=None,
        sa_column=timestamp_column(nullable=True, default_now=False),
    )


class TicketAttachment(SQLModel, table=True):
    """A file attached to a ticket.

    Only the storage coordinates live here — never the bytes and never a
    user-supplied path. `storage_key` is generated (`{ticket_id}/{random}`) and
    is what the storage backend resolves, so a malicious filename cannot reach
    the filesystem.
    """

    __tablename__ = "ticket_attachments"
    __table_args__ = (Index("ix_ticket_attachments_ticket", "ticket_id", "created_at"),)

    id: uuid.UUID = Field(sa_column=uuid_primary_key())
    ticket_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("tickets.id", ondelete="CASCADE"),
            nullable=False,
        ),
    )
    filename: str = Field(sa_column=Column(String(255), nullable=False))
    content_type: str = Field(sa_column=Column(String(120), nullable=False))
    size_bytes: int = Field(sa_column=Column(Integer, nullable=False))
    storage_key: str = Field(
        sa_column=Column(String(512), nullable=False, unique=True),
    )
    storage_backend: str = Field(sa_column=Column(String(20), nullable=False))
    uploaded_by_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    created_at: datetime = Field(sa_column=timestamp_column())
