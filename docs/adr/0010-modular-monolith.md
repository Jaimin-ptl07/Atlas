# The backend is a modular monolith

One codebase and one database, split into domain modules, with the API and worker as separate processes. Microservices were rejected: atomic state, event, and outbox writes would become distributed transactions.

## Consequences

- A module's public interface is what its package `__init__` exports. `server/tests/unit/test_architecture.py` rejects imports that reach past it.
- Import checks cannot catch cross-module table writes; review must.
- Extracting a service needs an ADR and a migration plan.
