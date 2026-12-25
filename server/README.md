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

## Migrations

```bash
uv run alembic revision --autogenerate -m "describe the change"
uv run alembic upgrade head
```

New models must be imported in `app/model_registry.py`.
