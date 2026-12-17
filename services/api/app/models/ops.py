"""Operational tables: SLA policy and inbound integration bookkeeping."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Column, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlmodel import Field, SQLModel

from app.models.base import jsonb_column, timestamp_column, uuid_primary_key
from app.models.enums import IntegrationEventStatus, Priority


class SlaPolicy(SQLModel, table=True):
    """Response window per priority.

    Edited through a migration or the seed script rather than the API: changing
    an SLA target is an operational decision, not an everyday action.
    """

    __tablename__ = "sla_policies"

    id: uuid.UUID = Field(sa_column=uuid_primary_key())
    priority: Priority = Field(
        sa_column=Column(String(20), nullable=False, unique=True),
    )
    response_deadline_minutes: int = Field(
        sa_column=Column(Integer, nullable=False),
    )
    # Fraction of the window that must remain before a ticket is flagged at risk.
    # 0.25 means "the last quarter of the window".
    at_risk_fraction: float = Field(
        default=0.25,
        sa_column=Column(Float, nullable=False, server_default="0.25"),
    )
    description: str | None = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )
    created_at: datetime = Field(sa_column=timestamp_column())


class IntegrationEvent(SQLModel, table=True):
    """One row per inbound webhook delivery attempt.

    `external_event_id` is UNIQUE and is the idempotency key: the webhook handler
    inserts this row *first* and treats a unique violation as "already seen".
    Checking before inserting would race under concurrent redelivery.
    """

    __tablename__ = "integration_events"
    __table_args__ = (Index("ix_integration_events_status", "status", "received_at"),)

    id: uuid.UUID = Field(sa_column=uuid_primary_key())
    external_event_id: str = Field(
        sa_column=Column(String(128), nullable=False, unique=True),
    )
    source: str = Field(sa_column=Column(String(40), nullable=False))
    event_type: str = Field(sa_column=Column(String(60), nullable=False))
    status: IntegrationEventStatus = Field(
        default=IntegrationEventStatus.RECEIVED,
        sa_column=Column(String(20), nullable=False),
    )
    payload: dict[str, Any] = Field(default_factory=dict, sa_column=jsonb_column(default={}))
    error: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    # Set when processing produced a ticket, so a replayed delivery can report
    # the same outcome instead of creating a second ticket.
    ticket_id: uuid.UUID | None = Field(
        default=None,
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("tickets.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    received_at: datetime = Field(sa_column=timestamp_column())
    processed_at: datetime | None = Field(
        default=None,
        sa_column=timestamp_column(nullable=True, default_now=False),
    )
