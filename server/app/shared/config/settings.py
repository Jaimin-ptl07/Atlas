from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_SECRETS = Path("/run/secrets")


class Settings(BaseSettings):
    app_name: str = "Atlas API"
    environment: str = "development"
    debug: bool = False
    database_url: str = "postgresql+psycopg://atlas:atlas@localhost:5432/atlas"
    experiments_enabled: bool = False
    # The frozen document endpoints (ADR-0012) do not ask who is calling, so they are
    # off in production unless this says otherwise.
    documents_enabled: bool | None = None

    # "json" writes one object per line, for log collectors.
    log_format: Literal["text", "json"] = "text"
    # GET /metrics. Keep it off public networks.
    metrics_enabled: bool = False
    # For each credential, in each API process.
    requests_per_second: float = Field(default=200, gt=0)
    max_request_bytes: int = Field(default=1024 * 1024, ge=1024)
    # Pool knobs — defaults match SQLAlchemy's; override via env for experiments.
    # Total connection ceiling per app process = pool_size + max_overflow.
    pool_size: int = 5
    max_overflow: int = 10

    # How long a claimed attempt stays active without a heartbeat.
    attempt_lease_seconds: int = Field(default=60, ge=1, le=3600)
    # How often the control plane worker looks for expired leases.
    lease_sweep_seconds: float = Field(default=5.0, gt=0, le=300)

    # How long an application has to answer one provider lookup.
    lookup_lease_seconds: int = Field(default=60, ge=1, le=3600)
    # After this many lookups without a conclusion, a person has to decide.
    max_lookups: int = Field(default=8, ge=1, le=100)
    # How often the worker looks for events to send to webhooks.
    outbox_poll_seconds: float = Field(default=1.0, gt=0, le=300)

    # M4 — async pipeline. Postgres owns state; Redis is transport only.
    redis_url: str = "redis://localhost:6379/0"
    s3_endpoint: str = "http://localhost:8333"
    s3_access_key: str = "atlas"
    s3_secret_key: str = "atlassecret"
    s3_bucket: str = "atlas"
    upload_max_bytes: int = 20 * 1024 * 1024
    # MUST exceed the OCR handler's 600s Azure poller ceiling: a shorter
    # lease lets the sweeper hand the job to a second worker while the
    # first is still legitimately running (zombie-writer guard).
    job_lease_seconds: int = 660
    job_retry_delay_seconds: int = 30
    job_max_attempts: int = 3
    # Deliberate exception to the ATLAS_ prefix: the Azure env names are
    # kept verbatim (validation_alias bypasses env_prefix).
    azure_document_intelligence_endpoint: str = Field(
        default="", validation_alias="AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT"
    )
    azure_document_intelligence_key: str = Field(
        default="", validation_alias="AZURE_DOCUMENT_INTELLIGENCE_KEY"
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="ATLAS_",
        extra="ignore",
        # Docker secrets: /run/secrets/atlas_database_url sets database_url.
        secrets_dir=_SECRETS if _SECRETS.is_dir() else None,
    )

    @model_validator(mode="after")
    def _production_needs_explicit_database(self) -> Self:
        # The default URL is a local development database with a known password.
        if self.environment == "production" and "database_url" not in self.model_fields_set:
            raise ValueError("ATLAS_DATABASE_URL must be set when ATLAS_ENVIRONMENT=production")
        return self

    @property
    def serves_documents(self) -> bool:
        if self.documents_enabled is None:
            return self.environment != "production"
        return self.documents_enabled


@lru_cache
def get_settings() -> Settings:
    return Settings()