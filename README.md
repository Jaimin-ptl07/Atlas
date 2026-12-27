# Atlas

An open-source, self-hostable action integrity platform for AI agents.

> Know what your agent attempted. Control what it is allowed to do. Establish what actually happened.

An agent asks Atlas before it does something that matters, such as paying a refund. Atlas checks
your policy, asks a person where you want one, and lets one process run it once. If the answer
gets lost, Atlas says "unknown" instead of "failed", stops every repeat, and finds out what
happened.

![An operator approves a refund](docs/images/approval.png)

**Status:** release candidate for a first version. Nothing is released yet. Read the
[known limitations](CHANGELOG.md#known-limitations).

## Start

- [Quickstart](docs/quickstart.md): protect one action of your own agent.
- [A support agent](examples/customer-support-agent/README.md) that refunds orders. Let the
  payment provider go silent after paying, and watch Atlas find out. It needs only Docker.
- [A financial correction](examples/financial-correction/README.md), for changes in your own
  database.

The [page of one action](docs/images/action.png) shows who asked, who approved, and the evidence.

## Documentation

- [Product and engineering blueprint](docs/product/ATLAS_PRODUCT_AND_ENGINEERING_BLUEPRINT.md): scope, architecture, 12-week plan
- [Open design questions](docs/product/open-design-questions.md)
- [Action lifecycle](docs/architecture/action-lifecycle.md), [input fingerprint](docs/architecture/input-fingerprint.md), [policies](docs/architecture/policies.md),
[reconciliation](docs/architecture/reconciliation.md), [data model](docs/architecture/data-model.md), and [API](docs/api/action-api.md)
- [Python SDK](packages/python-sdk/README.md) and its [reference](docs/api/python-sdk.md)
- [MVP acceptance](docs/product/mvp-acceptance.md): each promise and its test
- [Running it in production](docs/operations/deployment.md) and the [threat model](docs/security/threat-model.md)
- [Reliability and performance](docs/operations/reliability.md)
- [Repository structure](docs/architecture/repository-structure.md)
- [Glossary](CONTEXT.md) and [decisions](docs/adr/)

## Development

Requires Docker, [uv](https://docs.astral.sh/uv/), and Node.js. See
[server/README.md](server/README.md) for backend setup and tests, and
[client/README.md](client/README.md) for the console.

## License

[Apache License 2.0](LICENSE)
