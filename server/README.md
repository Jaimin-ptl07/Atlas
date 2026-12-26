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

The control plane worker marks actions whose agent died as `OUTCOME_UNKNOWN` and sends webhooks. Compose
starts it; outside Docker, run it next to the API:

```bash
uv run python -m app.workers
```

## First API key

Each command prints the ID or key that the next one needs:

```bash
uv run python -m app.admin create-tenant acme
uv run python -m app.admin create-project <tenant id> support
uv run python -m app.admin create-agent <project id> refund-bot
uv run python -m app.admin create-key <project id> local
uv run python -m app.admin set-policy <project id> payments.refund ../examples/policies/refund.json
```

Without a policy, every action is denied. Then try `examples/run_action.py`. To let a
person decide approvals:

```bash
uv run python -m app.admin create-user <tenant id> sam@example.com
uv run python -m app.admin set-role <project id> <user id> operator
```

`create-user` prints the user ID and a generated password, once. `remove-role`,
`reset-password`, and `disable-user` undo it.

To send every action event to a URL of yours, run
`uv run python -m app.admin create-webhook <project id> <url>`. It prints the webhook ID and
the signing secret, once. See `../docs/architecture/reconciliation.md`.

The key is shown once. To rotate it, create a new key, then run
`uv run python -m app.admin revoke-key <key id>`; the key ID is the part between
`atlas_` and the next `_`. The API is described in `../docs/api/action-api.md`.

## Checks

```bash
uv run ruff check .
uv run pytest tests/unit
uv run pytest tests/integration -m "not live_azure"
uv run pytest tests/concurrency tests/fault_injection
```

The last line starts and kills real processes; see `../docs/operations/reliability.md`.

Integration tests need PostgreSQL and **skip** if it refuses the connection, so check
the skip count. They create and drop their own database, `atlas_test`. To run groups
at the same time, give each its own database with `ATLAS_TEST_DB`:

```bash
ATLAS_TEST_DB=atlas_test_a uv run pytest tests/integration/test_jobs_api.py
```

Do not run `test_mvcc.py` or `test_migrations.py` twice at once: each uses a fixed
database name.

CI (`.github/workflows/ci.yml`) runs all of these and fails if an integration test skips.

With PostgreSQL running and migrated, `scripts/with-atlas.sh scripts/contract-test.sh`
in the repository root checks the SDK against a real server and worker.

## Configuration

Settings come from `ATLAS_*` environment variables or `.env`; see `.env.example`.

- Development: defaults point at the local Compose services.
- Tests: same server, separate `atlas_test` database.
- Production: `ATLAS_ENVIRONMENT=production` requires an explicit `ATLAS_DATABASE_URL`. See
  `../docs/operations/deployment.md`, which also lists the settings.

## Migrations

```bash
uv run alembic revision --autogenerate -m "describe the change"
uv run alembic upgrade head
```

New models must be imported in `app/model_registry.py`.
