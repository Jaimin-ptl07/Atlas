# Self-hosted Docker Compose is the first deployment target

The MVP ships as a Docker Compose installation: web, API, worker, and PostgreSQL. Kubernetes and a hosted service were deferred because neither is needed to prove the product, and customers handling sensitive actions are likely to want to run it themselves.

## Consequences

- Backup, restore, upgrade, and TLS instructions are part of the product.
- Every added infrastructure dependency is a cost to each operator.
- `compose.prod.yaml` is not yet a complete deployment; that is week 11 work.
