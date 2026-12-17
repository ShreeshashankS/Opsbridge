"""Analytics aggregates and their access rules."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import create_ticket


def test_analytics_require_a_supervisor_role(
    client: TestClient, agent_headers: dict[str, str]
) -> None:
    assert client.get("/api/v1/analytics/summary", headers=agent_headers).status_code == 403
    assert client.get("/api/v1/analytics/sla", headers=agent_headers).status_code == 403


def test_analytics_require_authentication(client: TestClient) -> None:
    assert client.get("/api/v1/analytics/summary").status_code == 401


def test_summary_counts_tickets_and_exposes_a_continuous_series(
    client: TestClient, supervisor_headers: dict[str, str]
) -> None:
    create_ticket(client, supervisor_headers)
    create_ticket(client, supervisor_headers)

    response = client.get("/api/v1/analytics/summary", headers=supervisor_headers)

    assert response.status_code == 200
    body = response.json()

    assert body["total_tickets"] == 2
    assert body["open_tickets"] == 2

    # A time series with holes is misleading, so empty days are filled with zero.
    assert len(body["volume_by_day"]) == 14
    assert sum(day["count"] for day in body["volume_by_day"]) == 2
    assert body["volume_by_day"][-1]["count"] == 2

    intents = {entry["intent"] for entry in body["top_intents"]}
    assert "lost_or_stolen_card" in intents


def test_override_rate_reflects_a_review(
    client: TestClient, supervisor_headers: dict[str, str]
) -> None:
    created = create_ticket(client, supervisor_headers)

    before = client.get("/api/v1/analytics/summary", headers=supervisor_headers).json()
    assert before["override_rate"] == 0.0

    client.post(
        f"/api/v1/tickets/{created['id']}/feedback",
        headers=supervisor_headers,
        json={"corrected_intent": "top_up_failed"},
    )

    after = client.get("/api/v1/analytics/summary", headers=supervisor_headers).json()
    assert after["override_rate"] == 1.0


def test_low_confidence_backlog_shrinks_after_review(
    client: TestClient, supervisor_headers: dict[str, str], monkeypatch
) -> None:
    """The review backlog is the operational cost of the human-in-the-loop rule."""
    # Force every prediction to be low-confidence for this test.
    monkeypatch.setenv("CONFIDENCE_THRESHOLD", "1.0")
    from classifier.predictor import reset_predictor

    reset_predictor()

    try:
        created = create_ticket(client, supervisor_headers)

        waiting = client.get("/api/v1/analytics/summary", headers=supervisor_headers).json()
        assert waiting["unresolved_low_confidence"] == 1

        # Reviewing the ticket takes it out of the backlog without changing the
        # stored prediction.
        client.post(
            f"/api/v1/tickets/{created['id']}/feedback",
            headers=supervisor_headers,
            json={"corrected_intent": "top_up_failed"},
        )

        after = client.get("/api/v1/analytics/summary", headers=supervisor_headers).json()
        assert after["unresolved_low_confidence"] == 0
    finally:
        monkeypatch.delenv("CONFIDENCE_THRESHOLD", raising=False)
        reset_predictor()


def test_sla_report_shape(client: TestClient, supervisor_headers: dict[str, str]) -> None:
    create_ticket(client, supervisor_headers)

    response = client.get("/api/v1/analytics/sla", headers=supervisor_headers)

    assert response.status_code == 200
    body = response.json()

    assert body["open_tickets"] == 1
    assert body["breached_tickets"] == 0
    assert body["at_risk_tickets"] == 0
    assert body["compliance_rate"] == 0.0  # nothing closed yet
    assert isinstance(body["by_priority"], list)

    urgent = next(
        (entry for entry in body["by_priority"] if entry["priority"] == "urgent"), None
    )
    assert urgent is not None
    assert urgent["open_tickets"] == 1


def test_classification_service_is_idempotent(
    client: TestClient, supervisor_headers: dict[str, str], session
) -> None:
    """Running the worker job twice must not create a second prediction."""
    import uuid as uuid_module

    from sqlalchemy import func
    from sqlmodel import select

    from app.models.ticket import Prediction
    from app.services.classification_service import apply_prediction

    created = create_ticket(client, supervisor_headers)
    before = int(session.exec(select(func.count()).select_from(Prediction)).one())
    assert before == 1

    apply_prediction(session, uuid_module.UUID(created["id"]))

    after = int(session.exec(select(func.count()).select_from(Prediction)).one())
    assert after == 1
