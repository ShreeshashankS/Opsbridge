"""Authentication and token handling."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.security import create_access_token, create_refresh_token
from app.models.user import User
from tests.conftest import login


def test_login_returns_tokens_and_the_user(client: TestClient, agent_user: User) -> None:
    response = client.post(
        "/api/v1/auth/login/json",
        json={"email": agent_user.email, "password": "Password123!"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["user"]["email"] == agent_user.email
    assert body["user"]["role"] == "agent"
    assert body["expires_in"] > 0


def test_login_accepts_the_oauth2_form(client: TestClient, agent_user: User) -> None:
    """Swagger's Authorize button posts form-encoded credentials, not JSON."""
    response = client.post(
        "/api/v1/auth/login",
        data={"username": agent_user.email, "password": "Password123!"},
    )

    assert response.status_code == 200
    assert "access_token" in response.json()


def test_wrong_password_is_rejected(client: TestClient, agent_user: User) -> None:
    response = client.post(
        "/api/v1/auth/login/json",
        json={"email": agent_user.email, "password": "not-the-password"},
    )

    assert response.status_code == 401


def test_unknown_email_looks_the_same_as_a_wrong_password(client: TestClient) -> None:
    """No account enumeration: both failures produce the identical response."""
    unknown = client.post(
        "/api/v1/auth/login/json",
        json={"email": "nobody@test.opsbridge.dev", "password": "whatever"},
    )
    assert unknown.status_code == 401
    assert unknown.json()["detail"] == "Incorrect email or password"


def test_me_requires_a_token(client: TestClient) -> None:
    assert client.get("/api/v1/auth/me").status_code == 401


def test_me_rejects_a_garbage_token(client: TestClient) -> None:
    response = client.get(
        "/api/v1/auth/me", headers={"Authorization": "Bearer not-a-real-token"}
    )
    assert response.status_code == 401


def test_me_returns_the_authenticated_user(
    client: TestClient, agent_user: User, agent_headers: dict[str, str]
) -> None:
    response = client.get("/api/v1/auth/me", headers=agent_headers)

    assert response.status_code == 200
    assert response.json()["id"] == str(agent_user.id)


def test_refresh_token_is_not_accepted_as_an_access_token(
    client: TestClient, agent_user: User
) -> None:
    """Type confusion would make the short-lived access token pointless."""
    refresh = create_refresh_token(subject=str(agent_user.id), role="agent")

    response = client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {refresh}"}
    )

    assert response.status_code == 401
    assert "access token" in response.json()["detail"].lower()


def test_refresh_issues_a_new_access_token(
    client: TestClient, agent_user: User
) -> None:
    refresh = create_refresh_token(subject=str(agent_user.id), role="agent")

    response = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh})

    assert response.status_code == 200
    body = response.json()
    assert body["access_token"]
    assert body["user"]["email"] == agent_user.email


def test_access_token_is_not_accepted_as_a_refresh_token(
    client: TestClient, agent_user: User
) -> None:
    access = create_access_token(subject=str(agent_user.id), role="agent")

    response = client.post("/api/v1/auth/refresh", json={"refresh_token": access})

    assert response.status_code == 401


def test_deactivated_user_cannot_sign_in(
    client: TestClient, session, agent_user: User
) -> None:
    agent_user.is_active = False
    session.add(agent_user)
    session.commit()

    response = client.post(
        "/api/v1/auth/login/json",
        json={"email": agent_user.email, "password": "Password123!"},
    )

    assert response.status_code == 401
    assert "deactivated" in response.json()["detail"].lower()


def test_login_updates_last_login(
    client: TestClient, session, agent_user: User
) -> None:
    assert agent_user.last_login_at is None

    login(client, agent_user.email)

    session.expire_all()
    refreshed = session.get(User, agent_user.id)
    assert refreshed is not None
    assert refreshed.last_login_at is not None


# --- registration ------------------------------------------------------------


def test_registration_creates_an_agent(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "name": "New Agent",
            "email": "new.agent@test.opsbridge.dev",
            "password": "A-long-enough-password",
        },
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["email"] == "new.agent@test.opsbridge.dev"
    assert body["role"] == "agent"
    assert body["is_active"] is True


def test_registration_cannot_choose_an_elevated_role(client: TestClient) -> None:
    """The role field does not exist on the request, so it is ignored."""
    response = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Sneaky",
            "email": "sneaky@test.opsbridge.dev",
            "password": "A-long-enough-password",
            "role": "admin",
        },
    )

    assert response.status_code == 201
    assert response.json()["role"] == "agent"


def test_registered_user_can_sign_in(client: TestClient) -> None:
    client.post(
        "/api/v1/auth/register",
        json={
            "name": "New Agent",
            "email": "signin@test.opsbridge.dev",
            "password": "A-long-enough-password",
        },
    )

    response = client.post(
        "/api/v1/auth/login/json",
        json={"email": "signin@test.opsbridge.dev", "password": "A-long-enough-password"},
    )

    assert response.status_code == 200


def test_registration_rejects_a_duplicate_email(
    client: TestClient, agent_user: User
) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Copycat",
            "email": agent_user.email,
            "password": "A-long-enough-password",
        },
    )

    assert response.status_code == 409


def test_registration_rejects_a_short_password(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={"name": "Weak", "email": "weak@test.opsbridge.dev", "password": "short"},
    )

    assert response.status_code == 422
