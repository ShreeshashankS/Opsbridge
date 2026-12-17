"""SQLModel table definitions.

Importing this package registers every table on `SQLModel.metadata`, which is
what Alembic autogenerate compares against the live database.
"""

from app.models.enums import (
    OPEN_STATUSES,
    PRIORITY_RANK,
    TERMINAL_STATUSES,
    IntegrationEventStatus,
    Priority,
    SLAStatus,
    TicketEventType,
    TicketStatus,
    UserRole,
    max_priority,
)
from app.models.ops import IntegrationEvent, SlaPolicy
from app.models.ticket import Assignment, Prediction, Ticket, TicketAttachment, TicketEvent
from app.models.user import User

__all__ = [
    "OPEN_STATUSES",
    "PRIORITY_RANK",
    "TERMINAL_STATUSES",
    "Assignment",
    "IntegrationEvent",
    "IntegrationEventStatus",
    "Prediction",
    "Priority",
    "SLAStatus",
    "SlaPolicy",
    "Ticket",
    "TicketAttachment",
    "TicketEvent",
    "TicketEventType",
    "TicketStatus",
    "User",
    "UserRole",
    "max_priority",
]
