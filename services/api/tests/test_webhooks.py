"""Webhook ingestion: signature enforcement, idempotency and retry.

These are the tests that matter most for the integration story. The mock CRM
delivers duplicates and transient failures on purpose; if any of this regresses,
the system silently creates double tickets or loses real ones.
"""

from __future__ import annotations

import json
import time
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func
from sqlmodel import Session, select

from app.core.config import settings
from app.integrations.signing import HEADER_NAME, compute_signature
from app.models.enums import IntegrationEventStatus
from app.models.ops import IntegrationEvent
from app.models.ticket import Ticket
from app.services import ticket_service


def sign(raw_body: bytes, *, timestamp: int | None = None) -> dict[str, str]:
    ts = int(timestamp if timestamp is not None else time.time())
    signature = compute_signature(settings.webhook_hmac_secret, ts, raw_body)
    return {HEADER_NAME: f"t={ts},v1={signature}", "content-type": "application/json"}


def payload(*, event_id: str | None = None, external_ref: str | None = None) -> dict:
    return {
        "event_id": event_id or str(uuid.uuid4()),
        "event_type": "ticket.created",
        "ticket": {
            "customer_id": "cust-4711",
            "subject": "My card was stolen",
            "description": "Someone took my card and is spending money.",
            "external_ref": external_ref or f"crm-{uuid.uuid4().hex[:12]}",
        },
    }


def deliver(client: TestClient, body: dict, *, headers: dict[str, str] | None = None):
    raw = json.dumps(body).encode()
    return client.post(
        "/api/v1/webhooks/crm", content=raw, headers=headers or sign(raw)
    )


def count(session: Session, model) -> int:
    return int(session.exec(select(func.count()).select_from(model)).one())


def test_valid_webhook_creates_a_ticket(
    client: TestClient, session: Session
) -> None:
    body = payload()

    response = deliver(client, body)

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["accepted"] is True
    assert result["duplicate"] is False
    assert result["ticket_id"]

    ticket = session.get(Ticket, uuid.UUID(result["ticket_id"]))
    assert ticket is not None
    assert ticket.source == "crm"
    assert ticket.external_ref == body["ticket"]["external_ref"]


def test_duplicate_delivery_returns_the_original_outcome(
    client: TestClient, session: Session
) -> None:
    """The core idempotency guarantee."""
    body = payload()

    first = deliver(client, body)
    second = deliver(client, body)

    assert first.status_code == 200
    assert second.status_code == 200

    first_body = first.json()
    second_body = second.json()

    assert first_body["duplicate"] is False
    assert second_body["duplicate"] is True
    assert second_body["ticket_id"] == first_body["ticket_id"]

    # One ticket, one integration event: the second delivery was absorbed.
    assert count(session, Ticket) == 1
    assert count(session, IntegrationEvent) == 1


def test_duplicate_delivery_by_external_ref_does_not_create_a_second_ticket(
    client: TestClient, session: Session
) -> None:
    """A producer that retries with a fresh event id but the same ticket reference."""
    external_ref = "crm-shared-reference"

    first = deliver(client, payload(external_ref=external_ref))
    second = deliver(client, payload(external_ref=external_ref))

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["duplicate"] is True
    assert second.json()["ticket_id"] == first.json()["ticket_id"]
    assert count(session, Ticket) == 1


def test_missing_signature_is_rejected(
    client: TestClient, session: Session
) -> None:
    raw = json.dumps(payload()).encode()

    response = client.post(
        "/api/v1/webhooks/crm", content=raw, headers={"content-type": "application/json"}
    )

    assert response.status_code == 401
    assert count(session, Ticket) == 0


def test_wrong_signature_is_rejected(client: TestClient, session: Session) -> None:
    raw = json.dumps(payload()).encode()
    ts = int(time.time())
    forged = compute_signature("the-wrong-secret", ts, raw)

    response = client.post(
        "/api/v1/webhooks/crm",
        content=raw,
        headers={HEADER_NAME: f"t={ts},v1={forged}", "content-type": "application/json"},
    )

    assert response.status_code == 401
    assert count(session, Ticket) == 0


def test_stale_signature_is_rejected(client: TestClient, session: Session) -> None:
    """A replayed payload must expire, otherwise a captured request works forever."""
    raw = json.dumps(payload()).encode()
    old_timestamp = int(time.time()) - settings.webhook_max_skew_seconds - 120

    response = client.post(
        "/api/v1/webhooks/crm", content=raw, headers=sign(raw, timestamp=old_timestamp)
    )

    assert response.status_code == 401
    assert count(session, Ticket) == 0


def test_tampered_body_is_rejected(client: TestClient, session: Session) -> None:
    """Sign one body, send another: the signature must not travel."""
    original_payload = payload()
    original = json.dumps(original_payload).encode()

    tampered_payload = {
        **original_payload,
        "ticket": {**original_payload["ticket"], "subject": "A refunded payment"},
    }
    tampered = json.dumps(tampered_payload).encode()

    response = client.post("/api/v1/webhooks/crm", content=tampered, headers=sign(original))

    assert response.status_code == 401
    assert count(session, Ticket) == 0


def test_failed_event_is_reprocessed_on_retry(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A 500 must not permanently poison the event.

    The row is marked failed, and a redelivery of the same event id retries it
    rather than short-circuiting to "duplicate".
    """
    calls = {"count": 0}
    real_create = ticket_service.create_ticket

    def flaky_create(*args, **kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("simulated database hiccup")
        return real_create(*args, **kwargs)

    monkeypatch.setattr(ticket_service, "create_ticket", flaky_create)

    body = payload()

    first = deliver(client, body)
    assert first.status_code == 500
    assert count(session, Ticket) == 0

    failed = session.exec(select(IntegrationEvent)).one()
    assert failed.status == IntegrationEventStatus.FAILED.value
    assert "simulated database hiccup" in (failed.error or "")

    second = deliver(client, body)
    assert second.status_code == 200, second.text
    assert second.json()["duplicate"] is False
    assert second.json()["ticket_id"]

    session.expire_all()
    processed = session.exec(select(IntegrationEvent)).one()
    assert processed.status == IntegrationEventStatus.PROCESSED.value
    assert count(session, Ticket) == 1


def test_invalid_payload_is_rejected_with_422(
    client: TestClient, session: Session
) -> None:
    raw = json.dumps({"event_id": "x", "ticket": {"subject": "missing fields"}}).encode()

    response = client.post("/api/v1/webhooks/crm", content=raw, headers=sign(raw))

    assert response.status_code == 422
    assert count(session, Ticket) == 0
