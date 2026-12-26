# Changelog

## 0.1.0 release candidate (not released)

The first version. An agent asks Atlas before a consequential action, and Atlas records what
happened to it.

- One action for each business operation, however often and from however many processes the agent
  asks.
- Policies with versions, checked again when the action starts, and approvals for exactly one
  content.
- Attempts with leases. A lost answer becomes "unknown", never "failed", and nothing repeats it.
- Lookups that settle unknown outcomes with the provider's evidence, or an operator with theirs.
- A Python SDK, signed webhooks, and a web console.
- A production installation with Docker Compose, backup, restore, metrics, and alerting rules.

### Known limitations

- Atlas controls only code that asks it. See the [threat model](docs/security/threat-model.md).
- It prevents a second attempt while the first may have worked. It cannot promise "exactly once"
  for a provider that offers neither idempotency keys nor a way to look an operation up.
- Restoring an old backup makes Atlas forget later actions. See
  [Restore](docs/operations/deployment.md#restore).
- Policies see one action at a time: no totals, rates, or budgets.
- One approval is enough. There are no groups of approvers, and no messages to them except
  webhooks.
- Tenants, people, keys, and policies are managed on the command line or through the API, not in
  the console.
- Sign-in is with a password only: no second factor and no single sign-on.
- Nothing is deleted automatically, so the database grows.
- Python only, and asynchronous only.
- With 16 callers at once on a small machine, the slowest 5% of calls take longer than the target
  of 150 ms. See [performance](docs/operations/reliability.md#performance).
- The old document endpoints are still in the code, switched off in production.
