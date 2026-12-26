# Action API (draft)

Nothing here is implemented yet. Registration and reads come in week 3; claims,
heartbeats, and outcomes in week 5. The contract freezes with the first SDK release.

The API key decides the tenant and project. Requests never name them.

## Errors

```json
{"error": {"code": "OPERATION_KEY_CONFLICT", "message": "...", "details": {}}}
```

| Status | Code | When |
|---|---|---|
| 401 | `UNAUTHENTICATED` | Missing, invalid, or revoked key |
| 403 | `FORBIDDEN` | Valid key without this permission |
| 404 | `NOT_FOUND` | Unknown, or belongs to another tenant or project |
| 409 | `OPERATION_KEY_CONFLICT` | Key reused with a different fingerprint |
| 409 | `ACTION_NOT_CLAIMABLE` | Claim refused; `details.state` says why |
| 409 | `LEASE_EXPIRED` | Heartbeat from an expired or superseded attempt |
| 409 | `OUTCOME_CONFLICT` | This attempt already reported a different outcome |
| 422 | `INVALID_REQUEST` | Fails the schema |
| 422 | `INVALID_ACTION_INPUT` | No canonical form; see [input fingerprint](../architecture/input-fingerprint.md) |

A denied action is a successful registration with `state: "DENIED"`, not an error.

## Register an action

`POST /api/v1/actions`

```json
{
  "name": "payments.refund",
  "operation_key": "case:1042:refund:1",
  "agent": "refund-bot",
  "resource": {"type": "invoice", "id": "INV-104"},
  "input": {"amount": 2000, "currency": "EUR"}
}
```

`201` for a new action, `200` for an identical repeat. The body is the same:

```json
{
  "id": "6f0c...",
  "name": "payments.refund",
  "operation_key": "case:1042:refund:1",
  "resource": {"type": "invoice", "id": "INV-104"},
  "input_fingerprint": "v1:93d6...",
  "state": "REQUESTED",
  "version": 1,
  "created_at": "2027-01-11T09:00:00Z",
  "updated_at": "2027-01-11T09:00:00Z"
}
```

A caller must check `state` before acting, because a repeat may already be finished.

The caller can mark input fields as sensitive. Atlas stores a marker in their place
([ADR-0015](../adr/0015-store-input-except-sensitive-fields.md)). How a request marks
them is settled with the endpoint in week 3.

## Read

- `GET /api/v1/actions`: newest first; filters `state` and `name`; cursor pagination.
- `GET /api/v1/actions/{action_id}`
- `GET /api/v1/actions/{action_id}/events`: ordered by `sequence`.

## Claim, heartbeat, and report

- `POST /api/v1/actions/{action_id}/claims` with `claim_request_id`. `201` returns
  `attempt_id`, `fencing_token`, `lease_expires_at`, and `idempotency_key`. Repeating
  the same `claim_request_id` returns `200` with the same attempt.
- `POST .../attempts/{attempt_id}/heartbeat` with `fencing_token`. `200` returns the new
  `lease_expires_at`.
- `POST .../attempts/{attempt_id}/outcomes` with `fencing_token` and an outcome of
  `applied` (receipt required), `not_applied` (with `retriable` and `reason`), or
  `unknown` (with `reason`). `200` when it decides the state, also on an identical
  repeat. `202` when the attempt is stale and the report is kept as evidence only.
