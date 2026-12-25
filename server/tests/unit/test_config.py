import pytest
from pydantic import ValidationError

from app.shared.config import Settings, get_settings

DEV_DATABASE_URL = "postgresql+psycopg://atlas:atlas@localhost:5432/atlas"


def test_database_url_read_from_atlas_env(monkeypatch, fresh_settings):
    monkeypatch.setenv(
        "ATLAS_DATABASE_URL", "postgresql+psycopg://user:pass@dbhost:5433/other"
    )

    assert get_settings().database_url == "postgresql+psycopg://user:pass@dbhost:5433/other"


def test_database_url_defaults_to_local_dev(monkeypatch):
    monkeypatch.delenv("ATLAS_DATABASE_URL", raising=False)

    # _env_file=None: the default must not depend on the developer's local .env
    settings = Settings(_env_file=None)

    assert settings.database_url == DEV_DATABASE_URL


def test_pool_settings_read_from_atlas_env(monkeypatch, fresh_settings):
    monkeypatch.setenv("ATLAS_POOL_SIZE", "90")
    monkeypatch.setenv("ATLAS_MAX_OVERFLOW", "10")

    settings = get_settings()

    assert settings.pool_size == 90
    assert settings.max_overflow == 10


def test_pool_settings_default_to_sqlalchemy_values(monkeypatch):
    monkeypatch.delenv("ATLAS_POOL_SIZE", raising=False)
    monkeypatch.delenv("ATLAS_MAX_OVERFLOW", raising=False)

    settings = Settings(_env_file=None)

    assert settings.pool_size == 5
    assert settings.max_overflow == 10


def test_pipeline_settings_defaults(fresh_settings):
    s = Settings(_env_file=None)

    assert s.redis_url == "redis://localhost:6379/0"
    assert s.s3_endpoint == "http://localhost:8333"
    assert s.s3_bucket == "atlas"
    assert s.upload_max_bytes == 20 * 1024 * 1024
    # The lease MUST exceed the OCR handler's 600s Azure poller ceiling —
    # a shorter lease lets the sweeper hand the job to a second worker
    # while the first is still legitimately running.
    assert s.job_lease_seconds > 600
    assert s.job_retry_delay_seconds == 30
    assert s.job_max_attempts == 3


def test_azure_settings_read_unprefixed_env(monkeypatch, fresh_settings):
    monkeypatch.setenv("AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT", "https://example.cognitiveservices.azure.com/")
    monkeypatch.setenv("AZURE_DOCUMENT_INTELLIGENCE_KEY", "k")

    s = Settings(_env_file=None)

    assert s.azure_document_intelligence_endpoint == "https://example.cognitiveservices.azure.com/"
    assert s.azure_document_intelligence_key == "k"


def test_production_requires_an_explicit_database_url(monkeypatch, fresh_settings):
    monkeypatch.setenv("ATLAS_ENVIRONMENT", "production")
    monkeypatch.delenv("ATLAS_DATABASE_URL", raising=False)

    with pytest.raises(ValidationError, match="ATLAS_DATABASE_URL must be set"):
        Settings(_env_file=None)


def test_production_accepts_an_explicit_database_url(monkeypatch, fresh_settings):
    monkeypatch.setenv("ATLAS_ENVIRONMENT", "production")
    monkeypatch.setenv("ATLAS_DATABASE_URL", "postgresql+psycopg_async://u:p@db/atlas")

    assert Settings(_env_file=None).environment == "production"
