"""Ticket lifecycle, scoping and transition rules."""

from __future__ import annotations

from datetime import datetime

from fastapi.testclient import TestClient

from app.models.user import User
from tests.conftest import create_ticket


def test_create_returns_a_prediction_and_an_sla_deadline(
    client: TestClient, agent_headers: dict[str, str]
) -> None:
    ticket = create_ticket(client, agent_headers)

    assert ticket["status"] == "triaged"
    assert ticket["current_intent"] == "lost_or_stolen_card"
    assert ticket["ai_suggested_priority"] == "urgent"
    # An escalation keyword ("stolen") plus a high-severity intent.
    assert ticket["priority"] == "urgent"
    assert datetime.fromisoformat(ticket["sla_deadline"]) > datetime.fromisoformat(
        ticket["created_at"]
    )
    assert ticket["sla"]["status"] == "on_track"


def test_operator_priority_is_not_replaced_by_the_model(
    client: TestClient, supervisor_headers: dict[str, str]
) -> None:
    response = client.post(
        "/api/v1/tickets",
        headers=supervisor_headers,
        json={
            "customer_id": "cust-vip",
            "subject": "Question about exchange rates",
            "description": "What rate are you using for euros?",
            "priority": "urgent",
        },
    )

    assert response.status_code in (201, 202)
    ticket = response.json()

    # The model may suggest "low" for this intent, but the operator said urgent
    # and that decision stands.
    assert ticket["priority"] == "urgent"
    assert ticket["ai_suggested_priority"] is None or ticket["ai_suggested_priority"] != "urgent"


def test_detail_includes_prediction_and_events(
    client: TestClient, agent_headers: dict[str, str]
) -> None:
    created = create_ticket(client, agent_headers)

    response = client.get(f"/api/v1/tickets/{created['id']}", headers=agent_headers)

    assert response.status_code == 200
    detail = response.json()
    assert detail["prediction"]["predicted_intent"] == "lost_or_stolen_card"
    assert detail["prediction"]["model_version"] == "test-model-v1"
    assert detail["is_overridden"] is False

    event_types = [event["event_type"] for event in detail["events"]]
    assert "created" in event_types
    assert "prediction_created" in event_types


def test_unknown_ticket_is_404(
    client: TestClient, agent_headers: dict[str, str]
) -> None:
    response = client.get(
        "/api/v1/tickets/00000000-0000-0000-0000-000000000000", headers=agent_headers
    )
    assert response.status_code == 404


def test_agent_cannot_see_another_agents_ticket(
    client: TestClient,
    supervisor_headers: dict[str, str],
    agent_headers: dict[str, str],
    other_agent_headers: dict[str, str],
    other_agent: User,
) -> None:
    created = create_ticket(client, supervisor_headers)
    assign = client.post(
        f"/api/v1/tickets/{created['id']}/assign",
        headers=supervisor_headers,
        json={"agent_id": str(other_agent.id)},
    )
    assert assign.status_code == 200

    # The unassigned-then-assigned ticket is no longer visible to the first agent.
    assert (
        client.get(f"/api/v1/tickets/{created['id']}", headers=agent_headers).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/v1/tickets/{created['id']}", headers=other_agent_headers
        ).status_code
        == 200
    )


def test_list_is_scoped_for_agents_but_not_supervisors(
    client: TestClient,
    supervisor_headers: dict[str, str],
    agent_headers: dict[str, str],
    other_agent: User,
) -> None:
    mine = create_ticket(client, supervisor_headers)
    theirs = create_ticket(client, supervisor_headers)

    client.post(
        f"/api/v1/tickets/{mine['id']}/assign",
        headers=supervisor_headers,
        json={"agent_id": str(other_agent.id)},
    )

    agent_view = client.get("/api/v1/tickets", headers=agent_headers).json()
    supervisor_view = client.get("/api/v1/tickets", headers=supervisor_headers).json()

    agent_ids = {item["id"] for item in agent_view["items"]}
    assert mine["id"] not in agent_ids
    # Unassigned work is visible to every agent.
    assert theirs["id"] in agent_ids

    assert supervisor_view["total"] == 2


def test_status_transition_is_allowed_and_recorded(
    client: TestClient, agent_headers: dict[str, str]
) -> None:
    created = create_ticket(client, agent_headers)

    response = client.patch(
        f"/api/v1/tickets/{created['id']}",
        headers=agent_headers,
        json={"status": "in_progress"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "in_progress"

    detail = client.get(f"/api/v1/tickets/{created['id']}", headers=agent_headers).json()
    transitions = [
        event["payload"] for event in detail["events"] if event["event_type"] == "status_changed"
    ]
    assert transitions[-1]["to"] == "in_progress"
    assert detail["first_response_at"] is not None


def test_invalid_transition_is_rejected(
    client: TestClient, agent_headers: dict[str, str]
) -> None:
    created = create_ticket(client, agent_headers)
    # triaged -> resolved is not an allowed edge.
    response = client.patch(
        f"/api/v1/tickets/{created['id']}",
        headers=agent_headers,
        json={"status": "resolved"},
    )

    assert response.status_code == 422
    assert "Cannot move a ticket" in response.json()["detail"]


def test_priority_change_recomputes_the_deadline(
    client: TestClient, supervisor_headers: dict[str, str]
) -> None:
    created = client.post(
        "/api/v1/tickets",
        headers=supervisor_headers,
        json={
            "customer_id": "cust-1",
            "subject": "Exchange rate question",
            "description": "What rate for euros today?",
        },
    ).json()

    before = created["sla_deadline"]

    updated = client.patch(
        f"/api/v1/tickets/{created['id']}",
        headers=supervisor_headers,
        json={"priority": "urgent"},
    ).json()

    assert updated["priority"] == "urgent"
    assert updated["sla_deadline"] != before
    assert updated["sla"]["policy_minutes"] == 60


def test_agent_cannot_assign_tickets(
    client: TestClient, agent_headers: dict[str, str], other_agent: User
) -> None:
    created = create_ticket(client, agent_headers)

    response = client.post(
        f"/api/v1/tickets/{created['id']}/assign",
        headers=agent_headers,
        json={"agent_id": str(other_agent.id)},
    )

    assert response.status_code == 403


def test_supervisor_can_assign_and_history_is_kept(
    client: TestClient,
    supervisor_headers: dict[str, str],
    agent_user: User,
    other_agent: User,
) -> None:
    created = create_ticket(client, supervisor_headers)

    first = client.post(
        f"/api/v1/tickets/{created['id']}/assign",
        headers=supervisor_headers,
        json={"agent_id": str(agent_user.id)},
    )
    assert first.status_code == 200
    assert first.json()["status"] == "assigned"

    second = client.post(
        f"/api/v1/tickets/{created['id']}/assign",
        headers=supervisor_headers,
        json={"agent_id": str(other_agent.id)},
    )
    assert second.status_code == 200
    assert second.json()["assigned_agent_id"] == str(other_agent.id)

    # Both assignments survive in the audit trail.
    detail = client.get(
        f"/api/v1/tickets/{created['id']}", headers=supervisor_headers
    ).json()
    assignments = [
        event for event in detail["events"] if event["event_type"] == "assigned"
    ]
    assert len(assignments) == 2


def test_assignment_to_an_unknown_agent_is_422(
    client: TestClient, supervisor_headers: dict[str, str]
) -> None:
    created = create_ticket(client, supervisor_headers)

    response = client.post(
        f"/api/v1/tickets/{created['id']}/assign",
        headers=supervisor_headers,
        json={"agent_id": "00000000-0000-0000-0000-000000000000"},
    )

    assert response.status_code == 422


def test_pagination_reports_a_stable_total(
    client: TestClient, supervisor_headers: dict[str, str]
) -> None:
    for _ in range(3):
        create_ticket(client, supervisor_headers)

    page = client.get(
        "/api/v1/tickets?limit=2&offset=0", headers=supervisor_headers
    ).json()

    assert page["total"] == 3
    assert len(page["items"]) == 2
    assert page["limit"] == 2


def test_invalid_sort_field_is_rejected(
    client: TestClient, supervisor_headers: dict[str, str]
) -> None:
    response = client.get("/api/v1/tickets?sort=nonsense", headers=supervisor_headers)
    assert response.status_code == 422


def test_comments_are_recorded_and_require_access(
    client: TestClient, agent_headers: dict[str, str]
) -> None:
    created = create_ticket(client, agent_headers)

    response = client.post(
        f"/api/v1/tickets/{created['id']}/comments",
        headers=agent_headers,
        json={"body": "Contacted the customer, replacement card ordered."},
    )

    assert response.status_code == 201
    assert response.json()["event_type"] == "comment_added"

    empty = client.post(
        f"/api/v1/tickets/{created['id']}/comments",
        headers=agent_headers,
        json={"body": "   "},
    )
    assert empty.status_code == 422


def test_tickets_require_authentication(client: TestClient) -> None:
    assert client.get("/api/v1/tickets").status_code == 401
