"""Application settings.

Every value is read from the environment (or a local .env file). The defaults
are deliberately development-only and are rejected at startup when
ENVIRONMENT=production.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Values that appear in .env.example. Finding one of these in a production
# environment means somebody shipped the template without editing it.
_PLACEHOLDER_SECRETS = {
    "change-me-in-production-this-is-not-a-real-secret",
    "change-me-webhook-hmac-secret",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Runtime ---------------------------------------------------------
    environment: Literal["development", "test", "staging", "production"] = "development"
    log_level: str = "INFO"

    # --- Database --------------------------------------------------------
    database_url: str = (
        "postgresql+psycopg://opsbridge:opsbridge_local_dev_password@localhost:5432/opsbridge"
    )
    test_database_url: str | None = None

    # --- Queue -----------------------------------------------------------
    redis_url: str = "redis://localhost:6379/0"
    rq_queue_name: str = "opsbridge"
    sla_sweep_interval_seconds: int = 300

    # --- Auth ------------------------------------------------------------
    secret_key: str = "change-me-in-production-this-is-not-a-real-secret"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7

    # --- Webhook verification -------------------------------------------
    webhook_hmac_secret: str = "change-me-webhook-hmac-secret"
    webhook_max_skew_seconds: int = 300

    # --- Machine learning ------------------------------------------------
    model_artifact_path: str = "/ml/artifacts/model.joblib"
    model_metadata_path: str = "/ml/artifacts/model.json"
    confidence_threshold: float = 0.55
    classify_inline: bool = False

    # --- HTTP ------------------------------------------------------------
    cors_origins: str = "http://localhost:5173,http://localhost:8080"

    # --- Storage ---------------------------------------------------------
    storage_backend: Literal["local", "s3"] = "local"
    storage_local_path: str = "/app/.storage"
    s3_bucket: str = "opsbridge-attachments"
    aws_region: str = "us-east-1"

    # --- Seed data -------------------------------------------------------
    seed_admin_email: str = "admin@opsbridge.dev"
    seed_admin_password: str = "AdminLocal123!"
    seed_supervisor_email: str = "supervisor@opsbridge.dev"
    seed_supervisor_password: str = "SupervisorLocal123!"
    seed_agent_email: str = "agent@opsbridge.dev"
    seed_agent_password: str = "AgentLocal123!"

    @field_validator("confidence_threshold")
    @classmethod
    def _threshold_is_a_probability(cls, value: float) -> float:
        if not 0.0 < value <= 1.0:
            raise ValueError("CONFIDENCE_THRESHOLD must be in the interval (0, 1]")
        return value

    @property
    def cors_origins_list(self) -> list[str]:
        """CORS origins as a list.

        Stored as a comma-separated string rather than a list so pydantic-settings
        does not try to JSON-decode it from the environment.
        """
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    def check_secrets(self) -> None:
        """Fail fast when template secrets are used in a production deployment."""
        if not self.is_production:
            return

        problems: list[str] = []
        if self.secret_key in _PLACEHOLDER_SECRETS or len(self.secret_key) < 32:
            problems.append("SECRET_KEY must be a unique value of at least 32 characters")
        if self.webhook_hmac_secret in _PLACEHOLDER_SECRETS:
            problems.append("WEBHOOK_HMAC_SECRET must not be the template value")
        if self.storage_backend == "s3" and self.s3_bucket.startswith("opsbridge-attachments"):
            problems.append("S3_BUCKET must be set to a real bucket")

        if problems:
            raise RuntimeError(
                "Refusing to start in production with insecure configuration: "
                + "; ".join(problems)
            )


@lru_cache
def get_settings() -> Settings:
    """Cached settings accessor.

    Import `settings` from this module for convenience; call `get_settings()`
    in tests that need to rebuild the object after mutating the environment.
    """
    return Settings()


settings = get_settings()
