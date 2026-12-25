# Unknown outcome is a first-class state

A timeout after a request may have been sent does not show that the operation failed. Atlas records `OUTCOME_UNKNOWN` and requires reconciliation before any retry. We rejected the usual "timeout means failed, so retry" because it can repeat refunds, payments, and messages.

## Consequences

- A retry needs authoritative evidence of non-application and fresh authorization.
- Some actions need a person to resolve them, so the console needs an exception queue.
- Atlas does not claim exactly-once execution.
