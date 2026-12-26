# Reconciliation, receipts, and events

What happens after `OUTCOME_UNKNOWN`. States and transitions are in the
[action lifecycle](action-lifecycle.md).

## Four ways to settle an outcome

| Way | Who | Settles it as |
|---|---|---|
| Late report | The process whose lease expired, if it ran the latest attempt | What it reports |
| Lookup finds the operation | The application, through the SDK | `SUCCEEDED` |
| Lookup proves absence | The application, through the SDK | `NOT_APPLIED` |
| Manual resolution | An operator, with a reason and evidence | `SUCCEEDED` or `NOT_APPLIED` |

Each leaves a **receipt**: whether the effect happened, how that is known, and the
provider's reference or the operator's evidence. Receipts are never changed.

## Lookups

A lookup needs the provider's credentials, so it runs in your process, not in Atlas
([ADR-0017](../adr/0017-lookups-run-in-the-customer-environment.md)).

1. When an outcome becomes unknown, Atlas saves a request. The first lookup is due 5
   seconds later.
2. The SDK asks for due lookups for the action names it can answer. Atlas gives each to
   one caller, for `ATLAS_LOOKUP_LEASE_SECONDS`, and the action moves to `RECONCILING`.
3. Your code asks the provider and returns a reference, or nothing, or raises.
4. Atlas draws the conclusion.

| Your lookup | Atlas concludes |
|---|---|
| Returns a reference | It happened |
| Returns nothing, and `absence_proven_after` had passed when the lookup started | It did not happen |
| Returns nothing earlier, or `absence_proven_after` is `None` | Nothing |
| Raises, or does not answer in time | Nothing |
| Proves absence, but a receipt says that an attempt did it | `MANUAL_REVIEW` |

After an inconclusive lookup Atlas waits 10 seconds, then 30, then 90, up to an hour. After
`ATLAS_MAX_LOOKUPS` (8, about three hours) the action moves to `MANUAL_REVIEW`.

### Choosing `absence_proven_after`

This value decides whether an agent may repeat a refund, so it must be true. Add up:

- how long the provider can take to show an operation it has accepted, from its
  documentation, and
- how long your own call can still be on its way after Atlas gave up on it. A process that
  paused can send its request after its lease expired.

If you cannot state both, use `None`. A person then decides.

If nobody runs lookups, the action stays in `OUTCOME_UNKNOWN`, and the console says so one
minute after a lookup was due.

## Webhooks

Atlas sends every action event to the project's webhooks. The message is saved in the same
transaction as the event, so none is lost, and it is sent **at least once**: ignore an `id`
that you have handled before. Messages can arrive out of order; `sequence` orders the events
of one action.

```json
{
  "id": "0d9c…",
  "type": "reconciliation.resolved",
  "created_at": "2027-02-15T09:00:00+00:00",
  "project_id": "…",
  "sequence": 7,
  "from_state": "RECONCILING",
  "to_state": "SUCCEEDED",
  "action": {"id": "…", "name": "payments.refund", "operation_key": "case:1042:refund:1"}
}
```

Input, reasons, and evidence are not included. Read them through the API.

- Check the `Atlas-Signature` header with `atlas.verify_webhook`.
- Answer with a 2xx status within 10 seconds. Redirects count as failures.
- Atlas tries 10 times over about three hours. After that the message is listed under
  Exceptions in the console, where an operator can send it again.
- `python -m app.admin create-webhook <project id> <url>` prints the signing secret once.
  There is no API for this, because a URL chosen by a tenant would let them reach the
  network that Atlas runs in. The secret is stored readable, since signing needs it.
