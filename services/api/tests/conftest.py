"""Pytest fixtures.

The suite runs against a real PostgreSQL database (`TEST_DATABASE_URL`), not
SQLite: the schema uses JSONB, `timestamptz` and `date_trunc`, and the analytics
queries depend on Postgres semantics. Testing against a different engine would
prove less than it appears to.

The schema is created by running the actual Alembic migration, so a migration
that does not match the models fails the suite rather than slipping through.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

# --- Environment must be configured before any app module is imported --------

API_ROOT = Path(__file__).resolve().parents[1]

# Locate the shared classifier package. On the host the checkout is
# <repo>/services/api, so it is <repo>/services/worker. In the API image the
# application is copied to /app with no repository above it and the classifier
# is baked in at /app/classifier (which PYTHONPATH already exposes).
if (API_ROOT / "classifier").is_dir():
    REPO_ROOT = API_ROOT
    WORKER_ROOT = API_ROOT
else:
    REPO_ROOT = API_ROOT.parents[1]
    WORKER_ROOT = REPO_ROOT / "services" / "worker"

# The classifier lives in the worker tree; the API image copies it in at build
# time, so tests point at the real source.
if str(WORKER_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKER_ROOT))

_DEV_DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+psycopg://opsbridge:opsbridge_local_dev_password@localhost:5432/opsbridge",
)
_TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL") or (
    _DEV_DATABASE_URL.rsplit("/", 1)[0] + "/opsbridge_test"
)

os.environ["DATABASE_URL"] = _TEST_DATABASE_URL
os.environ["ENVIRONMENT"] = "test"
os.environ["LOG_LEVEL"] = "WARNING"
# Classify synchronously so the full ticket lifecycle is exercised in-process.
os.environ["CLASSIFY_INLINE"] = "true"
# Attachments go to a throwaway directory rather than the default path.
os.environ["STORAGE_BACKEND"] = "local"
os.environ["STORAGE_LOCAL_PATH"] = tempfile.mkdtemp(prefix="opsbridge-attachments-")
os.environ.setdefault("SECRET_KEY", "test-secret-key-that-is-long-enough-for-tests")
os.environ.setdefault("WEBHOOK_HMAC_SECRET", "test-webhook-secret")

# --- Now the app can be imported ---------------------------------------------

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlmodel import Session, create_engine  # noqa: E402

from app.core.security import hash_password  # noqa: E402
from app.db import get_session  # noqa: E402
from app.main import app  # noqa: E402
from app.models.enums import UserRole  # noqa: E402
from app.models.user import User  # noqa: E402

TABLES_IN_DEPENDENCY_ORDER = [
    "integration_events",
    "ticket_events",
    "assignments",
    "predictions",
    "tickets",
    "users",
]


@pytest.fixture(scope="session")
def engine():
    """Session-wide engine pointed at the test database."""
    created = create_engine(_TEST_DATABASE_URL, pool_pre_ping=True, future=True)
    yield created
    created.dispose()


@pytest.fixture(scope="session", autouse=True)
def migrated_database(engine) -> None:
    """Create the schema by running the real migration from empty."""
    config = Config(str(API_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(API_ROOT / "alembic"))

    # Start from nothing so `upgrade head` is genuinely exercised.
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))

    command.upgrade(config, "head")


@pytest.fixture(scope="session", autouse=True)
def model_artifact(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Train a tiny classifier so inline classification has a real model.

    Deliberately small and synthetic: the point is to exercise the prediction
    contract (store it, apply confidence rules, record the event), not to
    measure accuracy — that is what the ML test suite and `make train` are for.
    """
    pytest.importorskip("sklearn", reason="scikit-learn is required")
    import joblib

    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from classifier.predictor import reset_predictor
    from classifier.preprocess import PREPROCESSING_VERSION, clean_text

    corpus = {
        "lost_or_stolen_card": ["I lost my card", "my card was stolen", "card is missing"],
        "exchange_rate": ["what exchange rate", "currency conversion rate", "rate for euros"],
        "top_up_failed": ["my top up failed", "cannot top up", "top up did not work"],
    }

    texts: list[str] = []
    labels: list[str] = []
    for label_name, examples in corpus.items():
        for example in examples:
            # Fitted on the same cleaned text the predictor feeds the model, so
            # the fixture exercises the real inference path rather than a
            # near-miss that happens to work.
            texts.append(clean_text(example))
            labels.append(label_name)

    pipeline: Pipeline = Pipeline(
        [
            ("tfidf", TfidfVectorizer(ngram_range=(1, 2))),
            ("clf", LogisticRegression(max_iter=500, alpha=0.1)),
        ]
    )
    pipeline.fit(texts, labels)

    directory = tmp_path_factory.mktemp("model")
    artifact_path = directory / "model.joblib"
    metadata_path = directory / "model.json"

    joblib.dump(pipeline, artifact_path)
    metadata_path.write_text(
        json.dumps(
            {
                "model_version": "test-model-v1",
                "labels": sorted(corpus),
                "confidence_threshold": 0.55,
                "preprocessing_version": PREPROCESSING_VERSION,
                "dataset": {"name": "synthetic", "license": "none"},
            }
        ),
        encoding="utf-8",
    )

    os.environ["MODEL_ARTIFACT_PATH"] = str(artifact_path)
    os.environ["MODEL_METADATA_PATH"] = str(metadata_path)
    reset_predictor()

    yield

    reset_predictor()


@pytest.fixture(autouse=True)
def clean_tables(engine) -> Iterator[None]:
    """Empty the mutable tables before each test.

    `sla_policies` is kept: the migration seeds it as reference data, and wiping
    it between tests would hide bugs in deadline computation.
    """
    with engine.begin() as connection:
        connection.execute(
            text(f"TRUNCATE TABLE {', '.join(TABLES_IN_DEPENDENCY_ORDER)} CASCADE")
        )
    yield


@pytest.fixture
def session(engine) -> Iterator[Session]:
    with Session(engine) as open_session:
        yield open_session


@pytest.fixture
def client(engine) -> Iterator[TestClient]:
    """TestClient whose request sessions hit the test database."""

    def override_get_session() -> Iterator[Session]:
        with Session(engine) as request_session:
            yield request_session

    app.dependency_overrides[get_session] = override_get_session
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


# --- User fixtures -----------------------------------------------------------


def _make_user(session: Session, *, name: str, email: str, role: UserRole) -> User:
    user = User(
        name=name,
        email=email,
        role=role,
        password_hash=hash_password("Password123!"),
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


@pytest.fixture
def admin_user(session: Session) -> User:
    return _make_user(
        session, name="Ada Admin", email="admin@test.opsbridge.dev", role=UserRole.ADMIN
    )


@pytest.fixture
def supervisor_user(session: Session) -> User:
    return _make_user(
        session,
        name="Sam Supervisor",
        email="supervisor@test.opsbridge.dev",
        role=UserRole.SUPERVISOR,
    )


@pytest.fixture
def agent_user(session: Session) -> User:
    return _make_user(
        session, name="Alex Agent", email="agent@test.opsbridge.dev", role=UserRole.AGENT
    )


@pytest.fixture
def other_agent(session: Session) -> User:
    return _make_user(
        session, name="Blair Agent", email="agent2@test.opsbridge.dev", role=UserRole.AGENT
    )


def login(client: TestClient, email: str) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/login/json",
        json={"email": email, "password": "Password123!"},
    )
    assert response.status_code == 200, response.text
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def admin_headers(client: TestClient, admin_user: User) -> dict[str, str]:
    return login(client, admin_user.email)


@pytest.fixture
def supervisor_headers(client: TestClient, supervisor_user: User) -> dict[str, str]:
    return login(client, supervisor_user.email)


@pytest.fixture
def agent_headers(client: TestClient, agent_user: User) -> dict[str, str]:
    return login(client, agent_user.email)


@pytest.fixture
def other_agent_headers(client: TestClient, other_agent: User) -> dict[str, str]:
    return login(client, other_agent.email)


# --- Helpers -----------------------------------------------------------------


def create_ticket(
    client: TestClient,
    headers: dict[str, str],
    *,
    subject: str = "My card was stolen",
    description: str = "I lost my card last night and need it blocked.",
    customer_id: str | None = None,
) -> dict:
    response = client.post(
        "/api/v1/tickets",
        headers=headers,
        json={
            "customer_id": customer_id or f"cust-{uuid.uuid4().hex[:8]}",
            "subject": subject,
            "description": description,
        },
    )
    assert response.status_code in (201, 202), response.text
    return response.json()
