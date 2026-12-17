"""Attachment upload, privacy and access control."""

from __future__ import annotations

import io
import uuid

import pytest
from fastapi.testclient import TestClient

from app.models.user import User
from tests.conftest import create_ticket

PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n"  # signature
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00"
    b"\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01"
    b"\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def upload(client: TestClient, headers: dict[str, str], ticket_id: str, **overrides):
    payload = overrides.get("content", PNG_BYTES)
    filename = overrides.get("filename", "screenshot.png")
    content_type = overrides.get("content_type", "image/png")

    return client.post(
        f"/api/v1/tickets/{ticket_id}/attachments",
        headers=headers,
        files={"file": (filename, io.BytesIO(payload), content_type)},
    )


def test_upload_stores_the_file_and_records_it(
    client: TestClient, agent_headers: dict[str, str]
) -> None:
    ticket = create_ticket(client, agent_headers)

    response = upload(client, agent_headers, ticket["id"])

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["filename"] == "screenshot.png"
    assert body["content_type"] == "image/png"
    assert body["size_bytes"] == len(PNG_BYTES)

    detail = client.get(f"/api/v1/tickets/{ticket['id']}", headers=agent_headers).json()
    assert len(detail["attachments"]) == 1
    assert detail["attachments"][0]["id"] == body["id"]

    # Uploading is an auditable act.
    event_types = [event["event_type"] for event in detail["events"]]
    assert "attachment_added" in event_types


def test_download_returns_the_original_bytes(
    client: TestClient, agent_headers: dict[str, str]
) -> None:
    ticket = create_ticket(client, agent_headers)
    attachment = upload(client, agent_headers, ticket["id"]).json()

    response = client.get(
        f"/api/v1/tickets/{ticket['id']}/attachments/{attachment['id']}",
        headers=agent_headers,
    )

    assert response.status_code == 200
    assert response.content == PNG_BYTES
    assert "attachment;" in response.headers["content-disposition"]
    # Private by default: no shared caches, and no MIME sniffing.
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_disallowed_content_type_is_rejected(
    client: TestClient, agent_headers: dict[str, str]
) -> None:
    ticket = create_ticket(client, agent_headers)

    response = upload(
        client,
        agent_headers,
        ticket["id"],
        filename="payload.html",
        content_type="text/html",
        content=b"<script>alert(1)</script>",
    )

    assert response.status_code == 422
    assert "not allowed" in response.json()["detail"]


def test_empty_file_is_rejected(
    client: TestClient, agent_headers: dict[str, str]
) -> None:
    ticket = create_ticket(client, agent_headers)

    response = upload(client, agent_headers, ticket["id"], content=b"")

    assert response.status_code == 422


def test_oversize_upload_is_rejected(
    client: TestClient, agent_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.api.v1.routers.tickets as tickets_router

    # Shrink the limit instead of allocating 10 MB in the test.
    monkeypatch.setattr(tickets_router, "MAX_ATTACHMENT_BYTES", 64)

    ticket = create_ticket(client, agent_headers)
    response = upload(client, agent_headers, ticket["id"], content=b"x" * 65)

    assert response.status_code == 413


def test_agent_cannot_attach_to_another_agents_ticket(
    client: TestClient,
    supervisor_headers: dict[str, str],
    agent_headers: dict[str, str],
    other_agent: User,
) -> None:
    ticket = create_ticket(client, supervisor_headers)
    client.post(
        f"/api/v1/tickets/{ticket['id']}/assign",
        headers=supervisor_headers,
        json={"agent_id": str(other_agent.id)},
    )

    response = upload(client, agent_headers, ticket["id"])

    assert response.status_code in (403, 404)


def test_attachment_from_another_ticket_is_not_found(
    client: TestClient, supervisor_headers: dict[str, str]
) -> None:
    first = create_ticket(client, supervisor_headers)
    second = create_ticket(client, supervisor_headers)

    attachment = upload(client, supervisor_headers, first["id"]).json()

    # Correct attachment id, wrong ticket: 404 rather than leaking its existence.
    response = client.get(
        f"/api/v1/tickets/{second['id']}/attachments/{attachment['id']}",
        headers=supervisor_headers,
    )

    assert response.status_code == 404


def test_unknown_attachment_is_not_found(
    client: TestClient, agent_headers: dict[str, str]
) -> None:
    ticket = create_ticket(client, agent_headers)

    response = client.get(
        f"/api/v1/tickets/{ticket['id']}/attachments/{uuid.uuid4()}",
        headers=agent_headers,
    )

    assert response.status_code == 404


def test_attachments_require_authentication(
    client: TestClient, agent_headers: dict[str, str]
) -> None:
    ticket = create_ticket(client, agent_headers)

    anonymous = client.post(
        f"/api/v1/tickets/{ticket['id']}/attachments",
        files={"file": ("a.png", io.BytesIO(PNG_BYTES), "image/png")},
    )

    assert anonymous.status_code == 401


def test_storage_key_does_not_contain_the_supplied_filename(
    client: TestClient, agent_headers: dict[str, str], session
) -> None:
    """A filename is customer data; it must not become a path component."""
    from sqlmodel import select

    from app.models.ticket import TicketAttachment

    ticket = create_ticket(client, agent_headers)
    upload(
        client,
        agent_headers,
        ticket["id"],
        filename="../../etc/passwd.png",
        content_type="image/png",
    )

    stored = session.exec(select(TicketAttachment)).one()

    assert "passwd" not in stored.storage_key
    assert ".." not in stored.storage_key
    assert stored.storage_key.startswith(f"{ticket['id']}/")
