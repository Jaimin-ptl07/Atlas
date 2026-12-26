# Action lifecycle

The contract for action states, attempts, and outcomes. Transitions are implemented in
`server/app/modules/actions/domain/state_machine.py`; claims, leases, and outcome
reports in `server/app/modules/attempts/`. Policy rules and approvals are in
[policies](policies.md), and settling unknown outcomes in
[reconciliation](reconciliation.md). Terms are defined in [CONTEXT.md](../../CONTEXT.md).

## States and transitions

```mermaid
stateDiagram-v2
    [*] --> REQUESTED
    REQUESTED --> AUTHORIZED
    REQUESTED --> AWAITING_APPROVAL
    REQUESTED --> DENIED
    AWAITING_APPROVAL --> AUTHORIZED
    AWAITING_APPROVAL --> REJECTED
    AWAITING_APPROVAL --> DENIED
    AWAITING_APPROVAL --> MANUAL_REVIEW
    AUTHORIZED --> EXECUTING
    AUTHORIZED --> AWAITING_APPROVAL
    AUTHORIZED --> DENIED
    AUTHORIZED --> MANUAL_REVIEW
    EXECUTING --> SUCCEEDED
    EXECUTING --> FAILED
    EXECUTING --> NOT_APPLIED
    EXECUTING --> OUTCOME_UNKNOWN
    OUTCOME_UNKNOWN --> RECONCILING
    RECONCILING --> SUCCEEDED
    RECONCILING --> NOT_APPLIED
    RECONCILING --> OUTCOME_UNKNOWN
    RECONCILING --> MANUAL_REVIEW
    NOT_APPLIED --> AUTHORIZED
    NOT_APPLIED --> AWAITING_APPROVAL
    NOT_APPLIED --> DENIED
    NOT_APPLIED --> MANUAL_REVIEW
    MANUAL_REVIEW --> SUCCEEDED
    MANUAL_REVIEW --> NOT_APPLIED
    SUCCEEDED --> [*]
    FAILED --> [*]
    DENIED --> [*]
    REJECTED --> [*]
```

| From | To | Who | Condition |
|---|---|---|---|
| `REQUESTED` | `AUTHORIZED`, `AWAITING_APPROVAL`, `DENIED` | Atlas | Policy decision |
| `AWAITING_APPROVAL` | `AUTHORIZED` | Reviewer | Approved, and current policy still permits it |
| `AWAITING_APPROVAL` | `REJECTED` | Reviewer | Rejected |
| `AWAITING_APPROVAL` | `DENIED` | Atlas | Policy re-evaluated at decision time denies |
| `AUTHORIZED` | `EXECUTING` | SDK claim | Current policy allows; any required approval is unexpired |
| `AUTHORIZED` | `AWAITING_APPROVAL` | Atlas | Approval expired, or policy now requires one |
| `AUTHORIZED` | `DENIED` | Atlas | Policy re-evaluated at claim denies |
| `EXECUTING` | `SUCCEEDED` | Current attempt | Applied, with a receipt |
| `EXECUTING` | `NOT_APPLIED` | Current attempt | Known not applied; a retry makes sense |
| `EXECUTING` | `FAILED` | Current attempt | Known not applied; a retry cannot succeed |
| `EXECUTING` | `OUTCOME_UNKNOWN` | Current attempt or Atlas worker | Ambiguous result, or the lease expired |
| `OUTCOME_UNKNOWN` | `RECONCILING` | Application, or operator | A lookup starts or new evidence arrived |
| `RECONCILING` | `SUCCEEDED`, `NOT_APPLIED` | Atlas, or operator | Authoritative evidence |
| `RECONCILING` | `OUTCOME_UNKNOWN` | Atlas | Inconclusive; lookups remain |
| `RECONCILING` | `MANUAL_REVIEW` | Atlas | Lookups exhausted, or the evidence contradicts itself |
| `MANUAL_REVIEW` | `SUCCEEDED`, `NOT_APPLIED` | Operator | Reason and evidence recorded |
| `NOT_APPLIED` | `AUTHORIZED`, `AWAITING_APPROVAL`, `DENIED` | Atlas | Fresh policy decision |
| `NOT_APPLIED`, `AWAITING_APPROVAL`, `AUTHORIZED` | `MANUAL_REVIEW` | Atlas | Evidence that an earlier attempt was applied |

If no policy matches the action, the decision is `DENIED`, with a reason that names the
missing policy.

Every transition increments the action's `version` and writes one event in the same
transaction, while holding the action's row lock.

`SUCCEEDED`, `FAILED`, `DENIED`, and `REJECTED` are terminal and keep their operation
key. The caller uses a new key for a new business operation.

If an approval request expires undecided, the action stays in `AWAITING_APPROVAL`.
The next registration or claim call creates a new request; a timer never does.

## Outcomes and evidence

| Reported outcome | Meaning | State |
|---|---|---|
| `applied` | The effect happened | `SUCCEEDED` |
| `not_applied`, retriable | It did not happen, and may be tried again | `NOT_APPLIED` |
| `not_applied`, final | It did not happen, and never will | `FAILED` |
| `unknown` | Anything else | `OUTCOME_UNKNOWN` |

When in doubt, report `unknown`.

| Evidence | Applied? | Not applied? |
|---|---|---|
| Provider success response with its reference | Yes | - |
| Provider rejection documented as having no effect | - | Yes |
| Lookup by idempotency key or reference finds the operation | Yes | - |
| Lookup finds nothing, after the adapter's stated lag | - | Only if the adapter declares its lookup complete |
| Lookup finds nothing, earlier | No | No |
| The SDK proves the request was never sent | - | Yes |
| Timeout, dropped connection, or 5xx | No | No |
| Lease expiry | No | No |
| Agent or model says it is done | No | No |
| Operator decision with reason and evidence | Yes | Yes |

## Claims, leases, and fencing

- **Claim.** One short transaction locks the action row, rechecks policy and approval,
  creates the attempt, and moves the action to `EXECUTING`.
- **Lost claim response.** The caller sends a `claim_request_id`. Repeating it returns
  the same attempt instead of a conflict, until the lease ends.
- **Fencing token.** The attempt number, which increases per action. Atlas accepts a
  state change only from the current attempt.
- **Lease.** Timed by the PostgreSQL clock only. A heartbeat extends it only while the
  attempt is current and the lease has not expired.
- **Lease expiry.** The Atlas worker moves the action to `OUTCOME_UNKNOWN`. An attempt
  that reports before the worker runs is still current, so its report counts.
- **Expired attempt.** Its report settles the action only while the outcome is still unknown
  and no later attempt exists. Otherwise it is stored as evidence.
- **Provider idempotency key.** Derived from `action_id`, so it is the same for every
  attempt.

A stale worker can still reach the provider. Fencing protects Atlas, not the provider.

## Late evidence

Evidence that an earlier attempt was applied can arrive after the action reached
`NOT_APPLIED`. A retry would then repeat the effect.

- **No attempt running** (`NOT_APPLIED`, `AWAITING_APPROVAL`, `AUTHORIZED`): the action
  moves to `MANUAL_REVIEW`, which blocks claims.
- **A new attempt is running** (`EXECUTING`): Atlas cannot recall it. It finishes, and the
  action is flagged as a possible duplicate. If it reports `not_applied`, even as final,
  the action moves through `NOT_APPLIED` to `MANUAL_REVIEW`.
- **Terminal**: the state stays. The evidence is stored and the action is flagged.

## Failure modes

| Failure | Result |
|---|---|
| Same key and same input, sequential or concurrent | One action; both callers get it |
| Same key, different input | Conflict; the existing action is unchanged |
| Two callers claim together | One attempt; the other gets a conflict |
| Claim response lost | Same `claim_request_id` returns the same attempt |
| Approval expires before a claim | Claim refused; action returns to `AWAITING_APPROVAL` |
| Policy tightens after approval | Claim refused; action moves to `AWAITING_APPROVAL` or `DENIED` |
| Atlas unreachable before a claim | The handler does not run |
| Atlas unreachable while the handler runs | Lease expires: `OUTCOME_UNKNOWN`; the later report settles it |
| Process crashes before calling the provider | `OUTCOME_UNKNOWN`; Atlas cannot tell it apart from the next row |
| Process crashes after the provider commits | `OUTCOME_UNKNOWN`, then `SUCCEEDED` once evidence arrives |
| Provider commits, then times out | `OUTCOME_UNKNOWN`; no retry before reconciliation |
| Outcome response lost | Repeating the same report is accepted without a second receipt |
| The process running a lookup crashes | Its lease expires: `RECONCILING` returns to `OUTCOME_UNKNOWN` |
| Late evidence contradicts `NOT_APPLIED` | Claims blocked, `MANUAL_REVIEW`; see [late evidence](#late-evidence) |
