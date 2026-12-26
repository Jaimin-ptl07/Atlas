# Atlas

An open-source, self-hostable action integrity platform for AI agents.

> Know what your agent attempted. Control what it is allowed to do. Establish what actually happened.

**Status:** pre-MVP. The action state machine, input fingerprint, and first tables
exist, but no action endpoint does yet. The only working backend feature is a frozen
document pipeline from an earlier direction.

## Documentation

- [Product and engineering blueprint](docs/product/ATLAS_PRODUCT_AND_ENGINEERING_BLUEPRINT.md): scope, architecture, 12-week plan
- [Open design questions](docs/product/open-design-questions.md)
- [Action lifecycle](docs/architecture/action-lifecycle.md), [input fingerprint](docs/architecture/input-fingerprint.md), [data model](docs/architecture/data-model.md), and [API draft](docs/api/action-api.md)
- [Repository structure](docs/architecture/repository-structure.md)
- [Glossary](CONTEXT.md) and [decisions](docs/adr/)

## Development

Requires Docker, [uv](https://docs.astral.sh/uv/), and Node.js. See
[server/README.md](server/README.md) for backend setup and tests, and
[client/README.md](client/README.md) for the console.
