"""Controlled vocabularies shared by the API and the worker.

These are `str` enums on purpose: a `Priority.URGENT` instance *is* the string
"urgent", so it can be stored in a plain VARCHAR column and compared directly
against values read back from the database, while still giving type safety in
Python.
"""

from __future__ import annotations

from enum import Enum


class UserRole(str, Enum):
    AGENT = "agent"
    SUPERVISOR = "supervisor"
    ADMIN = "admin"


class Priority(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


class TicketStatus(str, Enum):
    NEW = "new"
    """Received, no prediction yet."""

    TRIAGED = "triaged"
    """Classified and awaiting a human decision. Low-confidence predictions park here."""

    ASSIGNED = "assigned"
    IN_PROGRESS = "in_progress"
    WAITING_CUSTOMER = "waiting_customer"
    RESOLVED = "resolved"
    CLOSED = "closed"


class TicketEventType(str, Enum):
    CREATED = "created"
    UPDATED = "updated"
    STATUS_CHANGED = "status_changed"
    ASSIGNED = "assigned"
    UNASSIGNED = "unassigned"
    PREDICTION_CREATED = "prediction_created"
    PREDICTION_OVERRIDDEN = "prediction_overridden"
    COMMENT_ADDED = "comment_added"
    ATTACHMENT_ADDED = "attachment_added"
    SLA_BREACHED = "sla_breached"
    SLA_AT_RISK = "sla_at_risk"


class SLAStatus(str, Enum):
    MET = "met"
    ON_TRACK = "on_track"
    AT_RISK = "at_risk"
    BREACHED = "breached"


class IntegrationEventStatus(str, Enum):
    RECEIVED = "received"
    PROCESSED = "processed"
    FAILED = "failed"


# Higher rank wins when two sources disagree about priority. Used by the
# escalation rules so a keyword can raise urgency but never lower it.
PRIORITY_RANK: dict[str, int] = {
    Priority.LOW.value: 0,
    Priority.MEDIUM.value: 1,
    Priority.HIGH.value: 2,
    Priority.URGENT.value: 3,
}


def max_priority(*candidates: str | None) -> Priority:
    """Return the highest-priority value among the candidates."""
    best = Priority.LOW
    for candidate in candidates:
        if candidate is None:
            continue
        if PRIORITY_RANK.get(candidate, -1) > PRIORITY_RANK[best.value]:
            best = Priority(candidate)
    return best


# States in which a ticket still owes the customer a response.
OPEN_STATUSES: frozenset[str] = frozenset(
    {
        TicketStatus.NEW.value,
        TicketStatus.TRIAGED.value,
        TicketStatus.ASSIGNED.value,
        TicketStatus.IN_PROGRESS.value,
        TicketStatus.WAITING_CUSTOMER.value,
    }
)

TERMINAL_STATUSES: frozenset[str] = frozenset(
    {TicketStatus.RESOLVED.value, TicketStatus.CLOSED.value}
)
