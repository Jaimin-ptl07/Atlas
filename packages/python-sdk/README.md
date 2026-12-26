# Atlas Python SDK

Runs an agent's actions under a claim, so that each happens at most once at a time and
its outcome is recorded. Python 3.11 or later. Pre-release: the interface can still change.

```python
from atlas import Atlas, Resource

async with Atlas("http://localhost:8000", api_key=key) as atlas:
    async with atlas.action(
        name="payments.refund",
        operation_key="case:1042:refund:1",
        agent="refund-bot",
        resource=Resource(type="invoice", id="INV-104"),
        input={"amount": 2000, "card": {"number": "4111..."}},
        sensitive_fields=["/card/number"],
    ) as attempt:
        refund = await provider.refund(2000, idempotency_key=attempt.idempotency_key)
        attempt.mark_applied(provider_reference=refund.id)
```

The body runs only if Atlas grants this caller the claim; otherwise entering raises an
`ActionNotRunnableError`. Your code calls the provider directly. Atlas never sees the
provider's credentials.

A [policy](../../docs/architecture/policies.md) decides whether the action may run. If it
needs approval, entering raises `ApprovalPendingError`; run the same code again after the
decision.

Every name is in the [reference](../../docs/api/python-sdk.md).

## Saying what happened

| Call | When |
|---|---|
| `mark_applied(provider_reference=...)` | The provider confirmed the effect |
| `mark_not_applied(reason=..., retriable=...)` | The effect certainly did not happen, such as a documented rejection |
| `mark_unknown(reason=...)` | Anything else |

If the body raises without a mark, Atlas records "unknown" with the exception's type, and
the exception continues. A timeout is never proof that nothing happened.

A background task extends the lease while the body runs. Blocking code stops it, so run
blocking calls in a thread. If something slow comes before the provider call, check
`attempt.lease_is_valid` first.

## Settling unknown outcomes

Tell Atlas how to find an operation at your provider, and run lookups in a background task:

```python
class RefundLookup:
    # From the provider's documentation. None if a missing refund proves nothing.
    absence_proven_after = timedelta(minutes=5)

    async def find(self, action, idempotency_key):
        refund = await provider.find_refund(idempotency_key=idempotency_key)
        return refund.id if refund else None

await atlas.run_lookups({"payments.refund": RefundLookup()})
```

Read [how to choose `absence_proven_after`](../../docs/architecture/reconciliation.md#choosing-absence_proven_after)
first: a wrong value can repeat an effect. In a scheduled job, call
`atlas.look_up_next(...)` until it returns `False`.

`verify_webhook(body, signature, secret=...)` checks that a webhook request came from Atlas.

A runnable example is in [`examples/run_action.py`](../../examples/run_action.py).

## Behaviour

- **Operation key**: the same business operation must always use the same key. Repeating
  a call returns the existing action; changing its content raises
  `OperationKeyConflictError`.
- **Input**: JSON values without fractional numbers. Send `"20.50"` or whole cents.
- **Retries**: connection errors, timeouts, and 429, 502, 503, and 504 are retried twice by
  default. That is safe because Atlas recognises a repeated registration, claim, or report.
- **Tracing**: every call sends an `X-Request-ID`, which errors include and Atlas records
  on the action's first event. With `atlas-sdk[otel]`, the current OpenTelemetry trace is
  sent too.

## Errors

All derive from `AtlasError`.

| Error | Meaning |
|---|---|
| `AtlasUnavailableError` | No usable answer. Do not act; repeating the call is safe |
| `AuthenticationError` | The API key is missing, wrong, or revoked |
| `NotFoundError` | Not in this key's project |
| `InvalidRequestError` | Can never succeed as written; see `code` and `details` |
| `OperationKeyConflictError` | The key belongs to an action with different content |
| `ActionNotRunnableError` | The action must not run now. Subclasses give the reason |
| `InvalidSignatureError` | A webhook request did not come from Atlas, or is an old copy |
| `OutcomeNotReportedError` | The body ended without a mark. Recorded as unknown |
| `OutcomeNotRecordedError` | The body ran, but the result is not final in Atlas. Do not repeat the operation |

## Development

```bash
uv sync
uv run ruff check .
uv run pytest
```

`tests/test_contract.py` skips unless `ATLAS_TEST_ENDPOINT` and `ATLAS_TEST_API_KEY` point
at a running server.
`scripts/with-atlas.sh scripts/contract-test.sh` in the repository root sets everything up.

The SDK must never import from `server/`. They share only the
[HTTP contract](../../docs/api/action-api.md).
