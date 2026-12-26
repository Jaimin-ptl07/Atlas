# Provider lookups run in the customer environment

To settle an unknown outcome, someone has to ask the provider, which needs the provider's credentials. The customer's own process does this through the SDK. Atlas schedules lookups, gives each to one caller under a lease, and decides what an answer proves. We rejected provider adapters inside the Atlas worker because they would move provider secrets into Atlas, which ADR-0007 rules out.

The application reports only what it saw: found, not found, or failed. Atlas decides whether "not found" proves absence, by comparing the delay that the application declares for its provider with its own clock.

## Consequences

- Nothing is looked up while the application runs no lookups. The console shows this.
- An application that declares too short a delay can cause a repeated effect. Atlas cannot check that value.
- One provider adapter in the SDK serves every deployment of Atlas.
