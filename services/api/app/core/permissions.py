"""Role-based access control.

The whole matrix lives in this file. Routers ask `require(Permission.X)` and
services ask `can_act_on_ticket(...)`; neither encodes role names itself, so
changing what a supervisor may do is a one-line edit here rather than a hunt
through the routers.
"""

from __future__ import annotations

from enum import Enum

from app.models.enums import OPEN_STATUSES, TicketStatus, UserRole
from app.models.ticket import Ticket
from app.models.user import User


class Permission(str, Enum):
    TICKETS_READ = "tickets:read"
    TICKETS_CREATE = "tickets:create"
    TICKETS_UPDATE = "tickets:update"
    TICKETS_ASSIGN = "tickets:assign"
    TICKETS_CLOSE = "tickets:close"
    PREDICTIONS_OVERRIDE = "predictions:override"
    ANALYTICS_READ = "analytics:read"
    USERS_READ = "users:read"
    USERS_MANAGE = "users:manage"
    INTEGRATIONS_READ = "integrations:read"


_AGENT_PERMISSIONS: frozenset[Permission] = frozenset(
    {
        Permission.TICKETS_READ,
        Permission.TICKETS_CREATE,
        Permission.TICKETS_UPDATE,
        Permission.TICKETS_CLOSE,
        Permission.PREDICTIONS_OVERRIDE,
    }
)

_SUPERVISOR_PERMISSIONS: frozenset[Permission] = _AGENT_PERMISSIONS | {
    Permission.TICKETS_ASSIGN,
    Permission.ANALYTICS_READ,
    Permission.USERS_READ,
    Permission.INTEGRATIONS_READ,
}

_ADMIN_PERMISSIONS: frozenset[Permission] = frozenset(Permission)


ROLE_PERMISSIONS: dict[UserRole, frozenset[Permission]] = {
    UserRole.AGENT: _AGENT_PERMISSIONS,
    UserRole.SUPERVISOR: _SUPERVISOR_PERMISSIONS,
    UserRole.ADMIN: _ADMIN_PERMISSIONS,
}


def permissions_for(role: str | UserRole) -> frozenset[Permission]:
    try:
        return ROLE_PERMISSIONS[UserRole(role)]
    except ValueError:
        # Unknown role in the database means a stale or hand-edited row; deny.
        return frozenset()


def has_permission(user: User, permission: Permission) -> bool:
    return user.is_active and permission in permissions_for(user.role)


def can_view_ticket(user: User, ticket: Ticket) -> bool:
    """Agents see the unassigned queue plus their own work; supervisors see everything."""
    if Permission.TICKETS_READ not in permissions_for(user.role):
        return False
    if user.role in (UserRole.SUPERVISOR, UserRole.ADMIN):
        return True
    return ticket.assigned_agent_id is None or ticket.assigned_agent_id == user.id


def can_act_on_ticket(user: User, ticket: Ticket) -> bool:
    """Can this user modify the ticket (status, comments, prediction feedback)?"""
    if Permission.TICKETS_UPDATE not in permissions_for(user.role):
        return False
    if user.role in (UserRole.SUPERVISOR, UserRole.ADMIN):
        return True
    if ticket.assigned_agent_id is None:
        return True
    return ticket.assigned_agent_id == user.id


def can_override_prediction(user: User, ticket: Ticket) -> bool:
    return Permission.PREDICTIONS_OVERRIDE in permissions_for(user.role) and can_act_on_ticket(
        user, ticket
    )


# --- Status transition rules -------------------------------------------------

# Allowed transitions. Kept explicit rather than "anything goes" so the audit
# trail cannot record a ticket jumping from new straight to closed with no
# triage, which would make the analytics meaningless.
ALLOWED_TRANSITIONS: dict[TicketStatus, frozenset[TicketStatus]] = {
    TicketStatus.NEW: frozenset({TicketStatus.TRIAGED, TicketStatus.IN_PROGRESS, TicketStatus.CLOSED}),
    TicketStatus.TRIAGED: frozenset(
        {TicketStatus.ASSIGNED, TicketStatus.IN_PROGRESS, TicketStatus.CLOSED}
    ),
    TicketStatus.ASSIGNED: frozenset(
        {TicketStatus.IN_PROGRESS, TicketStatus.WAITING_CUSTOMER, TicketStatus.RESOLVED}
    ),
    TicketStatus.IN_PROGRESS: frozenset(
        {TicketStatus.WAITING_CUSTOMER, TicketStatus.RESOLVED, TicketStatus.ASSIGNED}
    ),
    TicketStatus.WAITING_CUSTOMER: frozenset(
        {TicketStatus.IN_PROGRESS, TicketStatus.RESOLVED, TicketStatus.CLOSED}
    ),
    TicketStatus.RESOLVED: frozenset({TicketStatus.CLOSED, TicketStatus.IN_PROGRESS}),
    TicketStatus.CLOSED: frozenset(),
}


def can_transition(current: str | TicketStatus, target: str | TicketStatus) -> bool:
    try:
        return TicketStatus(target) in ALLOWED_TRANSITIONS[TicketStatus(current)]
    except (ValueError, KeyError):
        return False


def is_open(ticket: Ticket) -> bool:
    return ticket.status in OPEN_STATUSES


__all__ = [
    "ALLOWED_TRANSITIONS",
    "ROLE_PERMISSIONS",
    "Permission",
    "can_act_on_ticket",
    "can_override_prediction",
    "can_transition",
    "can_view_ticket",
    "has_permission",
    "is_open",
    "permissions_for",
]
