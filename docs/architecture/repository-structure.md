# Repository structure

Where code lives today. The target shape is in blueprint section 7.3.

| Path | Contents | State |
|---|---|---|
| `server/app/main.py` | Application factory | Working |
| `server/app/api/health.py` | `/health` (liveness) and `/ready` (503 unless PostgreSQL answers within 2 seconds) | Working |
| `server/app/api/metrics.py` | `/metrics` for Prometheus, if enabled | Working |
| `server/app/api/v1/` | `/api/v1` router, where modules register, `/agents`, and sign-in | Working |
| `server/app/admin.py` | Command line tool for tenants, projects, agents, keys, people, and policies | Working |
| `server/app/modules/actions/` | State machine, input fingerprint, registration, and reads | Working |
| `server/app/modules/attempts/` | Claims, leases, heartbeats, outcome reports, lease expiry | Working |
| `server/app/modules/policies/` | Rule evaluation, policy versions, endpoints | Working |
| `server/app/modules/approvals/` | Approval records and endpoints; decisions are in `actions/authorization.py` | Working |
| `server/app/modules/audit/` | `action_events` table, append and list | Working |
| `server/app/modules/reconciliation/` | Receipts, lookups, manual resolution, endpoints | Working |
| `server/app/modules/notifications/` | Webhooks, outbox, and delivery | Working |
| `server/app/shared/config`, `database` | Settings, engines, sessions | Working |
| `server/app/shared/auth/` | Ownership tables, API keys, and the `Principal` that scopes every query | Working |
| `server/app/shared/errors` | `/api/v1` error envelope | Working |
| `server/app/shared/observability` | Request IDs, logs, request metrics | Working |
| `server/app/shared/security` | Limits on request size and rate | Working |
| `server/app/shared/clock` | Cross-cutting code | Empty package |
| `server/app/workers/` | `python -m app.workers`: expires leases and lookups, and sends webhooks | Working |
| `server/app/legacy/documents/` | Frozen M4 pipeline | Working, frozen |
| `server/app/experiments/`, `server/experiments/` | Pool metrics, load tests, MVCC lab | Working, uses legacy tables |
| `packages/python-sdk/` | `atlas-sdk`, imported as `atlas`: registration, reads, running actions, typed errors | Working |
| `client/` | Next.js console: overview, actions, approvals, exceptions | Working |
| `.github/workflows/ci.yml` | Lint, tests, builds, and image smoke tests | Working |
| `examples/` | `run_action.py`, a sample policy, the reference application `customer-support-agent/`, and `financial-correction/` for changes in your own database | Working |
| `compose.prod.yaml`, `compose.prod.db.yaml`, `deploy/` | Production installation, proxy, alerting rules | Working |
| `scripts/` | `create-secrets.sh`, `backup.sh`, `restore.sh`; `deployment-test.sh` tests them | Working |
| `scripts/` | `with-atlas.sh` starts a real server and worker; `contract-test.sh`, `console-test.sh`, and `example-test.sh` test the SDK, the console, and the reference application against them, also in CI | Working |

## Rules

- A module's public interface is what its package `__init__` exports. Import
  `from app.modules.actions import X`, never `app.modules.actions.repository`.
- `shared/` never imports a module.
- Nothing new imports `app.legacy`.
- Routes are thin, services own transactions, and repositories never commit.

`server/tests/unit/test_architecture.py` checks the first three.

## Adding a module's first code

1. Add only the files you need: `domain/`, `models/`, `schemas/`, `repository.py`,
   `service.py`, `api.py`.
2. Export the public interface from the module's `__init__`.
3. Import its models in `server/app/model_registry.py`, or Alembic will not see them.
4. Export its router from the module's `__init__`, or from its `api.py` if that would be
   circular, and include it in `server/app/api/v1/router.py`.
5. Test concurrency on real PostgreSQL with the `api` fixture, which opens one session
   per request. Tests that kill processes go in `tests/fault_injection/`.
