"""Health endpoint."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_health_reports_each_dependency(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()

    assert body["database"] == "ok"
    assert body["model"] == "available"
    assert body["status"] in {"ok", "degraded"}
    assert body["version"]


def test_health_is_not_under_the_api_prefix(client: TestClient) -> None:
    """Load balancers and container healthchecks target /health, not /api/v1/health."""
    assert client.get("/health").status_code == 200
    assert client.get("/api/v1/health").status_code == 404
