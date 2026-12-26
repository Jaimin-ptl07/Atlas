# Atlas server

FastAPI control plane. Python 3.13, managed with uv.

## Setup

From `server/`:

```bash
cp .env.example .env    # if you do not have one
uv sync
docker compose -f ../compose.yaml -f ../compose.dev.yaml up -d postgres redis seaweedfs
uv run alembic upgrade head
```

Redis and SeaweedFS are needed only by the legacy document pipeline and its tests.

Run the whole development stack, from the repository root:

```bash
docker compose -f compose.yaml -f compose.dev.yaml up -d --build
```

To run only the API outside Docker:

```bash
uv run uvicorn app.main:app --reload
```

On Windows add `--loop asyncio:SelectorEventLoop`. psycopg cannot use the default
Windows event loop, so without it every database request fails and `/ready` returns 503.

## Checks

```bash
uv run ruff check .
uv run pytest tests/unit
uv run pytest tests/integration -m "not live_azure"
```

Integration tests need PostgreSQL and **skip** if it refuses the connection, so check
the skip count. They create and drop their own database, `atlas_test`. To run groups
at the same time, give each its own database with `ATLAS_TEST_DB`:

```bash
ATLAS_TEST_DB=atlas_test_a uv run pytest tests/integration/test_jobs_api.py
```

Do not run `test_mvcc.py` or `test_migrations.py` twice at once: each uses a fixed
database name.

CI (`.github/workflows/ci.yml`) runs all of these and fails if an integration test skips.

## Configuration

Settings come from `ATLAS_*` environment variables or `.env`; see `.env.example`.

- Development: defaults point at the local Compose services.
- Tests: same server, separate `atlas_test` database.
- Production: `ATLAS_ENVIRONMENT=production` requires an explicit
  `ATLAS_DATABASE_URL`. Run migrations from a checkout; the production image does
  not contain them.

## Migrations

```bash
uv run alembic revision --autogenerate -m "describe the change"
uv run alembic upgrade head
```

New models must be imported in `app/model_registry.py`.
