# Business handlers run in the customer environment

The SDK runs the customer's handler in the customer's own process and calls Atlas only to register, authorize, claim, and report. We rejected proxying provider calls through Atlas because it would move customer credentials and business logic into the control plane.

## Consequences

- Atlas never sees the external call, so it depends on reports, receipts, and reconciliation.
- Atlas is in the execution path. Protected high-risk actions fail closed when a current authorization or claim cannot be confirmed.
- A crash between the external commit and the report is expected and yields an unknown outcome.
