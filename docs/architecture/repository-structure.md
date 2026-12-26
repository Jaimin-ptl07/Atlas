# Repository structure

Where code lives today. The target shape is in blueprint section 7.3.

| Path | Contents | State |
|---|---|---|
| `server/app/main.py` | Application factory | Working |
| `server/app/api/health.py` | `/health` (liveness) and `/ready` (503 unless PostgreSQL answers within 2 seconds) | Working |
| `server/app/api/v1/` | `/api/v1` router; modules register here | No routes yet |
| `server/app/modules/actions/` | State machine, input fingerprint, `actions` table | No service or endpoints yet |
| `server/app/modules/audit/` | `action_events` table | No service yet |
| `server/app/modules/` (others) | Five domain modules | Empty packages |
| `server/app/shared/config`, `database` | Settings, engines, sessions | Working |
| `server/app/shared/auth/` | `tenants`, `projects`, `agents` tables | No authentication yet |
| `server/app/shared/security`, `observability`, `errors`, `clock` | Cross-cutting code | Empty packages |
| `server/app/workers/` | Control plane workers | Empty package |
| `server/app/legacy/documents/` | Frozen M4 pipeline | Working, frozen |
| `server/app/experiments/`, `server/experiments/` | Pool metrics, load tests, MVCC lab | Working, uses legacy tables |
| `packages/python-sdk/` | `atlas-sdk`, imported as `atlas` | Installable placeholder |
| `client/` | Next.js console | Unmodified starter app |
| `.github/workflows/ci.yml` | Lint, tests, builds, and image smoke tests | Working |
| `examples/` | Reference applications | None yet |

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
4. Include its router in `server/app/api/v1/router.py`.
5. Add `tests/concurrency/` and `tests/fault_injection/` with their first tests.
