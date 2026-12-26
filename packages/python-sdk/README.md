# Atlas Python SDK

Registers an agent's actions with Atlas and reads their state. Python 3.11 or later.
Pre-release: the interface can still change.

```python
from atlas import Atlas, Resource

async with Atlas("http://localhost:8000", api_key=key) as atlas:
    action = await atlas.register_action(
        name="payments.refund",
        operation_key="case:1042:refund:1",
        agent="refund-bot",
        resource=Resource(type="invoice", id="INV-104"),
        input={"amount": 2000, "card": {"number": "4111..."}},
        sensitive_fields=["/card/number"],
    )
    action.ensure_authorized()  # raises, unless the state is AUTHORIZED
```

It cannot run actions yet. Claims, and the `async with atlas.action(...)` interface built
on them, arrive in week 5. `ensure_authorized()` alone does not make it safe to act:
two callers can both pass it, but only one can hold a claim.

A runnable example is in [`examples/register_action.py`](../../examples/register_action.py).

## Behaviour

- **Operation key**: the same business operation must always use the same key. Repeating
  a call returns the existing action; changing its content raises
  `OperationKeyConflictError`.
- **Input**: JSON values without fractional numbers. Send `"20.50"` or whole cents.
- **Retries**: connection errors, timeouts, and 502, 503, and 504 are retried twice by
  default. That is safe because every call is a read or a repeatable registration.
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
| `ActionNotRunnableError` | Base of the errors from `ensure_authorized()`, one per reason |

## Development

```bash
uv sync
uv run ruff check .
uv run pytest
```

`tests/test_contract.py` skips unless `ATLAS_TEST_ENDPOINT` and `ATLAS_TEST_API_KEY` point
at a running server and a project with the agent `refund-bot`.

The SDK must never import from `server/`. They share only the
[HTTP contract](../../docs/api/action-api.md).
