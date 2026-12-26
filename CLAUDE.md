# Claude Code Instructions — Atlas

Read `docs/product/ATLAS_PRODUCT_AND_ENGINEERING_BLUEPRINT.md` before making material product or architecture changes. It is the working source of truth for Atlas's positioning, domain model, architecture, MVP scope, failure semantics, and 12-week plan.

## Product identity

Atlas is an open-source, self-hostable **action integrity platform for AI agents**. It provides:

1. A separately installable Python SDK and framework adapters.
2. A backend control plane for action identity, policy, approval, attempts, receipts, audit events, and reconciliation.
3. A web console for engineers and operators.

Atlas does not build agents, host models, provide RAG/document intelligence, replace Temporal/Restate/DBOS, or become a generic workflow engine. FDI is a separate AI application and the first integration customer; do not merge FDI domain logic into Atlas.

## Architecture rules

- Use a **Modular Monolith** for the backend.
- One backend codebase, one PostgreSQL database initially, with API and worker as separate processes from the same codebase.
- Organize by domain modules (actions, attempts, policies, approvals, reconciliation, audit, notifications) with explicit public interfaces.
- Keep the Python SDK independently installable inside the monorepo.
- Keep the Next.js console as a separate frontend application.
- Do not create microservices, Kafka, Kubernetes, or new infrastructure dependencies without a demonstrated requirement and an ADR.
- Reuse existing repository patterns only after inspecting them; do not perform a broad rewrite.

## Non-negotiable domain invariants

1. `action_id` identifies one logical business operation and remains stable across attempts.
2. `attempt_id` identifies one execution attempt and changes per attempt.
3. The operation key is scoped and database-unique (initial proposal: tenant + project + operation key).
4. Reusing an operation key with changed canonical input must return a conflict; never silently reuse prior authorization.
5. Approval is bound to action input fingerprint, resource, policy version, reviewer, decision, and expiry.
6. Recheck current authorization/policy immediately before an execution claim.
7. A timeout after possible external dispatch is `OUTCOME_UNKNOWN`, not `FAILED`.
8. Never blindly retry `OUTCOME_UNKNOWN`. Reconcile first; retry only after authoritative evidence of non-application and fresh authorization.
9. Provider idempotency key remains stable for retries of the same logical action where supported.
10. A lease/fencing token protects Atlas state from stale workers; it does not automatically prevent a late remote API call.
11. Action state, immutable event, and outbox record must commit atomically where an event is emitted.
12. Assume at-least-once event delivery; consumers must be idempotent. Do not claim universal exactly-once behavior.
13. External APIs and Atlas PostgreSQL do not share an arbitrary ACID transaction.
14. Tenant/project authorization must be enforced server-side on every relevant query and mutation.
15. Customer business handlers execute in the customer environment by default; customer provider secrets do not move into Atlas.

## Implementation rules

Before coding:

- Inspect the current repository/branch, relevant files, tests, migrations, and callers.
- Verify the current runtime and dependency versions; do not assume the baseline snapshot in the blueprint is still current.
- Identify the invariant affected and write down failure cases.
- Propose an ADR/spec update before changing a material architecture or public contract.

While coding:

- Make small vertical slices.
- Keep route handlers thin.
- Put domain rules in module services/domain logic.
- Keep repositories focused on persistence; transaction boundaries belong to application services.
- Use PostgreSQL constraints and atomic SQL/transactions for uniqueness and concurrency; Python pre-checks alone are insufficient.
- Keep DB transactions short. Never hold DB locks while calling an LLM, tool, or external API.
- Use typed Pydantic schemas and explicit API error/status semantics.
- Add migrations, tests, and docs with behavior changes.
- Prefer real PostgreSQL integration tests for locking, unique constraints, transaction behavior, JSONB, and concurrency.
- Do not log secrets or raw sensitive payloads.
- Do not run hidden unreliable background tasks inside the API process when a worker is required.

Before finishing:

- Run relevant tests, lint/format/type checks that exist.
- State exactly which commands ran and whether they passed.
- Summarize changed modules, invariants protected, migrations, operational implications, and remaining gaps.
- Do not claim unrun tests passed or describe mocks as working production integrations.

## MVP priorities

Follow the roadmap in the blueprint:

1. Repository/product foundation and ADRs.
2. Action domain/state machine and persistence.
3. Python SDK and action execution protocol.
4. Attempts, atomic claims, leases, fencing, and unknown outcomes.
5. Deterministic policies and action-bound approvals.
6. Web console: overview, action explorer, approval inbox, exception management.
7. Reconciliation, receipts, audit events, transactional outbox, PostgreSQL worker.
8. Reference application and fake provider failure simulator.
9. Concurrency/fault-injection/security testing.
10. Self-hosted Docker Compose packaging and FDI integration pilot.

## Explicitly out of scope for MVP

- Agent builder, RAG, OCR, document pipelines, model hosting, vector database.
- General-purpose workflow engine or replacement for LangGraph/Temporal/Restate/DBOS.
- Universal external API proxy.
- Full IAM/secrets manager.
- Arbitrary executable policy language.
- Multi-region active-active deployment.
- Kubernetes-first architecture.
- Multiple language SDKs.

## Change discipline

When a task appears to conflict with the blueprint:

1. Explain the conflict.
2. Inspect current code and technical constraints.
3. Present a narrowly scoped alternative.
4. Update the blueprint/ADR if the product decision changes.
5. Do not silently expand scope.

The goal is a reliable, understandable open-source product—not maximum abstraction or premature enterprise complexity.

## Repository map

- `docs/architecture/repository-structure.md`: where code lives, module rules, and how to add a module's first code.
- `docs/product/open-design-questions.md`: unresolved design gaps. Do not implement around them silently.
- `docs/architecture/action-lifecycle.md`: states, transitions, claims, evidence, and failure modes.
- `server/README.md`: setup, test, lint, and migration commands.
- `server/app/legacy/`: frozen (ADR-0012). Do not extend it, import it, or copy its claim logic.

## Agent skills

### Issue tracker

Issues live in GitHub Issues (`Jaimin-ptl07/Atlas`), accessed via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `CONTEXT.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.
