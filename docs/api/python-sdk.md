# Python SDK reference

Every public name in `atlas`. For an introduction, read the
[SDK's README](../../packages/python-sdk/README.md).

## `Atlas(endpoint, *, api_key, timeout=10.0, max_retries=2, transport=None)`

A client for one project. Reuse one instance, as `async with Atlas(...) as atlas:` or with
`await atlas.aclose()` at the end. `timeout` is in seconds, for each try. `transport` is an
`httpx` transport, for tests. An `endpoint` or `api_key` that cannot work raises `ValueError`.

### `atlas.action(*, name, operation_key, agent, resource, input, sensitive_fields=())`

Runs the body of `async with` under a claim, and gives it an `Attempt`.

| Argument | |
|---|---|
| `name` | The kind of action, such as `payments.refund`. Policies are per name |
| `operation_key` | Names the business operation. The same operation always has the same key |
| `agent` | An agent's name in the project |
| `resource` | `Resource(type, id)`: what it acts on |
| `input` | JSON without fractional numbers. All of it is part of what is approved |
| `sensitive_fields` | JSON Pointers to input fields that Atlas compares but never stores |

Entering raises, and the body does not run, if the action must not run now. Leaving reports the
outcome. Exceptions from the body continue after the report.

### Other methods

| Method | Returns |
|---|---|
| `await register_action(...)` | The `Action`, new or existing. Same arguments as `action`. It does not claim: use `action` to run something |
| `await get_action(action_id)` | The `Action`, with its stored input |
| `await list_actions(*, state=None, name=None, limit=50, cursor=None)` | An `ActionPage`, newest first |
| `await list_action_events(action_id)` | The history, as a list of `ActionEvent` |
| `await list_agents()` | A list of `Agent` |
| `await look_up_next(lookups)` | Whether there was an unknown outcome to look up |
| `await run_lookups(lookups, *, poll_seconds=5.0)` | Never. It looks up unknown outcomes until cancelled |

`lookups` is a dictionary from action name to `ProviderLookup`.

## `Attempt`

| Member | |
|---|---|
| `action` | The `Action` |
| `id` | This attempt. It changes with every attempt |
| `idempotency_key` | Send it to the provider. It is the same for every attempt of the action |
| `lease_is_valid` | False once Atlas may consider this attempt dead. Check it if something slow came before the effect |
| `mark_applied(*, provider_reference)` | It happened. The reference has 1 to 255 characters |
| `mark_not_applied(*, reason, retriable)` | It certainly did not happen. If `retriable`, it may be authorized again |
| `mark_unknown(*, reason)` | It may have happened |

A second mark raises `RuntimeError`.

## `ProviderLookup`

A protocol for your own class:

| Member | |
|---|---|
| `absence_proven_after: timedelta \| None` | How long after the call a missing operation proves that it never happened. `None` if it never does. [How to choose it](../architecture/reconciliation.md#choosing-absence_proven_after) |
| `async find(action, idempotency_key)` | The provider's reference, or `None` if it is not there. Raise if you cannot tell |

## `verify_webhook(body, signature, *, secret, tolerance_seconds=300)`

Checks the raw request body, and returns the event as a dictionary. Raises
`InvalidSignatureError`. The same event can arrive twice and out of order, so ignore an `id`
that you have already handled.

## Data

All are read-only.

| Class | Fields |
|---|---|
| `Resource` | `type`, `id` |
| `Action` | `id`, `name`, `operation_key`, `agent_id`, `resource`, `input_fingerprint`, `state`, `state_reason`, `version`, `created_at`, `updated_at`, `input` (only from `get_action`) |
| `ActionPage` | `items`, `next_cursor` (`None` on the last page) |
| `ActionEvent` | `sequence`, `type`, `from_state`, `to_state`, `actor_type`, `actor_id`, `data`, `created_at` |
| `Agent` | `id`, `name`, `created_at` |
| `ActionState` | The [states](../architecture/action-lifecycle.md). `Action.state` is plain text if this version does not know the state |

`Action.ensure_authorized()` raises the error below that matches its state, unless that is
`AUTHORIZED`.

## Errors

All derive from `AtlasError`.

| Error | State or cause | What to do |
|---|---|---|
| **`ActionNotRunnableError`** | The base of the next nine. Has `action` | Do not perform the action |
| `ApprovalPendingError` | `AWAITING_APPROVAL` | Call again after the decision |
| `ActionDeniedError` | `DENIED` by policy | Final |
| `ActionRejectedError` | `REJECTED` by a person | Final |
| `ActionInProgressError` | `EXECUTING` | Someone else is performing it |
| `ActionAlreadySucceededError` | `SUCCEEDED` | Nothing. It happened |
| `ActionFailedError` | `FAILED` | Final |
| `OutcomeUnresolvedError` | `OUTCOME_UNKNOWN`, `RECONCILING`, `MANUAL_REVIEW` | Wait until it is settled |
| `ActionNotAuthorizedError` | `REQUESTED`, `NOT_APPLIED` | Call again for a new decision |
| `LeaseLostError` | The claim ran out before the body started | Call again. It did not run |
| **`AtlasAPIError`** | Atlas refused. Has `status_code`, `code`, `message`, `details`, `request_id` | |
| `AuthenticationError` | The API key | Fix the key |
| `NotFoundError` | Not in this project | |
| `InvalidRequestError` | Can never succeed as written | Read `code` and `details` |
| `OperationKeyConflictError` | The key belongs to different content | A new operation needs a new key |
| **`AtlasUnavailableError`** | No usable answer. Has `request_id` | Do not perform the action. Calling again is safe |
| **`OutcomeNotReportedError`** | The body ended without a mark. Has `action` | Fix the code. Recorded as unknown |
| **`OutcomeNotRecordedError`** | It ran, but the outcome is not final. Has `action` | Never repeat it yourself |
| **`InvalidSignatureError`** | A webhook request is forged or old | Answer 4xx |
