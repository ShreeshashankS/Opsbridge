"""The classification endpoint and its uncertainty contract."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.models.user import User
from classifier import ModelUnavailableError


def test_predict_requires_authentication(client: TestClient) -> None:
    response = client.post("/api/v1/predict", json={"message": "my card was stolen"})
    assert response.status_code == 401


def test_predict_returns_an_intent_when_confident(
    client: TestClient, agent_headers: dict[str, str]
) -> None:
    response = client.post(
        "/api/v1/predict",
        headers=agent_headers,
        json={"message": "I lost my card yesterday and need it blocked"},
    )

    assert response.status_code == 200, response.text
    body = response.json()

    assert body["predicted_intent"] == "lost_or_stolen_card"
    assert body["suggested_intent"] == "lost_or_stolen_card"
    assert body["review_required"] is False
    assert 0.0 <= body["confidence"] <= 1.0
    assert body["model_version"] == "test-model-v1"


def test_predict_declines_when_uncertain(
    client: TestClient, agent_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The endpoint must withhold the recommendation, not merely flag it."""
    from classifier.predictor import reset_predictor

    # Threshold 1.0 makes every probability "uncertain" without needing a
    # specially ambiguous message.
    monkeypatch.setenv("CONFIDENCE_THRESHOLD", "1.0")
    reset_predictor()

    try:
        response = client.post(
            "/api/v1/predict",
            headers=agent_headers,
            json={"message": "I lost my card yesterday and need it blocked"},
        )

        assert response.status_code == 200
        body = response.json()

        assert body["predicted_intent"] is None
        assert body["review_required"] is True
        # The best guess is still available, clearly separate from a decision.
        assert body["suggested_intent"]
        assert body["threshold"] == 1.0
    finally:
        monkeypatch.delenv("CONFIDENCE_THRESHOLD", raising=False)
        reset_predictor()


def test_predict_rejects_an_empty_message(
    client: TestClient, agent_headers: dict[str, str]
) -> None:
    response = client.post("/api/v1/predict", headers=agent_headers, json={"message": ""})
    assert response.status_code == 422


def test_predict_reports_a_missing_model(
    client: TestClient, agent_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """503, with a message an operator can act on — not a bare 500."""
    import app.api.v1.routers.predict as predict_router

    def unavailable():
        raise ModelUnavailableError("Model artifact not found at /ml/artifacts/model.joblib")

    monkeypatch.setattr(predict_router, "get_predictor", unavailable)

    response = client.post(
        "/api/v1/predict", headers=agent_headers, json={"message": "card stolen"}
    )

    assert response.status_code == 503
    assert "train" in response.json()["detail"].lower()


def test_predict_does_not_create_a_ticket(
    client: TestClient, agent_headers: dict[str, str]
) -> None:
    """Exploratory classification must leave the queue untouched."""
    client.post(
        "/api/v1/predict",
        headers=agent_headers,
        json={"message": "my card was stolen"},
    )

    listing = client.get("/api/v1/tickets", headers=agent_headers).json()
    assert listing["total"] == 0


def test_predict_is_available_to_agents_not_only_supervisors(
    client: TestClient, agent_user: User, agent_headers: dict[str, str]
) -> None:
    """This is the agent's tool, so it must not be gated behind a supervisor role."""
    response = client.post(
        "/api/v1/predict",
        headers=agent_headers,
        json={"message": "what exchange rate are you using for euros"},
    )
    assert response.status_code == 200
