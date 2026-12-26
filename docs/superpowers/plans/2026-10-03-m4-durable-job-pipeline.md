# M4 — Durable Job Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** PDF upload → SeaweedFS object → internal Job + Redis wake-up → worker with lease/retry/sweeper → Azure `prebuilt-layout` OCR → Document `ready`/`failed`.

**Architecture:** Postgres owns all job/document state (ADR-0001); Redis carries only job-id messages; a separate worker process consumes via `BLPOP`, claims jobs with a conditional `UPDATE ... RETURNING`, and a sweeper re-pushes due queued jobs so correctness never depends on Redis. Upload and job creation are one transaction (ADR-0004); OCR artifacts (raw analyze JSON) are persisted back to object storage (ADR-0002/0003).

**Tech Stack:** FastAPI (async), SQLAlchemy 2 async + psycopg_async, Alembic, redis-py (asyncio), boto3 → SeaweedFS S3 gateway, `azure-ai-documentintelligence` (sync SDK via `asyncio.to_thread`).

**Spec:** The interview summary (this session, 2026-10-03) + `docs/adr/0001–0004` + `CONTEXT.md`.

## Global Constraints

- Python ≥ 3.13, run everything through `uv run` from `server/`.
- Env vars are `ATLAS_*`-prefixed; the Azure pair `AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT` / `AZURE_DOCUMENT_INTELLIGENCE_KEY` is the deliberate exception (aliased in Settings). `AZURE_OPENAI_*` stays parked and unused.
- All-async request path (`postgresql+psycopg_async://`); repositories flush only, services own commit/rollback.
- Integration tests run ONLY on the `atlas_test` database (never dev `atlas`); migration parity test must stay green.
- Idempotency contract: first create 201-class (here 202), replay 200 with the ORIGINAL resource; the key owns identity; mismatch detection stays deferred.
- Pool budget: Postgres `max_connections=100`. Final layout: 4 API workers × (19+5) = 96 + worker 4 = 100 (Task 11).
- Delivery semantics: at-least-once; handlers must tolerate re-running.
- Real secrets (Azure keys, S3 keys) live only in `server/.env` (gitignored). `server/.env.example` carries placeholders only.

## Review Focus

Inputs/failure modes the spec implies but core happy-path tests don't exercise — each pinned by a test in the owning task:

1. Non-PDF bytes named `evil.pdf` → 415 BEFORE any storage put or DB write — Task 8 test.
2. Upload larger than 20 MiB → 413 BEFORE any storage put or DB write — Task 8 test.
3. Redis down at upload time → upload still 202 (push is best-effort; sweeper delivers later) — Task 7 test.
4. Worker dies mid-run (expired lease on a `running` job) → sweeper requeues and pushes it — Task 9 test.
5. Same `Idempotency-Key` with a DIFFERENT file → 200 with the original document+job, exactly one of each row — Task 7 test.

---

### Task 1: Dependencies, Settings, .env.example

**Files:**
- Modify: `server/pyproject.toml`
- Modify: `server/app/core/config.py`
- Create: `server/.env.example`
- Modify: `server/tests/unit/test_config.py`
- Modify: `server/.env` (local only, gitignored — real values)

**Interfaces:**
- Produces (Settings fields used by every later task): `redis_url`, `s3_endpoint`, `s3_access_key`, `s3_secret_key`, `s3_bucket`, `upload_max_bytes`, `job_lease_seconds`, `job_retry_delay_seconds`, `job_max_attempts`, `azure_document_intelligence_endpoint`, `azure_document_intelligence_key`.

- [ ] **Step 1: Write failing settings tests**

Add to `server/tests/unit/test_config.py`:

```python
def test_pipeline_settings_defaults(fresh_settings):
    from app.core.config import Settings

    s = Settings()
    assert s.redis_url == "redis://localhost:6379/0"
    assert s.s3_endpoint == "http://localhost:8333"
    assert s.s3_bucket == "atlas"
    assert s.upload_max_bytes == 20 * 1024 * 1024
    assert s.job_lease_seconds == 300
    assert s.job_retry_delay_seconds == 30
    assert s.job_max_attempts == 3


def test_azure_settings_read_unprefixed_env(fresh_settings, monkeypatch):
    from app.core.config import Settings

    monkeypatch.setenv("AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT", "https://example.cognitiveservices.azure.com/")
    monkeypatch.setenv("AZURE_DOCUMENT_INTELLIGENCE_KEY", "k")
    s = Settings()
    assert s.azure_document_intelligence_endpoint == "https://example.cognitiveservices.azure.com/"
    assert s.azure_document_intelligence_key == "k"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/unit/test_config.py -v`
Expected: FAIL — `Settings` has no `redis_url`.

- [ ] **Step 3: Add dependencies**

In `server/pyproject.toml` `[project] dependencies`, append:

```toml
    "python-multipart>=0.0.20",
    "redis>=6.0",
    "boto3>=1.40",
    "azure-ai-documentintelligence>=1.0.0",
```

Run: `uv sync`

- [ ] **Step 4: Extend Settings**

In `server/app/core/config.py`, add fields to `Settings` (above `model_config`) and import `Field`:

```python
from pydantic import Field
```

```python
    # M4 — async pipeline. Postgres owns state; Redis is transport only.
    redis_url: str = "redis://localhost:6379/0"
    s3_endpoint: str = "http://localhost:8333"
    s3_access_key: str = "atlas"
    s3_secret_key: str = "atlassecret"
    s3_bucket: str = "atlas"
    upload_max_bytes: int = 20 * 1024 * 1024
    job_lease_seconds: int = 300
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
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/unit/test_config.py -v`
Expected: PASS (all).

- [ ] **Step 6: Create `server/.env.example` (committed) and update local `server/.env`**

`.env.example`:

```dotenv
ATLAS_DATABASE_URL=postgresql+psycopg_async://atlas:atlas@localhost:5432/atlas
ATLAS_EXPERIMENTS_ENABLED=false

# M4 pipeline
ATLAS_REDIS_URL=redis://localhost:6379/0
ATLAS_S3_ENDPOINT=http://localhost:8333
ATLAS_S3_ACCESS_KEY=atlas
ATLAS_S3_SECRET_KEY=atlassecret
ATLAS_S3_BUCKET=atlas

# Azure Document Intelligence (OCR) — real values in .env only
AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT=
AZURE_DOCUMENT_INTELLIGENCE_KEY=

# Parked for stage 2 (LLM invoice processing) — unused in M4
AZURE_OPENAI_API_KEY=
AZURE_OPENAI_ENDPOINT=
AZURE_OPENAI_DEPLOYMENT_NAME=
AZURE_OPENAI_API_VERSION=
```

Append the same keys to local `server/.env` with the real Azure values (endpoint + key from the milestone interview). Never commit them.

- [ ] **Step 7: Commit**

```bash
git add server/pyproject.toml server/uv.lock server/app/core/config.py server/.env.example server/tests/unit/test_config.py
git commit -m "feat(m4): pipeline settings, deps, env example"
```

---

### Task 2: Model columns + Alembic migration

**Files:**
- Modify: `server/app/models/document.py`
- Modify: `server/app/models/job.py`
- Create: `server/alembic/versions/<generated>_m4_document_processing_pipeline.py`
- Test: `server/tests/integration/test_migrations.py` (existing — must stay green, no edits)

**Interfaces:**
- Produces: `DocumentStatus` enum (`PROCESSING/READY/FAILED` → "processing"/"ready"/"failed") importable from `app.models.document`; Document columns `status, file_name, mime_type, size_bytes, storage_path`; Job columns `payload, result` (JSONB), `error` (Text), `attempts, max_attempts` (Integer), `available_at` (timestamptz), `lease_expires_at` (timestamptz nullable).

- [ ] **Step 1: Extend `Document` model**

In `server/app/models/document.py`: extend the sqlalchemy import line to `from sqlalchemy import BigInteger, DateTime, Enum as SaEnum, String, Text, func`, add `from enum import Enum` alongside the existing imports, then add the enum and columns:

```python
class DocumentStatus(str, Enum):
    """Document lifecycle — mirrors the outcome of its current stage."""

    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"
```

```python
    # Born processing on upload; the worker flips it with the Job's
    # terminal state. Migration backfills existing rows to 'ready'
    # (their content was supplied synchronously).
    status: Mapped[DocumentStatus] = mapped_column(
        SaEnum(
            DocumentStatus,
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=lambda e: [member.value for member in e],
        ),
        default=DocumentStatus.PROCESSING,
        nullable=False,
    )
    file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    storage_path: Mapped[str | None] = mapped_column(Text, nullable=True)
```

(`content` stays the canonical text column — `""` until OCR fills it; title/source stay NOT NULL.)

- [ ] **Step 2: Extend `Job` model**

In `server/app/models/job.py`, add imports and columns:

```python
from sqlalchemy import Index, Integer, Text, text
from sqlalchemy.dialects.postgresql import JSONB
```

```python
    # What the job works on / leaves behind. payload is written once at
    # creation ({document_id, storage_path}); result on completion.
    payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Retry bookkeeping: attempts increments on claim; a retryable failure
    # requeues with available_at = now + delay. available_at starts at
    # creation time (immediately due).
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3, server_default="3")
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Set on claim (lease); NULL when not running. Sweeper requeues expired.
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
```

And table args on `Job`:

```python
    __table_args__ = (
        # Sweeper scans: partial indexes keep them cheap at any table size.
        Index("ix_jobs_claimable", "available_at", postgresql_where=text("status = 'queued'")),
        Index("ix_jobs_leased", "lease_expires_at", postgresql_where=text("status = 'running'")),
    )
```

- [ ] **Step 3: Generate + edit the migration**

Run: `uv run alembic revision --autogenerate -m "m4 document processing pipeline"`

Edit the generated file to match this body (KEEP the revision id alembic generated; keep any CHECK-constraint name alembic generated for `documents.status` — the parity test compares model↔migration):

```python
def upgrade() -> None:
    op.add_column("documents", sa.Column("status", sa.String(length=20), nullable=False, server_default="ready"))
    op.create_check_constraint(
        "ck_documents_status", "documents", sa.text("status IN ('processing', 'ready', 'failed')")
    )
    op.add_column("documents", sa.Column("file_name", sa.String(length=255), nullable=True))
    op.add_column("documents", sa.Column("mime_type", sa.String(length=100), nullable=True))
    op.add_column("documents", sa.Column("size_bytes", sa.BigInteger(), nullable=True))
    op.add_column("documents", sa.Column("storage_path", sa.Text(), nullable=True))

    op.add_column("jobs", sa.Column("payload", postgresql.JSONB(), nullable=True))
    op.add_column("jobs", sa.Column("result", postgresql.JSONB(), nullable=True))
    op.add_column("jobs", sa.Column("error", sa.Text(), nullable=True))
    op.add_column("jobs", sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("jobs", sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"))
    op.add_column(
        "jobs",
        sa.Column("available_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.add_column("jobs", sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_jobs_claimable", "jobs", ["available_at"], postgresql_where=sa.text("status = 'queued'"))
    op.create_index("ix_jobs_leased", "jobs", ["lease_expires_at"], postgresql_where=sa.text("status = 'running'"))
```

`downgrade()` mirrors in reverse (drop indexes/columns/constraint, oldest last). The `server_default="ready"` IS the backfill: existing rows become `ready`.

- [ ] **Step 4: Apply and verify**

```bash
uv run alembic upgrade head
uv run pytest tests/integration/test_migrations.py tests/unit -v
```

Expected: parity test PASS (model ↔ migration match), unit suite PASS.

- [ ] **Step 5: Commit**

```bash
git add server/app/models server/alembic/versions
git commit -m "feat(m4): document status/file columns, job payload/retry/lease columns + migration"
```

---

### Task 3: Jobs API slims to GET-only; internal create with whitelist

**Files:**
- Modify: `server/app/api/routes/jobs.py`
- Modify: `server/app/schemas/job.py`
- Modify: `server/app/services/job.py`
- Test: `server/tests/integration/test_jobs_api.py`, `server/tests/unit/test_jobs_validation.py`

**Interfaces:**
- Produces: `JobService.create_internal(job_type: str, payload: dict | None = None, idempotency_key: str | None = None) -> tuple[Job, bool]` (raises `UnknownJobTypeError`); `KNOWN_JOB_TYPES: frozenset[str]`; `JobResponse` fields `id, job_type, status, attempts, max_attempts, error, result, available_at, created_at, updated_at`.
- Consumes: Job model columns from Task 2.

- [ ] **Step 1: Rewrite job tests for the GET-only + internal-create world**

Replace `server/tests/integration/test_jobs_api.py` content with:

```python
"""GET /jobs/{id} is the observability surface; creation is internal (ADR-0004)."""

import pytest

from app.models.job import JobStatus
from app.services.job import UnknownJobTypeError


@pytest.fixture
async def seeded_job(db_session):
    from app.services.job import JobService

    service = JobService(db_session)
    job, _created = await service.create_internal(
        "ocr_document", payload={"document_id": 1, "storage_path": "x.pdf"}
    )
    return job


async def test_get_job_returns_pipeline_fields(client, seeded_job):
    resp = await client.get(f"/jobs/{seeded_job.id}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == JobStatus.QUEUED.value
    assert body["attempts"] == 0
    assert body["max_attempts"] == 3
    assert body["error"] is None
    assert body["result"] is None


async def test_get_missing_job_404(client):
    import uuid

    resp = await client.get(f"/jobs/{uuid.uuid4()}")
    assert resp.status_code == 404


async def test_post_jobs_is_gone(client):
    resp = await client.post("/jobs", json={"job_type": "ocr_document"})
    assert resp.status_code == 405


async def test_unknown_job_type_rejected(db_session):
    from app.services.job import JobService

    with pytest.raises(UnknownJobTypeError):
        await JobService(db_session).create_internal("make_coffee")
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/integration/test_jobs_api.py -v`
Expected: FAIL (`create_internal` missing; `attempts` not in response).

- [ ] **Step 3: Implement**

`server/app/services/job.py` — replace `create_job` with the generalized internal creator (keep the M3 IntegrityError/23505 logic verbatim inside):

```python
KNOWN_JOB_TYPES: frozenset[str] = frozenset({"ocr_document"})


class UnknownJobTypeError(ValueError):
    """No handler exists for this job_type — refuse at creation, not at consume."""
```

```python
    async def create_internal(
        self,
        job_type: str,
        payload: dict | None = None,
        idempotency_key: str | None = None,
    ) -> tuple[Job, bool]:
        """Create (or idempotently replay) a Job. Returns (job, created)."""
        if job_type not in KNOWN_JOB_TYPES:
            raise UnknownJobTypeError(job_type)
        job = Job(job_type=job_type, payload=payload, idempotency_key=idempotency_key)
        try:
            await self._repository.add(job)
            await self._session.commit()
        except IntegrityError as exc:
            if idempotency_key is None or _sqlstate(exc) != UNIQUE_VIOLATION:
                raise
            await self._session.rollback()
            existing = await self._repository.get_by_idempotency_key(idempotency_key)
            if existing is None:  # pragma: no cover - defensive
                raise
            return existing, False
        await self._session.refresh(job)
        return job, True
```

`server/app/schemas/job.py` — delete `CreateJobRequest`; extend `JobResponse`:

```python
class JobResponse(BaseModel):
    """API representation of a Job — the observability contract (ADR-0004)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    job_type: str
    status: JobStatus
    attempts: int
    max_attempts: int
    error: str | None
    result: dict | None
    available_at: datetime
    created_at: datetime
    updated_at: datetime
```

`server/app/api/routes/jobs.py` — delete `create_job`, the `IdempotencyKey`/`Header`/`JSONResponse` imports, and the `create` docstring; keep only `get_job`. Router keeps `prefix="/jobs"`.

- [ ] **Step 4: Fix `test_jobs_validation.py` (unit)**

Its `CreateJobRequest` tests are obsolete — replace them with whitelist tests:

```python
import pytest

from app.services.job import KNOWN_JOB_TYPES, UnknownJobTypeError


def test_known_job_types_contains_ocr():
    assert "ocr_document" in KNOWN_JOB_TYPES


def test_unknown_type_message():
    assert "make_coffee" in str(UnknownJobTypeError("make_coffee"))
```

- [ ] **Step 5: Run full suite**

Run: `uv run pytest -v`
Expected: PASS everywhere (documents CRUD untouched this task).

- [ ] **Step 6: Commit**

```bash
git add server/app/services/job.py server/app/schemas/job.py server/app/api/routes/jobs.py server/tests
git commit -m "feat(m4): POST /jobs removed, JobResponse exposes pipeline state, internal create whitelist"
```

---

### Task 4: ObjectStorage seam + SeaweedFS in compose

**Files:**
- Create: `server/app/storage/__init__.py` (empty), `server/app/storage/s3.py`
- Modify: `compose.dev.yaml`
- Test: `server/tests/integration/test_storage_s3.py`

**Interfaces:**
- Produces: `ObjectStorage` with `async ensure_bucket() -> None`, `async put(key: str, data: bytes, content_type: str) -> None`, `async get(key: str) -> bytes`; cached factory `get_object_storage() -> ObjectStorage` (used as a FastAPI dependency AND by the worker).

- [ ] **Step 1: Write the failing integration test**

`server/tests/integration/test_storage_s3.py`:

```python
"""Round-trips real SeaweedFS via its S3 gateway (skips if not running)."""

import pytest


@pytest.fixture
async def storage():
    from app.storage.s3 import ObjectStorage, get_object_storage

    get_object_storage.cache_clear()
    s = ObjectStorage(
        endpoint_url="http://localhost:8333",
        access_key="atlas",
        secret_key="atlassecret",
        bucket="atlas",
    )
    try:
        await s.ensure_bucket()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"SeaweedFS not reachable: {exc}")
    yield s


async def test_put_get_roundtrip(storage):
    key = "roundtrip-test.txt"
    await storage.put(key, b"hello atlas", "text/plain")
    assert await storage.get(key) == b"hello atlas"
```

- [ ] **Step 2: Run to verify it fails/skips**

Run: `uv run pytest tests/integration/test_storage_s3.py -v`
Expected: FAIL with `ModuleNotFoundError: app.storage` (becomes SKIP if compose stack already running without the module — either is fine).

- [ ] **Step 3: Implement `server/app/storage/s3.py`**

```python
"""Object storage via SeaweedFS's S3 gateway (ADR-0002).

boto3 is sync; every call hops a thread so the event loop never blocks.
"""

import asyncio
from functools import lru_cache

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError


class ObjectStorage:
    def __init__(self, endpoint_url: str, access_key: str, secret_key: str, bucket: str) -> None:
        self._bucket = bucket
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            config=Config(signature_version="s3v4"),
            region_name="us-east-1",
        )

    def _ensure_bucket(self) -> None:
        try:
            self._client.head_bucket(Bucket=self._bucket)
        except ClientError:
            self._client.create_bucket(Bucket=self._bucket)

    def _put(self, key: str, data: bytes, content_type: str) -> None:
        self._client.put_object(Bucket=self._bucket, Key=key, Body=data, ContentType=content_type)

    def _get(self, key: str) -> bytes:
        return self._client.get_object(Bucket=self._bucket, Key=key)["Body"].read()

    async def ensure_bucket(self) -> None:
        await asyncio.to_thread(self._ensure_bucket)

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        await asyncio.to_thread(self._put, key, data, content_type)

    async def get(self, key: str) -> bytes:
        return await asyncio.to_thread(self._get, key)


@lru_cache
def get_object_storage() -> ObjectStorage:
    from app.core.config import get_settings

    s = get_settings()
    return ObjectStorage(s.s3_endpoint, s.s3_access_key, s.s3_secret_key, s.s3_bucket)
```

- [ ] **Step 4: Add SeaweedFS to `compose.dev.yaml`**

Add service (and extend the top-level `volumes:`):

```yaml
  seaweedfs:
    image: chrislusf/seaweedfs:3.80
    # server = master+volume+filer in one; -s3 adds the S3 gateway on :8333
    command: ["server", "-dir=/data", "-s3"]
    ports:
      - "8333:8333"
    volumes:
      - seaweedfs_data:/data
    healthcheck:
      test: ["CMD-SHELL", "wget -q --spider http://localhost:8333/ || exit 1"]
      interval: 5s
      timeout: 5s
      retries: 10
```

```yaml
volumes:
  postgres_data:
  seaweedfs_data:
```

Then `docker compose -f compose.yaml -f compose.dev.yaml up -d seaweedfs` and rerun the test — expected PASS.

- [ ] **Step 5: Commit**

```bash
git add server/app/storage compose.dev.yaml server/tests/integration/test_storage_s3.py
git commit -m "feat(m4): ObjectStorage seam over SeaweedFS S3 gateway + compose service"
```

---

### Task 5: JobQueue seam + Redis in compose

**Files:**
- Create: `server/app/queueing/__init__.py` (empty), `server/app/queueing/redis_queue.py`
- Modify: `compose.dev.yaml`
- Test: `server/tests/integration/test_job_queue.py`

**Interfaces:**
- Produces: `JobQueue` with `async push(job_id: str) -> None`, `async pop(timeout: int = 5) -> str | None` (FIFO: RPUSH+BLPOP), `async clear() -> None`, `async close() -> None`; cached factory `get_job_queue()`.

- [ ] **Step 1: Failing integration test**

`server/tests/integration/test_job_queue.py`:

```python
"""Redis transport round-trip (skips if Redis is not running)."""

import pytest


@pytest.fixture
async def queue():
    from app.queueing.redis_queue import JobQueue

    q = JobQueue("redis://localhost:6379/0")
    try:
        await q._redis.ping()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"Redis not reachable: {exc}")
    await q.clear()
    yield q
    await q.close()


async def test_push_pop_fifo(queue):
    await queue.push("job-1")
    await queue.push("job-2")
    assert await queue.pop(timeout=1) == "job-1"
    assert await queue.pop(timeout=1) == "job-2"


async def test_pop_empty_returns_none(queue):
    assert await queue.pop(timeout=1) is None
```

- [ ] **Step 2: Run — expect FAIL on missing module**

Run: `uv run pytest tests/integration/test_job_queue.py -v`

- [ ] **Step 3: Implement `server/app/queueing/redis_queue.py`**

```python
"""Redis as pure transport (ADR-0001): job-id messages, nothing else.

The jobs table in Postgres is the source of truth; losing every message
in here costs latency, never correctness — the sweeper re-pushes.
"""

from functools import lru_cache

from redis.asyncio import Redis


class JobQueue:
    def __init__(self, url: str, name: str = "atlas:jobs") -> None:
        self._name = name
        self._redis = Redis.from_url(url, decode_responses=True)

    async def push(self, job_id: str) -> None:
        await self._redis.rpush(self._name, job_id)

    async def pop(self, timeout: int = 5) -> str | None:
        item = await self._redis.blpop(self._name, timeout=timeout)
        return item[1] if item else None

    async def clear(self) -> None:
        await self._redis.delete(self._name)

    async def close(self) -> None:
        await self._redis.aclose()


@lru_cache
def get_job_queue() -> JobQueue:
    from app.core.config import get_settings

    return JobQueue(get_settings().redis_url)
```

- [ ] **Step 4: Add Redis to `compose.dev.yaml`**

```yaml
  redis:
    image: redis:7-alpine
    ports:
      - "6379:6379"
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 5s
      timeout: 5s
      retries: 5
```

`docker compose -f compose.yaml -f compose.dev.yaml up -d redis`; rerun test — expected PASS.

- [ ] **Step 5: Commit**

```bash
git add server/app/queueing compose.dev.yaml server/tests/integration/test_job_queue.py
git commit -m "feat(m4): Redis JobQueue transport seam + compose service"
```

---

### Task 6: Job state machine — claim / record_success / record_failure / reclaim

**Files:**
- Modify: `server/app/repositories/job.py`
- Modify: `server/app/services/job.py`
- Test: `server/tests/integration/test_job_state_machine.py`

**Interfaces:**
- Produces (repository): `claim(job_id, lease_seconds) -> Job | None`, `retry(job_id, delay_seconds) -> None`, `reclaim_expired_leases() -> int`, `due_job_ids(limit=100) -> list[UUID]`.
- Produces (service): `claim(job_id) -> Job | None` (lease from settings), `record_success(job, *, result, document_status=None, document_content=None) -> Job`, `record_failure(job, *, error, retryable) -> Job` (requeues or fails terminally; flips the Document to `failed` on terminal), `reclaim_expired() -> int`, `due_job_ids(limit=100) -> list[UUID]`.
- Consumes: Task 2 columns, Task 3 `create_internal`, `Document` model.

- [ ] **Step 1: Failing integration tests**

`server/tests/integration/test_job_state_machine.py`:

```python
"""State-machine transitions on real Postgres — the heart of durability."""

from datetime import datetime, timedelta, timezone

import pytest

from app.models.document import DocumentStatus
from app.models.job import JobStatus
from app.services.document import DocumentService
from app.services.job import JobService

PAYLOAD = {"document_id": None, "storage_path": "x.pdf"}  # document_id set per test


@pytest.fixture
async def doc_and_job(db_session):
    """A processing document paired with its queued OCR job."""
    doc = await DocumentService(db_session)._create_processing_document(
        title="t", source="upload", file_name="t.pdf", mime_type="application/pdf",
        size_bytes=10, storage_path="x.pdf",
    )
    job, _ = await JobService(db_session).create_internal(
        "ocr_document", payload={"document_id": doc.id, "storage_path": "x.pdf"}
    )
    await db_session.refresh(doc)
    return doc, job


async def test_claim_transitions_to_running_with_lease(db_session, doc_and_job):
    _doc, job = doc_and_job
    claimed = await JobService(db_session).claim(job.id)
    assert claimed is not None
    assert claimed.status is JobStatus.RUNNING
    assert claimed.attempts == 1
    assert claimed.lease_expires_at is not None


async def test_second_claim_of_same_job_returns_none(db_session, doc_and_job):
    _doc, job = doc_and_job
    assert await JobService(db_session).claim(job.id) is not None
    assert await JobService(db_session).claim(job.id) is None


async def test_record_success_completes_job_and_document(db_session, doc_and_job):
    doc, job = doc_and_job
    service = JobService(db_session)
    await service.claim(job.id)
    await service.record_success(
        job, result={"pages": 2}, document_status=DocumentStatus.READY, document_content="ocr text"
    )
    await db_session.refresh(job)
    await db_session.refresh(doc)
    assert job.status is JobStatus.COMPLETED
    assert job.result == {"pages": 2}
    assert doc.status is DocumentStatus.READY
    assert doc.content == "ocr text"


async def test_retryable_failure_requeues_with_delay(db_session, doc_and_job):
    doc, job = doc_and_job
    service = JobService(db_session)
    await service.claim(job.id)
    updated = await service.record_failure(job, error="azure 500", retryable=True)
    assert updated.status is JobStatus.QUEUED
    assert updated.available_at > datetime.now(timezone.utc)
    await db_session.refresh(doc)
    assert doc.status is DocumentStatus.PROCESSING  # not terminal yet


async def test_attempts_exhaustion_fails_job_and_document(db_session, doc_and_job):
    doc, job = doc_and_job
    service = JobService(db_session)
    for _ in range(3):  # max_attempts
        await service.claim(job.id)
        job = await service.record_failure(job, error="azure 500", retryable=True)
    assert job.status is JobStatus.FAILED
    assert job.error == "azure 500"
    await db_session.refresh(doc)
    assert doc.status is DocumentStatus.FAILED


async def test_non_retryable_failure_is_immediately_terminal(db_session, doc_and_job):
    doc, job = doc_and_job
    service = JobService(db_session)
    await service.claim(job.id)
    job = await service.record_failure(job, error="corrupt pdf", retryable=False)
    assert job.status is JobStatus.FAILED
    await db_session.refresh(doc)
    assert doc.status is DocumentStatus.FAILED


async def test_reclaim_expired_lease_requeues(db_session, doc_and_job):
    _doc, job = doc_and_job
    service = JobService(db_session)
    await service.claim(job.id)
    # Simulate worker death: backdate the lease beyond the lease window.
    job.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    await db_session.commit()
    assert await service.reclaim_expired() == 1
    await db_session.refresh(job)
    assert job.status is JobStatus.QUEUED
    assert job.lease_expires_at is None


async def test_due_job_ids_lists_only_due_queued(db_session, doc_and_job):
    _doc, job = doc_and_job
    service = JobService(db_session)
    assert job.id in await service.due_job_ids()
```

- [ ] **Step 2: Run — expect FAIL (no `claim`, no `_create_processing_document`)**

Run: `uv run pytest tests/integration/test_job_state_machine.py -v`

- [ ] **Step 3: Implement repository queries**

Add to `server/app/repositories/job.py` (imports: `datetime as dt`, `update`, `func`, `uuid.UUID`):

```python
    async def claim(self, job_id: object, lease_seconds: int) -> Job | None:
        """Atomically transition queued→running; None if someone else won."""
        statement = (
            update(Job)
            .where(
                Job.id == job_id,
                Job.status == JobStatus.QUEUED,
                Job.available_at <= func.now(),
            )
            .values(
                status=JobStatus.RUNNING,
                lease_expires_at=func.now() + dt.timedelta(seconds=lease_seconds),
                attempts=Job.attempts + 1,
            )
            .returning(Job)
        )
        result = await self._session.execute(statement)
        return result.scalars().first()

    async def retry(self, job_id: object, delay_seconds: int) -> None:
        """Requeue with a delay — delivery before available_at is impossible."""
        statement = (
            update(Job)
            .where(Job.id == job_id)
            .values(
                status=JobStatus.QUEUED,
                lease_expires_at=None,
                available_at=func.now() + dt.timedelta(seconds=delay_seconds),
            )
        )
        await self._session.execute(statement)

    async def reclaim_expired_leases(self) -> int:
        """Running jobs whose lease lapsed (worker died) go back to queued."""
        statement = (
            update(Job)
            .where(Job.status == JobStatus.RUNNING, Job.lease_expires_at < func.now())
            .values(status=JobStatus.QUEUED, lease_expires_at=None, available_at=func.now())
        )
        result = await self._session.execute(statement)
        return result.rowcount or 0

    async def due_job_ids(self, limit: int = 100) -> list[uuid.UUID]:
        statement = (
            select(Job.id)
            .where(Job.status == JobStatus.QUEUED, Job.available_at <= func.now())
            .order_by(Job.available_at)
            .limit(limit)
        )
        result = await self._session.execute(statement)
        return list(result.scalars().all())
```

Add `from app.models.job import Job, JobStatus` (extend existing import) and `from sqlalchemy import func, select, update`.

- [ ] **Step 4: Implement service methods**

Add to `JobService` in `server/app/services/job.py`:

```python
    async def claim(self, job_id: object) -> Job | None:
        job = await self._repository.claim(job_id, get_settings().job_lease_seconds)
        if job is not None:
            await self._session.commit()
        return job

    async def record_success(
        self,
        job: Job,
        *,
        result: dict,
        document_status: DocumentStatus | None = None,
        document_content: str | None = None,
    ) -> Job:
        """Job completed AND document outcome — one transaction (the invariant)."""
        job.status = JobStatus.COMPLETED
        job.result = result
        job.error = None
        await self._apply_document(job, status=document_status, content=document_content)
        await self._session.commit()
        await self._session.refresh(job)
        return job

    async def record_failure(self, job: Job, *, error: str, retryable: bool) -> Job:
        """Retryable + attempts left → queued after delay; else terminal failed."""
        terminal = (not retryable) or job.attempts >= job.max_attempts
        if terminal:
            job.status = JobStatus.FAILED
            job.error = error[:2000]
            await self._apply_document(job, status=DocumentStatus.FAILED)
        else:
            await self._repository.retry(job.id, get_settings().job_retry_delay_seconds)
            await self._session.commit()
            await self._session.refresh(job)
            return job
        await self._session.commit()
        await self._session.refresh(job)
        return job

    async def reclaim_expired(self) -> int:
        count = await self._repository.reclaim_expired_leases()
        await self._session.commit()
        return count

    async def due_job_ids(self, limit: int = 100) -> list[uuid.UUID]:
        return await self._repository.due_job_ids(limit)

    async def _apply_document(
        self, job: Job, *, status: DocumentStatus | None, content: str | None = None
    ) -> None:
        document_id = (job.payload or {}).get("document_id")
        if status is None or document_id is None:
            return
        document = await self._session.get(Document, document_id)
        if document is not None:
            document.status = status
            if content is not None:
                document.content = content
```

Add imports at top: `uuid`, `from app.core.config import get_settings`, `from app.models.document import Document, DocumentStatus`. (The old `create_job`/`CreateJobRequest` were replaced in Task 3.)

- [ ] **Step 5: Add `_create_processing_document` helper to `DocumentService`**

In `server/app/services/document.py` (used by tests now, by `ingest_upload` in Task 7):

```python
    async def _create_processing_document(
        self,
        *,
        title: str,
        source: str,
        file_name: str,
        mime_type: str | None,
        size_bytes: int | None,
        storage_path: str,
    ) -> Document:
        document = Document(
            title=title,
            source=source,
            content="",  # OCR fills this
            status=DocumentStatus.PROCESSING,
            file_name=file_name,
            mime_type=mime_type,
            size_bytes=size_bytes,
            storage_path=storage_path,
        )
        await self._repository.add(document)
        return document
```

Note: NO commit — callers compose it into a larger transaction.

- [ ] **Step 6: Run — expected PASS; then full suite**

Run: `uv run pytest tests/integration/test_job_state_machine.py -v` then `uv run pytest -v`

- [ ] **Step 7: Commit**

```bash
git add server/app/repositories/job.py server/app/services/job.py server/app/services/document.py server/tests/integration/test_job_state_machine.py
git commit -m "feat(m4): job state machine — claim/lease, retry, terminal failure, reclaim"
```

---

### Task 7: Upload service — validation, ingest transaction, idempotent replay

**Files:**
- Modify: `server/app/services/document.py`
- Create: `server/tests/doubles.py`
- Test: `server/tests/integration/test_upload_service.py`

**Interfaces:**
- Produces: `InvalidFileTypeError`, `FileTooLargeError`; `DocumentService.ingest_upload(*, file_bytes: bytes, file_name: str, content_type: str | None, title: str | None, source: str | None, idempotency_key: str | None, storage: ObjectStorage, queue: JobQueue) -> tuple[Document, Job, bool]`.
- Consumes: `ObjectStorage` (Task 4), `JobQueue` (Task 5), `JobService.create_internal` (Task 3).

- [ ] **Step 1: Test doubles** — `server/tests/doubles.py`:

```python
"""In-memory doubles for storage/queue — keep service tests hermetic."""


class InMemoryStorage:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}

    async def ensure_bucket(self) -> None: ...

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        self.objects[key] = (data, content_type)

    async def get(self, key: str) -> bytes:
        return self.objects[key][0]


class FakeQueue:
    def __init__(self) -> None:
        self.items: list[str] = []
        self.fail_on_push = False

    async def push(self, job_id: str) -> None:
        if self.fail_on_push:
            raise ConnectionError("redis down")
        self.items.append(job_id)

    async def clear(self) -> None: ...

    async def close(self) -> None: ...
```

- [ ] **Step 2: Failing integration tests**

`server/tests/integration/test_upload_service.py`:

```python
from uuid import uuid4

import pytest

from app.services.document import DocumentService, FileTooLargeError, InvalidFileTypeError
from tests.doubles import FakeQueue, InMemoryStorage

PDF_BYTES = b"%PDF-1.4\n%% Atlas test pdf\n"


async def _ingest(db_session, *, key=None, data=PDF_BYTES, name="inv.pdf", fail_push=False):
    storage, queue = InMemoryStorage(), FakeQueue()
    queue.fail_on_push = fail_push
    doc, job, created = await DocumentService(db_session).ingest_upload(
        file_bytes=data, file_name=name, content_type="application/pdf",
        title=None, source=None, idempotency_key=key, storage=storage, queue=queue,
    )
    return doc, job, created, storage, queue


async def test_ingest_creates_processing_doc_and_queued_job(db_session):
    doc, job, created, storage, queue = await _ingest(db_session)
    assert created is True
    assert doc.status.value == "processing"
    assert doc.content == ""
    assert doc.title == "inv"  # filename minus extension
    assert doc.source == "upload"
    assert doc.storage_path and doc.storage_path.endswith(".pdf")
    assert storage.objects[doc.storage_path][0] == PDF_BYTES
    assert job.job_type == "ocr_document"
    assert job.payload["document_id"] == doc.id
    assert job.status.value == "queued"
    assert queue.items == [str(job.id)]


async def test_idempotent_replay_returns_original_pair(db_session):
    doc1, job1, created1, _, _ = await _ingest(db_session, key="k-1")
    doc2, job2, created2, _, _ = await _ingest(db_session, key="k-1", data=b"%PDF-1.4 other file")
    assert created2 is False
    assert doc2.id == doc1.id
    assert job2.id == job1.id


async def test_replay_with_different_file_creates_no_second_rows(db_session):
    from sqlalchemy import func, select

    from app.models.document import Document
    from app.models.job import Job

    await _ingest(db_session, key="k-2")
    await _ingest(db_session, key="k-2", data=b"%PDF-1.4 evil twin", name="twin.pdf")
    assert await db_session.scalar(select(func.count()).select_from(Document)) == 1
    assert await db_session.scalar(select(func.count()).select_from(Job)) == 1


async def test_rejects_non_pdf_bytes(db_session):
    with pytest.raises(InvalidFileTypeError):
        await _ingest(db_session, data=b"<html>not a pdf</html>", name="fake.pdf")


async def test_rejects_oversize(db_session, monkeypatch):
    from app.core.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setenv("ATLAS_UPLOAD_MAX_BYTES", "10")
    try:
        with pytest.raises(FileTooLargeError):
            await _ingest(db_session)
    finally:
        get_settings.cache_clear()


async def test_redis_outage_does_not_break_upload(db_session):
    doc, job, created, _, queue = await _ingest(db_session, fail_push=True)
    assert created is True  # 202-path semantics: sweeper will deliver
    assert queue.items == []
```

- [ ] **Step 3: Run — expect FAIL (no `ingest_upload`)**

Run: `uv run pytest tests/integration/test_upload_service.py -v`

- [ ] **Step 4: Implement in `DocumentService`**

```python
PDF_MAGIC = b"%PDF-"
```

```python
class InvalidFileTypeError(Exception):
    """Bytes are not a PDF — rejected before any write."""


class FileTooLargeError(Exception):
    """Upload exceeds ATLAS_UPLOAD_MAX_BYTES — rejected before any write."""
```

```python
    async def ingest_upload(
        self,
        *,
        file_bytes: bytes,
        file_name: str,
        content_type: str | None,
        title: str | None,
        source: str | None,
        idempotency_key: str | None,
        storage: ObjectStorage,
        queue: JobQueue,
    ) -> tuple[Document, Job, bool]:
        """Upload → object + Document(processing) + Job(queued), one txn.

        The Redis push happens AFTER commit and is best-effort: the
        sweeper re-pushes due jobs, so a Redis outage costs latency,
        not durability (ADR-0001).
        """
        settings = get_settings()
        if not file_bytes.startswith(PDF_MAGIC):
            raise InvalidFileTypeError(file_name)
        if len(file_bytes) > settings.upload_max_bytes:
            raise FileTooLargeError(len(file_bytes))

        key = f"{uuid.uuid4()}.pdf"
        await storage.put(key, file_bytes, content_type or "application/pdf")

        document = await self._create_processing_document(
            title=(title or file_name.rsplit(".", 1)[0] or file_name)[:512],
            source=(source or "upload")[:255],
            file_name=file_name[:255],
            mime_type=content_type,
            size_bytes=len(file_bytes),
            storage_path=key,
        )
        job, created = await JobService(self._session).create_internal(
            "ocr_document",
            payload={"document_id": document.id, "storage_path": key},
            idempotency_key=idempotency_key,
        )
        if created:
            try:
                await queue.push(str(job.id))
            except Exception:  # noqa: BLE001 - transport is best-effort
                pass  # sweeper delivers (Task 9)
            return document, job, True
        # Idempotent replay: fetch the ORIGINAL document via job payload.
        replayed = await self._repository.get_by_id((job.payload or {}).get("document_id"))
        return replayed, job, False
```

Add imports: `uuid`, `from app.core.config import get_settings`, `from app.models.document import Document, DocumentStatus`, `from app.models.job import Job`, `from app.queueing.redis_queue import JobQueue`, `from app.services.job import JobService`, `from app.storage.s3 import ObjectStorage` (TYPE_CHECKING for the last two is fine — but direct imports are simpler; use them).

- [ ] **Step 5: Run — expected PASS; full suite green**

Run: `uv run pytest tests/integration/test_upload_service.py -v && uv run pytest -v`

- [ ] **Step 6: Commit**

```bash
git add server/app/services/document.py server/tests/doubles.py server/tests/integration/test_upload_service.py
git commit -m "feat(m4): upload ingest — validate, store object, doc+job one txn, replay, best-effort enqueue"
```

---

### Task 8: `POST /documents` multipart route + response schemas

**Files:**
- Modify: `server/app/api/routes/documents.py`
- Modify: `server/app/schemas/document.py`
- Modify: `server/tests/integration/test_documents_crud.py`
- Modify: `server/tests/unit/test_documents_validation.py`
- Modify: `server/tests/integration/conftest.py`

**Interfaces:**
- Produces: `POST /documents` multipart (`file`, optional `title`/`source` form fields, `Idempotency-Key` header) → 202 `{"document": {...}, "job_id": "..."}` / 200 replay; 415 non-PDF; 413 oversize. `DocumentResponse` gains `status, file_name, mime_type, size_bytes, storage_path`. `DocumentCreate` is DELETED; `DocumentUpdate` stays.
- Consumes: `DocumentService.ingest_upload` (Task 7), `get_object_storage`/`get_job_queue` factories (Tasks 4–5).

- [ ] **Step 1: Extend `DocumentResponse`, delete `DocumentCreate`**

In `server/app/schemas/document.py`: remove `DocumentCreate`; add `from app.models.document import DocumentStatus` and to `DocumentResponse`:

```python
    status: DocumentStatus
    file_name: str | None
    mime_type: str | None
    size_bytes: int | None
    storage_path: str | None
```

- [ ] **Step 2: Add upload-aware fixtures and override deps in `client`**

In `server/tests/integration/conftest.py`, add the doubles fixtures and REPLACE the existing `client` fixture with this version (it layers storage/queue overrides on top of the existing `get_db` override):

```python
@pytest.fixture
def fake_storage():
    from tests.doubles import InMemoryStorage

    return InMemoryStorage()


@pytest.fixture
def fake_queue():
    from tests.doubles import FakeQueue

    return FakeQueue()

```

```python
@pytest.fixture
async def client(db_session, fake_storage, fake_queue):
    """Async API client: this test's session + in-memory storage/queue."""
    from app.main import app
    from app.queueing.redis_queue import get_job_queue
    from app.storage.s3 import get_object_storage

    async def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_object_storage] = lambda: fake_storage
    app.dependency_overrides[get_job_queue] = lambda: fake_queue
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as test_client:
        yield test_client
    app.dependency_overrides.clear()
```

- [ ] **Step 3: Rewrite CRUD tests for multipart + write upload API tests**

`server/tests/integration/test_documents_crud.py` — replace JSON-create usage with multipart uploads:

```python
PDF = (b"%PDF-1.4\n%% Atlas test\n", "application/pdf")


def _upload(**fields):
    return {
        "files": {"file": (fields.pop("file_name", "doc.pdf"), PDF[0], PDF[1])},
        "data": {k: str(v) for k, v in fields.items()} if fields else None,
    }


async def test_upload_returns_202_with_document_and_job(client):
    resp = await client.post("/documents", **_upload(title="Invoice 1", source="acme"))
    assert resp.status_code == 202
    body = resp.json()
    assert body["document"]["status"] == "processing"
    assert body["document"]["title"] == "Invoice 1"
    assert body["document"]["content"] == ""
    assert isinstance(body["job_id"], str)


async def test_list_and_get_reflect_upload(client):
    uploaded = (await client.post("/documents", **_upload())) .json()["document"]
    listed = (await client.get("/documents")).json()
    assert [d["id"] for d in listed] == [uploaded["id"]]
    got = (await client.get(f"/documents/{uploaded['id']}")).json()
    assert got["status"] == "processing"
    assert got["storage_path"].endswith(".pdf")


async def test_put_still_updates_fields(client):
    uploaded = (await client.post("/documents", **_upload(title="Old"))).json()["document"]
    resp = await client.put(f"/documents/{uploaded['id']}", json={"title": "New"})
    assert resp.status_code == 200
    assert resp.json()["title"] == "New"


async def test_get_missing_404(client):
    assert (await client.get("/documents/99999")).status_code == 404
```

New file `server/tests/integration/test_upload_api.py` (Review Focus 1, 2, 5 at the API level):

```python
PDF = b"%PDF-1.4\n%% Atlas test\n"


def _upload(key=None, data=PDF, name="inv.pdf", title=None):
    kwargs = {"files": {"file": (name, data, "application/pdf")}}
    form = {}
    if title:
        form["title"] = title
    if form:
        kwargs["data"] = form
    if key:
        kwargs["headers"] = {"Idempotency-Key": key}
    return kwargs


async def test_replay_returns_200_with_original(client):
    first = await client.post("/documents", **_upload(key="api-1"))
    assert first.status_code == 202
    second = await client.post("/documents", **_upload(key="api-1", data=b"%PDF-1.4 twin"))
    assert second.status_code == 200
    assert second.json()["document"]["id"] == first.json()["document"]["id"]
    assert second.json()["job_id"] == first.json()["job_id"]


async def test_non_pdf_rejected_415(client, fake_storage):
    resp = await client.post("/documents", **_upload(data=b"not magic", name="evil.pdf"))
    assert resp.status_code == 415
    assert fake_storage.objects == {}  # nothing written


async def test_oversize_rejected_413(client, fake_storage, monkeypatch):
    from app.core.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setenv("ATLAS_UPLOAD_MAX_BYTES", "16")
    try:
        resp = await client.post("/documents", **_upload(data=PDF + b"x" * 32))
        assert resp.status_code == 413
        assert fake_storage.objects == {}
    finally:
        get_settings.cache_clear()


async def test_title_defaults_to_filename(client):
    resp = await client.post("/documents", **_upload(name="quarterly.pdf"))
    assert resp.json()["document"]["title"] == "quarterly"
```

- [ ] **Step 4: Run — expect FAIL (route still JSON)**

Run: `uv run pytest tests/integration/test_documents_crud.py tests/integration/test_upload_api.py -v`

- [ ] **Step 5: Implement the route**

`server/app/api/routes/documents.py` — full replacement:

```python
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, UploadFile, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.queueing.redis_queue import JobQueue, get_job_queue
from app.schemas.document import DocumentResponse, DocumentUpdate
from app.services.document import (
    DocumentService,
    FileTooLargeError,
    InvalidFileTypeError,
)
from app.storage.s3 import ObjectStorage, get_object_storage

router = APIRouter(prefix="/documents", tags=["Documents"])

SessionDep = Annotated[AsyncSession, Depends(get_db)]
IdempotencyKey = Annotated[str | None, Header(alias="Idempotency-Key")]
StorageDep = Annotated[ObjectStorage, Depends(get_object_storage)]
QueueDep = Annotated[JobQueue, Depends(get_job_queue)]


def get_document_service(session: SessionDep) -> DocumentService:
    return DocumentService(session)


ServiceDep = Annotated[DocumentService, Depends(get_document_service)]


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    service: ServiceDep,
    storage: StorageDep,
    queue: QueueDep,
    file: Annotated[UploadFile, File()],
    title: Annotated[str | None, Form(max_length=512)] = None,
    source: Annotated[str | None, Form(max_length=255)] = None,
    idempotency_key: IdempotencyKey = None,
) -> JSONResponse:
    """Ingest a PDF: object + Document(processing) + Job(queued), one txn.

    202 on first upload; 200 with the ORIGINAL pair when an
    Idempotency-Key replays (key owns identity).
    """
    file_bytes = await file.read()
    try:
        document, job, created = await service.ingest_upload(
            file_bytes=file_bytes,
            file_name=file.filename or "upload.pdf",
            content_type=file.content_type,
            title=title,
            source=source,
            idempotency_key=idempotency_key,
            storage=storage,
            queue=queue,
        )
    except InvalidFileTypeError:
        raise HTTPException(status_code=415, detail="Only PDF uploads are accepted") from None
    except FileTooLargeError:
        raise HTTPException(status_code=413, detail="File exceeds the size limit") from None
    body = {
        "document": DocumentResponse.model_validate(document).model_dump(mode="json"),
        "job_id": str(job.id),
    }
    code = status.HTTP_202_ACCEPTED if created else status.HTTP_200_OK
    return JSONResponse(status_code=code, content=body)


@router.get("", response_model=list[DocumentResponse])
async def list_documents(
    service: ServiceDep,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[DocumentResponse]:
    documents = await service.list_documents(limit=limit, offset=offset)
    return [DocumentResponse.model_validate(doc) for doc in documents]


@router.get("/{document_id}", response_model=DocumentResponse)
async def get_document(document_id: int, service: ServiceDep) -> DocumentResponse:
    document = await service.get_document(document_id)
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return DocumentResponse.model_validate(document)


@router.put("/{document_id}", response_model=DocumentResponse)
async def update_document(
    document_id: int, payload: DocumentUpdate, service: ServiceDep
) -> DocumentResponse:
    document = await service.update_document(document_id, payload)
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return DocumentResponse.model_validate(document)
```

`UploadFile` (not raw `bytes`) is required so FastAPI fills `.filename`/`.content_type` from the multipart part — the tests' `(name, data, mime)` tuples then reach the service unchanged.

- [ ] **Step 6: Update `tests/unit/test_documents_validation.py`**

Delete `DocumentCreate` tests; keep `DocumentUpdate` partial-update tests. Add nothing else (upload validation is covered by integration tests in Step 3).

- [ ] **Step 7: Run full suite — expected PASS**

Run: `uv run pytest -v`

- [ ] **Step 8: Commit**

```bash
git add server/app/api/routes/documents.py server/app/schemas/document.py server/tests
git commit -m "feat(m4): POST /documents becomes async PDF upload (202/200, 415/413)"
```

---

### Task 9: Worker pipeline — process_one + sweeper (fake handler)

**Files:**
- Create: `server/app/worker/__init__.py` (empty), `server/app/worker/pipeline.py`
- Test: `server/tests/integration/test_worker_pipeline.py`

**Interfaces:**
- Produces: `HandlerResult(result: dict, document_content: str | None = None)` dataclass; `Handler = Callable[[Job], Awaitable[HandlerResult]]`; `NonRetryableError(Exception)`; `WorkerDeps(session_factory, queue: JobQueue, handlers: dict[str, Handler])`; `async process_one(deps: WorkerDeps, job_id) -> str` returning `"completed" | "requeued" | "failed" | "not_claimed"`; `async run_sweep_once(deps: WorkerDeps) -> int` (reclaims expired leases, pushes due job ids).
- Consumes: `JobService` claim/record_* (Task 6), `JobQueue` (Task 5).

- [ ] **Step 1: Failing integration tests**

`server/tests/integration/test_worker_pipeline.py`:

```python
"""Full lifecycle through process_one with a FAKE handler — no Azure here."""

from datetime import datetime, timedelta, timezone

import pytest

from app.models.document import DocumentStatus
from app.models.job import JobStatus
from app.services.document import DocumentService
from app.services.job import JobService
from app.worker.pipeline import HandlerResult, NonRetryableError, WorkerDeps, process_one, run_sweep_once
from tests.doubles import FakeQueue, InMemoryStorage


async def _seed(db_session):
    doc = await DocumentService(db_session)._create_processing_document(
        title="t", source="upload", file_name="t.pdf", mime_type="application/pdf",
        size_bytes=10, storage_path="t.pdf",
    )
    job, _ = await JobService(db_session).create_internal(
        "ocr_document", payload={"document_id": doc.id, "storage_path": "t.pdf"}
    )
    await db_session.refresh(doc)
    return doc, job


def _deps(db_session, handler):
    return WorkerDeps(session_factory=lambda: _session_ctx(db_session), queue=FakeQueue(), handlers={"ocr_document": handler})


class _session_ctx:
    """process_one opens its own session per job; in tests we reuse the fixture session."""

    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *exc):
        return False


async def test_happy_path_completes(db_session):
    doc, job = await _seed(db_session)

    async def handler(job):
        return HandlerResult(result={"pages": 3}, document_content="extracted words")

    deps = _deps(db_session, handler)
    assert await process_one(deps, job.id) == "completed"
    await db_session.refresh(job)
    await db_session.refresh(doc)
    assert job.status is JobStatus.COMPLETED
    assert job.result == {"pages": 3}
    assert doc.status is DocumentStatus.READY
    assert doc.content == "extracted words"


async def test_retryable_error_requeues(db_session):
    doc, job = await _seed(db_session)

    async def handler(job):
        raise RuntimeError("azure 503")

    assert await process_one(_deps(db_session, handler), job.id) == "requeued"
    await db_session.refresh(job)
    assert job.status is JobStatus.QUEUED
    assert job.attempts == 1
    await db_session.refresh(doc)
    assert doc.status is DocumentStatus.PROCESSING


async def test_non_retryable_error_fails_immediately(db_session):
    doc, job = await _seed(db_session)

    async def handler(job):
        raise NonRetryableError("encrypted pdf")

    assert await process_one(_deps(db_session, handler), job.id) == "failed"
    await db_session.refresh(job)
    await db_session.refresh(doc)
    assert job.status is JobStatus.FAILED
    assert job.error == "encrypted pdf"
    assert doc.status is DocumentStatus.FAILED


async def test_retry_exhaustion_fails(db_session):
    doc, job = await _seed(db_session)

    async def handler(job):
        raise RuntimeError("always down")

    deps = _deps(db_session, handler)
    for _ in range(3):
        assert await process_one(deps, job.id) in ("requeued", "failed")
        # make it immediately due again (skip the 30s delay)
        from sqlalchemy import update
        from app.models.job import Job
        await db_session.execute(update(Job).where(Job.id == job.id).values(available_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
        await db_session.commit()
    await db_session.refresh(job)
    assert job.status is JobStatus.FAILED
    assert job.attempts == 3


async def test_duplicate_wake_up_is_harmless(db_session):
    _doc, job = await _seed(db_session)

    async def handler(job):
        return HandlerResult(result={})

    deps = _deps(db_session, handler)
    assert await process_one(deps, job.id) == "completed"
    assert await process_one(deps, job.id) == "not_claimed"


async def test_unknown_job_type_fails(db_session):
    from app.services.job import JobService

    job, _ = await JobService(db_session).create_internal("ocr_document")
    deps = WorkerDeps(session_factory=lambda: _session_ctx(db_session), queue=FakeQueue(), handlers={})
    assert await process_one(deps, job.id) == "failed"


async def test_sweeper_reclaims_expired_lease_and_pushes_due(db_session):
    doc, job = await _seed(db_session)
    await JobService(db_session).claim(job.id)  # now running
    job.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)  # worker died
    await db_session.commit()

    queue = FakeQueue()
    deps = WorkerDeps(session_factory=lambda: _session_ctx(db_session), queue=queue, handlers={})
    pushed = await run_sweep_once(deps)
    assert pushed >= 1
    assert str(job.id) in queue.items
    await db_session.refresh(job)
    assert job.status is JobStatus.QUEUED
```

- [ ] **Step 2: Run — expect FAIL (no `app.worker`)**

Run: `uv run pytest tests/integration/test_worker_pipeline.py -v`

- [ ] **Step 3: Implement `server/app/worker/pipeline.py`**

```python
"""Worker pipeline: claim → dispatch → record. Transport-fed, Postgres-true."""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.document import DocumentStatus
from app.models.job import Job
from app.queueing.redis_queue import JobQueue
from app.services.job import JobService

logger = logging.getLogger(__name__)


@dataclass
class HandlerResult:
    """A handler's outcome: Job result payload + optional document text."""

    result: dict
    document_content: str | None = None


Handler = Callable[[Job], Awaitable[HandlerResult]]


class NonRetryableError(Exception):
    """The job can never succeed — skip retries, go terminal."""


@dataclass
class WorkerDeps:
    session_factory: Callable[[], AsyncSession]
    queue: JobQueue
    handlers: dict[str, Handler] = field(default_factory=dict)


async def process_one(deps: WorkerDeps, job_id: UUID) -> str:
    """Run a single job end-to-end. Returns its terminal disposition."""
    async with deps.session_factory() as session:
        service = JobService(session)
        job = await service.claim(job_id)
        if job is None:
            return "not_claimed"  # duplicate wake-up or someone else won

        handler = deps.handlers.get(job.job_type)
        if handler is None:  # pragma: no cover - whitelist blocks this at create
            job = await service.record_failure(job, error=f"no handler: {job.job_type}", retryable=False)
            return "failed"
        try:
            outcome = await handler(job)
        except NonRetryableError as exc:
            job = await service.record_failure(job, error=str(exc), retryable=False)
            return "failed"
        except Exception as exc:  # noqa: BLE001 - the worker must survive its jobs
            logger.warning("job %s attempt %s failed: %s", job.id, job.attempts, exc)
            job = await service.record_failure(job, error=str(exc), retryable=True)
            return "requeued" if job.status.value == "queued" else "failed"

        job = await service.record_success(
            job,
            result=outcome.result,
            document_status=DocumentStatus.READY,
            document_content=outcome.document_content,
        )
        return "completed"


async def run_sweep_once(deps: WorkerDeps) -> int:
    """Crash recovery + retry delay delivery + Redis-loss repair, in one pass."""
    async with deps.session_factory() as session:
        service = JobService(session)
        reclaimed = await service.reclaim_expired()
        due = await service.due_job_ids()
    for job_id in due:
        try:
            await deps.queue.push(str(job_id))
        except Exception:  # noqa: BLE001 - Redis down: next sweep retries
            logger.warning("queue push failed for %s", job_id)
    if reclaimed:
        logger.info("sweeper reclaimed %s expired job(s)", reclaimed)
    return len(due)
```

Note: `WorkerDeps.session_factory` is `async_sessionmaker` in production (it's an `AsyncSession` context manager) — tests wrap the shared fixture session in `_session_ctx`. In `__main__` (Task 11) pass `get_async_session_factory()` directly.

- [ ] **Step 4: Run — expected PASS; then full suite**

Run: `uv run pytest tests/integration/test_worker_pipeline.py -v && uv run pytest -v`

- [ ] **Step 5: Commit**

```bash
git add server/app/worker server/tests/integration/test_worker_pipeline.py
git commit -m "feat(m4): worker pipeline — claim/dispatch/record + sweeper"
```

---

### Task 10: Azure OCR handler + error classification + live smoke test

**Files:**
- Create: `server/app/worker/handlers/__init__.py`, `server/app/worker/handlers/ocr.py`
- Modify: `server/pyproject.toml` (pytest marker)
- Test: `server/tests/unit/test_error_classification.py`, `server/tests/integration/test_live_azure.py`, `server/tests/fixtures/live_sample.pdf` (NOT committed — user-provided real PDF)

**Interfaces:**
- Produces: `classify_azure_status(status_code: int, message: str) -> Exception` (returns `NonRetryableError` for 4xx except 429, the message otherwise); `build_ocr_handler(storage: ObjectStorage, settings: Settings) -> Handler`; `default_handlers(storage, settings) -> dict[str, Handler]`.
- Consumes: `HandlerResult`/`NonRetryableError`/`Handler` (Task 9), `ObjectStorage` (Task 4), `job.payload["storage_path"]`.

- [ ] **Step 1: Failing unit test for classification**

`server/tests/unit/test_error_classification.py`:

```python
from app.worker.handlers.ocr import classify_azure_status
from app.worker.pipeline import NonRetryableError


def test_429_is_retryable():
    exc = classify_azure_status(429, "too busy")
    assert not isinstance(exc, NonRetryableError)


def test_5xx_is_retryable():
    assert not isinstance(classify_azure_status(503, "down"), NonRetryableError)


def test_401_is_non_retryable():
    assert isinstance(classify_azure_status(401, "bad key"), NonRetryableError)


def test_400_is_non_retryable():
    assert isinstance(classify_azure_status(400, "corrupt pdf"), NonRetryableError)
```

- [ ] **Step 2: Run — expect FAIL (module missing)**

Run: `uv run pytest tests/unit/test_error_classification.py -v`

- [ ] **Step 3: Implement the handler**

`server/app/worker/handlers/__init__.py`:

```python
from app.core.config import Settings
from app.storage.s3 import ObjectStorage
from app.worker.handlers.ocr import build_ocr_handler
from app.worker.pipeline import Handler


def default_handlers(storage: ObjectStorage, settings: Settings) -> dict[str, Handler]:
    """The handler registry — job_type → callable. Stage 2 joins here."""
    return {"ocr_document": build_ocr_handler(storage, settings)}
```

`server/app/worker/handlers/ocr.py`:

```python
"""OCR stage: PDF bytes → Azure prebuilt-layout → text + raw JSON artifact."""

import asyncio
import json
import logging

from azure.ai.documentintelligence import DocumentAnalysisClient
from azure.ai.documentintelligence.models import AnalyzeDocumentRequest
from azure.core.credentials import AzureKeyCredential

from app.worker.pipeline import HandlerResult, NonRetryableError

logger = logging.getLogger(__name__)


def classify_azure_status(status_code: int, message: str) -> Exception:
    """4xx (except 429) will never succeed on retry — go terminal."""
    if status_code == 429 or status_code >= 500:
        return RuntimeError(f"azure {status_code}: {message}")
    return NonRetryableError(f"azure {status_code}: {message}")


def build_ocr_handler(storage, settings) -> "Handler":  # noqa: F821 - circular-safe hint
    client = DocumentAnalysisClient(
        settings.azure_document_intelligence_endpoint,
        AzureKeyCredential(settings.azure_document_intelligence_key),
    )

    async def handle_ocr(job) -> HandlerResult:
        key = job.payload["storage_path"]
        pdf_bytes = await storage.get(key)
        try:
            # Sync SDK — both the submit and the LRO polling run in threads.
            poller = await asyncio.to_thread(
                client.begin_analyze_document,
                "prebuilt-layout",
                AnalyzeDocumentRequest(bytes_source=pdf_bytes),
                content_type="application/json",
            )
            analyzed = await asyncio.to_thread(poller.result, 600)
        except Exception as exc:  # narrow below
            status_code = getattr(exc, "status_code", None)
            if status_code is not None:
                raise classify_azure_status(status_code, str(exc)) from exc
            raise  # network/timeout — retryable

        content = analyzed.content or ""
        pages = len(analyzed.pages) if analyzed.pages else 0
        stem = key.rsplit(".", 1)[0]
        ocr_key = f"{stem}.ocr.json"
        await storage.put(ocr_key, json.dumps(analyzed.to_dict()).encode(), "application/json")
        logger.info("ocr done: job=%s pages=%s chars=%s", job.id, pages, len(content))
        return HandlerResult(
            result={"pages": pages, "ocr_object_key": ocr_key},
            document_content=content,
        )

    return handle_ocr
```

(Register the marker in `server/pyproject.toml` `[tool.pytest.ini_options]`:)

```toml
markers = ["live_azure: hits real Azure Document Intelligence (deselect with -m 'not live_azure')"]
```

- [ ] **Step 4: Unit tests green, then the live smoke test**

Run: `uv run pytest tests/unit/test_error_classification.py -v` — expected PASS.

`server/tests/integration/test_live_azure.py`:

```python
"""One real PDF through real Azure. Opt-in: ATLAS_LIVE_AZURE=1 and a real
invoice PDF at server/tests/fixtures/live_sample.pdf (never committed)."""

import os
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.live_azure,
    pytest.mark.skipif(os.environ.get("ATLAS_LIVE_AZURE") != "1", reason="set ATLAS_LIVE_AZURE=1"),
    pytest.mark.skipif(
        not Path(__file__).parent.joinpath("fixtures/live_sample.pdf").exists(),
        reason="place a real PDF at tests/fixtures/live_sample.pdf",
    ),
]


async def test_live_ocr_end_to_end(db_session):
    from app.core.config import get_settings
    from app.services.document import DocumentService
    from app.services.job import JobService
    from app.storage.s3 import ObjectStorage, get_object_storage
    from app.worker.handlers import default_handlers
    from app.worker.pipeline import WorkerDeps, process_one

    get_object_storage.cache_clear()
    storage = get_object_storage()
    await storage.ensure_bucket()
    pdf = Path(__file__).parent.joinpath("fixtures/live_sample.pdf").read_bytes()

    doc, job, created = await DocumentService(db_session).ingest_upload(
        file_bytes=pdf, file_name="live_sample.pdf", content_type="application/pdf",
        title="live", source=None, idempotency_key=None,
        storage=storage, queue=_NoopQueue(),
    )
    assert created

    class _Factory:
        async def __aenter__(self):
            return db_session

        async def __aexit__(self, *exc):
            return False

    deps = WorkerDeps(session_factory=_Factory, queue=_NoopQueue(), handlers=default_handlers(storage, get_settings()))
    outcome = await process_one(deps, job.id)
    await db_session.refresh(job)
    await db_session.refresh(doc)
    assert outcome == "completed", f"job error: {job.error}"
    assert doc.status.value == "ready"
    assert len(doc.content) > 0
    assert job.result["pages"] >= 1


class _NoopQueue:
    async def push(self, job_id): ...

    async def clear(self): ...

    async def close(self): ...
```

Run (after the user drops a real invoice PDF at `server/tests/fixtures/live_sample.pdf`, with real creds in `server/.env` and SeaweedFS up):

```bash
ATLAS_LIVE_AZURE=1 uv run pytest tests/integration/test_live_azure.py -v -m live_azure
```

Expected: PASS. Without the env var, the suite deselects it (`uv run pytest -m "not live_azure"` is the default posture).

- [ ] **Step 5: Commit**

```bash
git add server/app/worker/handlers server/tests/unit/test_error_classification.py server/tests/integration/test_live_azure.py server/pyproject.toml
git commit -m "feat(m4): Azure prebuilt-layout OCR handler, error classification, live smoke test"
```

---

### Task 11: Worker entrypoint, compose wiring, pool budget, end-to-end check

**Files:**
- Create: `server/app/worker/__main__.py`
- Modify: `compose.dev.yaml`
- Test: manual end-to-end (steps below) + full suite

**Interfaces:**
- Produces: `python -m app.worker` — the long-running consumer (BLPOP 5s + sweeper every 30s, SIGTERM-graceful).
- Consumes: `WorkerDeps`, `process_one`, `run_sweep_once`, `default_handlers`, `get_job_queue`, `get_object_storage`, `get_async_session_factory`.

- [ ] **Step 1: Implement `server/app/worker/__main__.py`**

```python
"""Worker entrypoint: python -m app.worker.

Two tasks share one loop:
  consumer — BLPOP the Redis list, run each claimed job to completion.
  sweeper  — every 30s: reclaim expired leases, re-push due queued jobs.
SIGTERM finishes the current job, then exits (the lease covers a kill -9).
"""

import asyncio
import logging
import signal

from app.core.config import get_settings
from app.db.session import get_async_session_factory
from app.queueing.redis_queue import get_job_queue
from app.storage.s3 import get_object_storage
from app.worker.handlers import default_handlers
from app.worker.pipeline import WorkerDeps, process_one, run_sweep_once

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
logger = logging.getLogger("atlas.worker")

BRPOP_TIMEOUT_S = 5
SWEEP_INTERVAL_S = 30


async def main() -> None:
    settings = get_settings()
    storage = get_object_storage()
    await storage.ensure_bucket()
    deps = WorkerDeps(
        session_factory=get_async_session_factory(),
        queue=get_job_queue(),
        handlers=default_handlers(storage, settings),
    )

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)  # finish current job, then exit

    async def consumer() -> None:
        while not stop.is_set():
            job_id = await deps.queue.pop(timeout=BRPOP_TIMEOUT_S)
            if job_id is None:
                continue
            logger.info("claimed wake-up %s", job_id)
            try:
                outcome = await process_one(deps, job_id)
                logger.info("job %s -> %s", job_id, outcome)
            except Exception:  # noqa: BLE001 - the loop must survive its jobs
                logger.exception("process_one crashed for %s", job_id)

    async def sweeper() -> None:
        while not stop.is_set():
            try:
                await run_sweep_once(deps)
            except Exception:  # noqa: BLE001
                logger.exception("sweep failed")
            try:
                await asyncio.wait_for(stop.wait(), timeout=SWEEP_INTERVAL_S)
            except TimeoutError:
                pass  # sweep interval elapsed

    logger.info("worker up (lease=%ss, retry_delay=%ss)", settings.job_lease_seconds, settings.job_retry_delay_seconds)
    await asyncio.gather(consumer(), sweeper())
    logger.info("worker stopped cleanly")


if __name__ == "__main__":
    asyncio.run(main())
```

(If `add_signal_handler` misbehaves on the dev host, run the worker only in Docker where it is Linux.)

- [ ] **Step 2: Wire compose — worker service + in-network URLs + pool budget**

In `compose.dev.yaml`:

- `server` service `environment:` — add, and CHANGE the pool comment/math:

```yaml
      ATLAS_REDIS_URL: redis://redis:6379/0
      ATLAS_S3_ENDPOINT: http://seaweedfs:8333
      # Pool budget: 4 uvicorn workers x (19+5) = 96, worker 4 → 100 = max_connections
      ATLAS_POOL_SIZE: 19
```

- New worker service:

```yaml
  worker:
    build:
      context: ./server
      dockerfile: Dockerfile
      target: development
    command: ["python", "-m", "app.worker"]
    env_file:
      - ./server/.env
    environment:
      ATLAS_DATABASE_URL: postgresql+psycopg_async://atlas:atlas@postgres:5432/atlas
      ATLAS_REDIS_URL: redis://redis:6379/0
      ATLAS_S3_ENDPOINT: http://seaweedfs:8333
      # Worker budget: 4 conns of the 100-connection ceiling (API takes 96).
      ATLAS_POOL_SIZE: 4
      ATLAS_MAX_OVERFLOW: 0
    volumes:
      - ./server/app:/app/app
    depends_on:
      postgres:
        condition: service_healthy
      redis:
        condition: service_healthy
```

- [ ] **Step 3: Full automated suite**

```bash
uv run pytest -v
```

Expected: PASS (live smoke deselected).

- [ ] **Step 4: Manual end-to-end in compose**

```bash
docker compose -f compose.yaml -f compose.dev.yaml up -d --build
docker compose -f compose.yaml -f compose.dev.yaml logs -f worker
# in another terminal:
curl -s -X POST http://localhost:8000/documents -F "file=@some-invoice.pdf" -F "title=Test invoice"
# poll until ready:
curl -s http://localhost:8000/documents/1
curl -s http://localhost:8000/jobs/<job_id from upload response>
```

Expected: worker logs `ocr done`, document `status` → `ready`, `content` filled, job `completed` with `result.pages`.

Also verify Redis-loss durability once: `docker compose stop redis` → upload succeeds (202) → `docker compose start redis` → within ~30s the sweeper pushes and the job completes.

- [ ] **Step 5: Commit**

```bash
git add server/app/worker/__main__.py compose.dev.yaml
git commit -m "feat(m4): worker entrypoint + compose wiring (redis/seaweed/worker, pool budget)"
```

---

## Out of scope (do not build)

Auth · webhooks/callbacks · batch upload · `DELETE` endpoints & object GC · `GET /jobs` listing · reprocess endpoint · stage 2 (LLM invoice processing) · Next.js client · backoff beyond fixed 30s · idempotency-key/payload mismatch detection.
