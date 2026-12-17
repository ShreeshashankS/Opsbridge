"""The RBAC matrix and status transition table, tested without HTTP."""

from __future__ import annotations

import pytest

from app.core.permissions import (
    Permission,
    can_act_on_ticket,
    can_transition,
    can_view_ticket,
    has_permission,
    permissions_for,
)
from app.models.enums import TicketStatus, UserRole
from app.models.ticket import Ticket
from app.models.user import User

ALL_STATUSES = list(TicketStatus)


def user(role: UserRole, *, active: bool = True) -> User:
    return User(
        name="Test",
        email=f"{role.value}@test.opsbridge.dev",
        role=role,
        password_hash="x",
        is_active=active,
    )


def ticket(assigned_to: str | None = None) -> Ticket:
    from datetime import UTC, datetime

    return Ticket(
        customer_id="c1",
        subject="s",
        description="d",
        sla_deadline=datetime(2026, 1, 1, tzinfo=UTC),
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        updated_at=datetime(2026, 1, 1, tzinfo=UTC),
        assigned_agent_id=assigned_to,
    )


def test_agents_cannot_assign_or_read_analytics() -> None:
    agent = user(UserRole.AGENT)

    assert not has_permission(agent, Permission.TICKETS_ASSIGN)
    assert not has_permission(agent, Permission.ANALYTICS_READ)
    assert not has_permission(agent, Permission.USERS_MANAGE)


def test_agents_can_review_predictions() -> None:
    assert has_permission(user(UserRole.AGENT), Permission.PREDICTIONS_OVERRIDE)


def test_supervisors_gain_assignment_and_analytics() -> None:
    supervisor = user(UserRole.SUPERVISOR)

    assert has_permission(supervisor, Permission.TICKETS_ASSIGN)
    assert has_permission(supervisor, Permission.ANALYTICS_READ)
    assert not has_permission(supervisor, Permission.USERS_MANAGE)


def test_admin_holds_every_permission() -> None:
    admin = user(UserRole.ADMIN)
    assert all(has_permission(admin, permission) for permission in Permission)


def test_inactive_users_hold_no_permissions() -> None:
    admin = user(UserRole.ADMIN, active=False)
    assert not has_permission(admin, Permission.TICKETS_READ)


def test_unknown_role_is_denied() -> None:
    assert permissions_for("auditor") == frozenset()


def test_agent_sees_unassigned_and_own_tickets_only() -> None:
    from uuid import uuid4

    agent = user(UserRole.AGENT)
    agent.id = uuid4()

    assert can_view_ticket(agent, ticket(None))
    assert can_view_ticket(agent, ticket(agent.id))
    assert not can_view_ticket(agent, ticket(uuid4()))


def test_supervisor_sees_every_ticket() -> None:
    from uuid import uuid4

    supervisor = user(UserRole.SUPERVISOR)
    assert can_view_ticket(supervisor, ticket(uuid4()))


def test_agent_can_act_on_unassigned_tickets() -> None:
    agent = user(UserRole.AGENT)
    assert can_act_on_ticket(agent, ticket(None))


@pytest.mark.parametrize(
    ("source", "target", "allowed"),
    [
        (TicketStatus.NEW, TicketStatus.TRIAGED, True),
        (TicketStatus.TRIAGED, TicketStatus.ASSIGNED, True),
        (TicketStatus.ASSIGNED, TicketStatus.RESOLVED, True),
        (TicketStatus.RESOLVED, TicketStatus.CLOSED, True),
        (TicketStatus.RESOLVED, TicketStatus.IN_PROGRESS, True),
        (TicketStatus.NEW, TicketStatus.ASSIGNED, False),
        (TicketStatus.TRIAGED, TicketStatus.RESOLVED, False),
        (TicketStatus.CLOSED, TicketStatus.IN_PROGRESS, False),
        (TicketStatus.CLOSED, TicketStatus.CLOSED, False),
    ],
)
def test_transition_matrix(source: TicketStatus, target: TicketStatus, allowed: bool) -> None:
    assert can_transition(source, target) is allowed


def test_every_status_has_a_transition_entry() -> None:
    from app.core.permissions import ALLOWED_TRANSITIONS

    assert set(ALLOWED_TRANSITIONS) == set(ALL_STATUSES)
    assert ALLOWED_TRANSITIONS[TicketStatus.CLOSED] == frozenset()
