# Action API (draft)

Everything here works. The contract freezes with the first SDK release.

Applications send `Authorization: Bearer <API key>`. The key decides the project. People
send a session token the same way, and `X-Atlas-Project` if they have several projects. Create keys with `python -m app.admin` ([server README](../../server/README.md)).

Send `X-Request-ID` (up to 64 letters, digits, `.`, `_`, or `-`) to correlate logs. Atlas
returns it, or a new one, and records it on the action's first event.

## Errors

```json
{"error": {"code": "OPERATION_KEY_CONFLICT", "message": "...", "details": {}}}
```

| Status | Code | When |
|---|---|---|
| 401 | `UNAUTHENTICATED` | Missing, invalid, or revoked key |
| 403 | `FORBIDDEN` | Valid key without this permission |
| 400 | `PROJECT_REQUIRED` | A person with several projects did not choose one |
| 401 | `INVALID_CREDENTIALS` | Wrong email or password |
| 404 | `NOT_FOUND` | Unknown, or belongs to another tenant or project |
| 409 | `OPERATION_KEY_CONFLICT` | Key reused with a different fingerprint |
| 409 | `ACTION_NOT_CLAIMABLE` | Claim refused; `details.state` says why |
| 409 | `LEASE_EXPIRED` | Heartbeat or repeated claim after the lease ended |
| 409 | `FENCING_TOKEN_MISMATCH` | The token does not belong to this attempt |
| 409 | `APPROVAL_CLOSED` | Already decided, expired, or withdrawn |
| 409 | `APPROVAL_SUPERSEDED` | The policy changed; `details.approval_id` is the new request |
| 409 | `POLICY_EXISTS`, `POLICY_VERSION_CONFLICT` | See [policies](#policies) |
| 409 | `OUTCOME_NOT_IN_QUESTION` | The outcome is known, or no lookup is waiting |
| 409 | `LOOKUP_NOT_CURRENT` | The outcome was settled, or another lookup took over |
| 409 | `OUTCOME_CONFLICT` | This attempt already reported a different outcome |
| 400, 422 | `INVALID_REQUEST` | Unreadable JSON, or fails the schema; unknown fields are rejected |
| 422 | `INVALID_ACTION_INPUT` | No [canonical form](../architecture/input-fingerprint.md), a NUL character, or a `sensitive_fields` entry that matches nothing |
| 422 | `UNKNOWN_AGENT` | The project has no agent with this name |
| 413 | `CONTENT_TOO_LARGE` | The request is over 1 MiB |
| 429 | `RATE_LIMITED`, `TOO_MANY_FAILURES` | Too many requests, or too many wrong passwords. Wait for `Retry-After` seconds |
| 503 | `UNAVAILABLE` | Atlas cannot reach its database. Repeat the request |

Errors never repeat the values that were sent.

A denied action is a successful registration with `state: "DENIED"`, not an error.

## Register an action

`POST /api/v1/actions`

```json
{
  "name": "payments.refund",
  "operation_key": "case:1042:refund:1",
  "agent": "refund-bot",
  "resource": {"type": "invoice", "id": "INV-104"},
  "input": {"amount": 2000, "currency": "EUR", "card": {"number": "4111..."}},
  "sensitive_fields": ["/card/number"]
}
```

`201` for a new action, `200` for an identical repeat. The body is the same:

```json
{
  "id": "6f0c...",
  "name": "payments.refund",
  "operation_key": "case:1042:refund:1",
  "agent_id": "ddc4...",
  "resource": {"type": "invoice", "id": "INV-104"},
  "input_fingerprint": "v1:93d6...",
  "state": "AUTHORIZED",
  "state_reason": "Refunds up to 20.00 are automatic.",
  "version": 2,
  "created_at": "2027-01-11T09:00:00Z",
  "updated_at": "2027-01-11T09:00:00Z"
}
```

A caller must check `state` before acting, because a repeat may already be finished.

`sensitive_fields` is optional and holds JSON Pointers (RFC 6901) into `input`. Atlas
stores `{"$atlas": "redacted"}` in place of each one
([ADR-0015](../adr/0015-store-input-except-sensitive-fields.md)). Hidden values still
count toward the fingerprint. A repeat does not change what the first request stored.

Registration evaluates the [policy](../architecture/policies.md), so the state is
`AUTHORIZED`, `AWAITING_APPROVAL`, or `DENIED`. Repeating it also gives an action in
`NOT_APPLIED`, or with an expired approval request, a new decision.

## Read

- `GET /api/v1/actions`: newest first. Filters: `state`, `name`. `limit` is 1 to 100,
  default 50. `search` matches the start of an operation key or resource ID. Repeat `state`
  to match any of several. Pass `next_cursor` back as `cursor`; `null` means the last page.
- `GET /api/v1/actions/{action_id}`: the fields above plus `input` as stored.
- `GET /api/v1/actions/{action_id}/events`: ordered by `sequence`.
- `GET /api/v1/agents`: ordered by name.

Lists return `{"items": [...]}`.

## Claim, heartbeat, and report

`POST /api/v1/actions/{action_id}/claims` with a new UUID for each claim:

```json
{"claim_request_id": "0b9c..."}
```

`201` for a new attempt. Repeating the same `claim_request_id` returns `200` with the same
attempt while its lease lasts, then `LEASE_EXPIRED`. Never share an ID between callers:
both would be told to run.

```json
{
  "attempt_id": "77aa...",
  "fencing_token": 1,
  "lease_expires_at": "2027-01-25T09:01:00Z",
  "lease_seconds": 60.0,
  "idempotency_key": "atlas-6f0c..."
}
```

Count `lease_seconds` from before the request was sent; do not compare
`lease_expires_at` with a local clock. Send `idempotency_key` to the provider.

`POST .../attempts/{attempt_id}/heartbeat` with `{"fencing_token": 1}` returns the new
`lease_expires_at` and `lease_seconds`.

`POST .../attempts/{attempt_id}/outcomes` with one of:

```json
{"fencing_token": 1, "outcome": "applied", "receipt": {"provider_reference": "re_1"}}
{"fencing_token": 1, "outcome": "not_applied", "retriable": false, "reason": "declined"}
{"fencing_token": 1, "outcome": "unknown", "reason": "ReadTimeout"}
```

Both return the action's `state` and `version`:

- `200`: the report decided the state. An identical repeat gets the same answer.
- `202`: the lease had expired and the report settled nothing, so it is only kept as
  evidence. While the outcome is still unknown, a late report does settle it, with `200`.

`GET /api/v1/actions/{action_id}/attempts` lists attempts by number.

## Approvals

- `GET /api/v1/approvals`: newest first, with the action and its stored input. Filters:
  `status=PENDING` and `action_id`. Pages like the action list.
- `GET /api/v1/approvals/{approval_id}`
- `POST /api/v1/approvals/{approval_id}/decision` with
  `{"decision": "approve", "reason": "..."}` or `"reject"`. Operators only.

## Policies

- `GET /api/v1/policies`, `GET /api/v1/policies/{policy_id}` with every version.
- `POST /api/v1/policies` with `action_name` and `rules`. Administrators only.
- `POST /api/v1/policies/{policy_id}/versions` with `rules` and the `base_version` that was
  edited. If someone published since, it fails with `POLICY_VERSION_CONFLICT`.

## Sessions

- `POST /api/v1/sessions` with `email` and `password` returns `token` and `expires_at`,
  12 hours later.
- `DELETE /api/v1/sessions/current` signs out.
- `GET /api/v1/me` returns the person and their role in each project.
- `POST /api/v1/me/password` with `current_password` and `new_password` (at least 12
  characters) also ends the person's other sessions.

## Project

- `GET /api/v1/project`: the project's name, and the names behind the IDs of agents,
  applications, and people.
- `GET /api/v1/overview`: how many actions are in each state, when the longest unchanged
  one last changed, and how many approvals are waiting.

## Reconciliation

See [reconciliation](../architecture/reconciliation.md).

- `GET /api/v1/reconciliation`: actions whose outcome is not known, oldest first, with the
  progress of their lookups.
- `GET /api/v1/actions/{action_id}/reconciliation` and `/receipts`.
- `POST /api/v1/actions/{action_id}/manual-resolution` with `outcome` (`applied` or
  `not_applied`), `reason`, and `evidence`. Operators only.
- `POST /api/v1/actions/{action_id}/reconciliation` makes the next lookup due now. Operators
  only.
- `POST /api/v1/reconciliation/lookups` with `action_names`: returns the next due `lookup`,
  or `null`. API keys only.
- `POST /api/v1/reconciliation/lookups/{request_id}/answers` with `lookup_number` and one of:

```json
{"result": "found", "provider_reference": "re_1"}
{"result": "not_found", "absence_proven_after_seconds": 120}
{"result": "failed", "reason": "ReadTimeout"}
```

## Webhook deliveries

- `GET /api/v1/deliveries?status=FAILED`
- `POST /api/v1/deliveries/{delivery_id}/retry`: only failed ones. Operators only.
