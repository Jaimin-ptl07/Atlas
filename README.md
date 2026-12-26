# Atlas

An open-source, self-hostable action integrity platform for AI agents.

> Know what your agent attempted. Control what it is allowed to do. Establish what actually happened.

**Status:** pre-MVP. Agents can register actions and read them back through an
authenticated API or the [Python SDK](packages/python-sdk/README.md). Policies, approvals, claims, and outcome reports work
through the API. The console shows actions and decides approvals. Unknown outcomes are settled
by lookups or by an operator.

## See it work

[A support agent](examples/customer-support-agent/README.md) that refunds orders: approve one
in the console, let the payment provider go silent after paying, and watch Atlas find out
what happened. It needs only Docker.

## Documentation

- [Product and engineering blueprint](docs/product/ATLAS_PRODUCT_AND_ENGINEERING_BLUEPRINT.md): scope, architecture, 12-week plan
- [Open design questions](docs/product/open-design-questions.md)
- [Action lifecycle](docs/architecture/action-lifecycle.md), [input fingerprint](docs/architecture/input-fingerprint.md), [policies](docs/architecture/policies.md),
[reconciliation](docs/architecture/reconciliation.md), [data model](docs/architecture/data-model.md), and [API](docs/api/action-api.md)
- [Running it in production](docs/operations/deployment.md) and the [threat model](docs/security/threat-model.md)
- [Reliability and performance](docs/operations/reliability.md)
- [Repository structure](docs/architecture/repository-structure.md)
- [Glossary](CONTEXT.md) and [decisions](docs/adr/)

## Development

Requires Docker, [uv](https://docs.astral.sh/uv/), and Node.js. See
[server/README.md](server/README.md) for backend setup and tests, and
[client/README.md](client/README.md) for the console.
