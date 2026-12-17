"""Human correction of the model's output.

The rule under test: a correction is recorded *next to* the prediction, never
over it. If the original prediction can be mutated, the reviewed-pair training
data this system is supposed to accumulate stops being trustworthy.
"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.models.ticket import Prediction
from app.models.user import User
from tests.conftest import create_ticket


def snapshot(prediction: Prediction) -> dict:
    return {
        "id": prediction.id,
        "predicted_intent": prediction.predicted_intent,
        "confidence": prediction.confidence,
        "runner_up_intent": prediction.runner_up_intent,
        "is_low_confidence": prediction.is_low_confidence,
        "model_version": prediction.model_version,
        "created_at": prediction.created_at,
    }


def test_correcting_the_intent_leaves_the_prediction_intact(
    client: TestClient, session: Session, agent_headers: dict[str, str]
) -> None:
    created = create_ticket(client, agent_headers)
    ticket_id = uuid.UUID(created["id"])

    original = session.exec(
        select(Prediction).where(Prediction.ticket_id == ticket_id)
    ).one()
    before = snapshot(original)

    response = client.post(
        f"/api/v1/tickets/{created['id']}/feedback",
        headers=agent_headers,
        json={
            "corrected_intent": "declined_card_payment",
            "reason": "Customer clarified it was a declined payment, not a lost card.",
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["current_intent"] == "declined_card_payment"

    session.expire_all()
    after = snapshot(
        session.exec(select(Prediction).where(Prediction.ticket_id == ticket_id)).one()
    )

    assert after == before, "the original prediction must never be mutated"


def test_correction_is_recorded_as_an_event_with_both_values(
    client: TestClient, agent_headers: dict[str, str]
) -> None:
    created = create_ticket(client, agent_headers)

    client.post(
        f"/api/v1/tickets/{created['id']}/feedback",
        headers=agent_headers,
        json={"corrected_intent": "declined_card_payment", "reason": "Clarified with customer"},
    )

    detail = client.get(f"/api/v1/tickets/{created['id']}", headers=agent_headers).json()

    assert detail["is_overridden"] is True

    corrections = [
        event for event in detail["events"] if event["event_type"] == "prediction_overridden"
    ]
    assert len(corrections) == 1

    payload = corrections[0]["payload"]
    assert payload["predicted_intent"] == "lost_or_stolen_card"
    assert payload["corrected_intent"] == "declined_card_payment"
    assert payload["prediction_id"] == detail["prediction"]["id"]
    assert payload["model_version"] == "test-model-v1"
    # The confidence the model had is preserved alongside the correction, which
    # is what makes the pair useful for later retraining.
    assert payload["predicted_confidence"] == detail["prediction"]["confidence"]


def test_priority_correction_updates_deadline_and_records_original(
    client: TestClient, supervisor_headers: dict[str, str]
) -> None:
    created = client.post(
        "/api/v1/tickets",
        headers=supervisor_headers,
        json={
            "customer_id": "cust-9",
            "subject": "Exchange rate question",
            "description": "What rate are you using for euros today?",
        },
    ).json()

    response = client.post(
        f"/api/v1/tickets/{created['id']}/feedback",
        headers=supervisor_headers,
        json={"corrected_priority": "urgent", "reason": "Regulatory deadline"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["priority"] == "urgent"
    assert body["sla"]["policy_minutes"] == 60

    detail = client.get(f"/api/v1/tickets/{created['id']}", headers=supervisor_headers).json()
    correction = next(
        event for event in detail["events"] if event["event_type"] == "prediction_overridden"
    )
    assert correction["payload"]["corrected_priority"] == "urgent"


def test_empty_feedback_is_rejected(
    client: TestClient, agent_headers: dict[str, str]
) -> None:
    created = create_ticket(client, agent_headers)

    response = client.post(
        f"/api/v1/tickets/{created['id']}/feedback",
        headers=agent_headers,
        json={},
    )

    assert response.status_code == 422
    assert "no-op" in response.json()["detail"]


def test_agent_cannot_review_another_agents_ticket(
    client: TestClient,
    supervisor_headers: dict[str, str],
    agent_headers: dict[str, str],
    other_agent: User,
) -> None:
    created = create_ticket(client, supervisor_headers)
    client.post(
        f"/api/v1/tickets/{created['id']}/assign",
        headers=supervisor_headers,
        json={"agent_id": str(other_agent.id)},
    )

    response = client.post(
        f"/api/v1/tickets/{created['id']}/feedback",
        headers=agent_headers,
        json={"corrected_intent": "top_up_failed"},
    )

    assert response.status_code == 403


def test_review_marks_a_new_ticket_as_triaged(
    client: TestClient, session: Session, supervisor_headers: dict[str, str]
) -> None:
    """A human looking at a ticket is itself a triage decision."""
    from app.models.enums import TicketStatus
    from app.models.ticket import Ticket

    created = create_ticket(client, supervisor_headers)
    ticket_id = uuid.UUID(created["id"])

    # Force the ticket back to `new`, simulating one that arrived before any
    # classification ran.
    ticket = session.get(Ticket, ticket_id)
    assert ticket is not None
    ticket.status = TicketStatus.NEW.value
    session.add(ticket)
    session.commit()

    client.post(
        f"/api/v1/tickets/{created['id']}/feedback",
        headers=supervisor_headers,
        json={"corrected_intent": "top_up_failed"},
    )

    session.expire_all()
    refreshed = session.get(Ticket, ticket_id)
    assert refreshed is not None
    assert refreshed.status == TicketStatus.TRIAGED.value
