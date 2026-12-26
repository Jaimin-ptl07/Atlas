# Policies and approvals

A policy holds the rules for one action name in one project. Publishing creates a new
immutable version, which applies at once.

```json
[
  {
    "when": [{"field": "/input/amount", "op": "lte", "value": 2000}],
    "decision": "allow",
    "reason": "Refunds up to 20.00 are automatic."
  },
  {"decision": "require_approval", "reason": "Larger refunds need an operator.", "approval_ttl_seconds": 3600}
]
```

- The first rule whose conditions all hold decides. A rule without conditions always holds.
- `decision` is `allow`, `require_approval`, or `deny`. `reason` is shown to the agent
  and to reviewers.
- `field` is a JSON Pointer: `/input/...`, `/resource/type`, `/resource/id`, or `/agent`.
- `op` is `eq`, `ne`, `lt`, `lte`, `gt`, `gte`, `in` (with a list), or `exists` (with
  `true` or `false`). Ordering compares integers only, so send amounts that policies
  compare as whole cents.

## What cannot be decided is denied

- No policy for the action name, or no rule that applies.
- A condition on a field that is missing, marked sensitive, or of another type than the
  rule's value. Later rules are not tried. Test optional fields with `exists` first.

## When policy is evaluated

| Moment | Effect |
|---|---|
| Registration, also a repeat, of an action in `REQUESTED` or `NOT_APPLIED` | Decides the state |
| Approval | A policy that now denies wins. If the version changed, a new request replaces the old one |
| Claim | Must still allow, or require an approval that is valid |

Tightening a policy therefore stops actions that are already authorized. An action denied
this way is final: its operation key cannot be used again.

## Approvals

An approval is bound to the action, its input fingerprint, and the policy version the
reviewer saw. The request must be decided within `approval_ttl_seconds`; approving starts
the same period again, within which the action must be claimed. An approval permits one
attempt. A retry needs a new one.

## People and roles

Applications use API keys. People sign in with an email and password and have one role per
project; each role includes the ones above it.

| Role | Can |
|---|---|
| `developer` | Read everything in the project |
| `operator` | Decide approvals |
| `administrator` | Publish policies |

An API key can never decide an approval or publish a policy, and a person can never claim
an action ([ADR-0016](../adr/0016-agents-cannot-authorize-themselves.md)).
