"""Request and response models.

These are the API's public contract. They are deliberately separate from the
SQLModel table classes: the tables carry relationships and columns the API
should not expose, and the contract needs computed fields (SLA state, for
example) that have no column of their own.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Generic, TypeVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models.enums import (
    Priority,
    SLAStatus,
    TicketEventType,
    TicketStatus,
    UserRole,
)

T = TypeVar("T")


class APIModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(APIModel, Generic[T]):
    """Offset pagination envelope."""

    items: list[T]
    total: int
    limit: int
    offset: int


class Message(APIModel):
    detail: str


# --------------------------------------------------------------------- users


class UserRead(APIModel):
    id: UUID
    name: str
    email: EmailStr
    role: UserRole
    is_active: bool
    created_at: datetime


class UserCreate(APIModel):
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    role: UserRole = UserRole.AGENT


class UserUpdate(APIModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    role: UserRole | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=10, max_length=128)


class RegisterRequest(APIModel):
    """Public self-registration.

    Deliberately has no `role` field: a registration request can only ever
    produce an agent. Elevated roles are provisioned by an admin, so nobody can
    promote themselves by editing a request body.
    """

    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)


# ---------------------------------------------------------------------- auth


class TokenResponse(APIModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserRead


class RefreshRequest(APIModel):
    refresh_token: str


class LoginRequest(APIModel):
    email: EmailStr
    password: str


# ----------------------------------------------------------------- prediction


class PredictionRead(APIModel):
    id: UUID
    predicted_intent: str
    confidence: float
    runner_up_intent: str | None
    runner_up_confidence: float | None
    is_low_confidence: bool
    model_version: str
    created_at: datetime


class SlaState(APIModel):
    status: SLAStatus
    deadline: datetime
    minutes_remaining: int
    """Negative once the deadline has passed."""
    policy_minutes: int


# -------------------------------------------------------------- classification


class PredictRequest(APIModel):
    message: str = Field(min_length=1, max_length=10_000)


class PredictResponse(APIModel):
    """Result of a stateless classification.

    `predicted_intent` is null when the model is not confident enough for its
    output to be acted on. `suggested_intent` carries the best guess either way,
    explicitly labelled as a suggestion — the distinction between "the system
    decided" and "the system guessed" is the point of the endpoint.
    """

    predicted_intent: str | None
    suggested_intent: str
    confidence: float
    runner_up_intent: str | None
    runner_up_confidence: float | None
    model_version: str
    review_required: bool
    threshold: float


# -------------------------------------------------------------------- tickets


class AttachmentRead(APIModel):
    id: UUID
    ticket_id: UUID
    filename: str
    content_type: str
    size_bytes: int
    uploaded_by_id: UUID | None
    created_at: datetime


class TicketCreate(APIModel):
    customer_id: str = Field(min_length=1, max_length=64)
    subject: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1, max_length=10_000)
    priority: Priority | None = Field(
        default=None,
        description=(
            "Optional operator-specified priority. When omitted the priority is "
            "derived from the model's intent recommendation."
        ),
    )
    source: str = Field(default="api", max_length=40)


class TicketUpdate(APIModel):
    subject: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, min_length=1, max_length=10_000)
    priority: Priority | None = None
    status: TicketStatus | None = None
    current_intent: str | None = Field(default=None, max_length=100)


class TicketRead(APIModel):
    id: UUID
    customer_id: str
    subject: str
    description: str
    priority: Priority
    status: TicketStatus
    ai_suggested_priority: str | None
    current_intent: str | None
    assigned_agent_id: UUID | None
    source: str
    external_ref: str | None
    sla_deadline: datetime
    first_response_at: datetime | None
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime
    sla: SlaState


class TicketEventRead(APIModel):
    id: UUID
    ticket_id: UUID
    actor_id: UUID | None
    event_type: TicketEventType
    payload: dict[str, Any]
    created_at: datetime


class TicketDetail(TicketRead):
    prediction: PredictionRead | None
    events: list[TicketEventRead]
    attachments: list[AttachmentRead]
    is_overridden: bool
    """True when a human has corrected the model's intent or priority."""


class AssignRequest(APIModel):
    agent_id: UUID


class FeedbackRequest(APIModel):
    """A human correction of the model's output.

    Every field is optional, but at least one must be present — a no-op feedback
    call would pollute the audit trail with an event that changed nothing.
    """

    corrected_intent: str | None = Field(default=None, max_length=100)
    corrected_priority: Priority | None = None
    reason: str | None = Field(default=None, max_length=2000)


# ------------------------------------------------------------------ analytics


class StatusCount(APIModel):
    status: TicketStatus
    count: int


class PriorityCount(APIModel):
    priority: Priority
    count: int


class IntentCount(APIModel):
    intent: str
    count: int


class DayCount(APIModel):
    date: str
    """ISO date (YYYY-MM-DD), UTC."""
    count: int


class SummaryResponse(APIModel):
    total_tickets: int
    open_tickets: int
    unresolved_low_confidence: int
    """Tickets the model was unsure about that no human has reviewed yet."""
    by_status: list[StatusCount]
    by_priority: list[PriorityCount]
    top_intents: list[IntentCount]
    volume_by_day: list[DayCount]
    """Ticket creation volume for the trailing 14 days, including empty days."""
    average_resolution_minutes: float | None
    override_rate: float
    """Share of classified tickets a human corrected. The honest measure of model fit."""
    predictions_last_24h: int
    generated_at: datetime


class SlaPriorityBreakdown(APIModel):
    priority: Priority
    open_tickets: int
    breached: int
    at_risk: int
    compliance_rate: float
    """Share of closed tickets that met their deadline."""


class SlaResponse(APIModel):
    open_tickets: int
    breached_tickets: int
    at_risk_tickets: int
    met_tickets: int
    compliance_rate: float
    by_priority: list[SlaPriorityBreakdown]
    generated_at: datetime


# ------------------------------------------------------------------- webhooks


class CRMWebhookPayload(APIModel):
    """Inbound ticket event from the external CRM simulator."""

    event_id: str = Field(
        min_length=1,
        max_length=128,
        description="Producer-assigned idempotency key. Redeliveries must reuse it.",
    )
    event_type: str = Field(default="ticket.created", max_length=60)
    occurred_at: datetime | None = None
    ticket: CRMWebhookTicket


class CRMWebhookTicket(APIModel):
    customer_id: str = Field(min_length=1, max_length=64)
    subject: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1, max_length=10_000)
    external_ref: str | None = Field(default=None, max_length=128)
    priority: Priority | None = None


CRMWebhookPayload.model_rebuild()


class WebhookAccepted(APIModel):
    accepted: bool
    duplicate: bool
    """True when this delivery reused an event id seen before."""
    ticket_id: UUID | None
    status: str


class HealthResponse(APIModel):
    status: str
    database: str
    redis: str
    model: str
    version: str
