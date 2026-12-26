# Atlas

Atlas is an action integrity platform for AI agents: it identifies, authorizes, tracks, and reconciles the consequential operations an agent initiates in external systems.

## Language

### Ownership

**Tenant**:
The organization boundary. Nothing is visible across it.
_Avoid_: Account, customer, workspace

**Project**:
An application or environment grouping inside a Tenant.
_Avoid_: App, environment

**Agent**:
A registered identity that initiates Actions.
_Avoid_: Bot, client, user

### Actions

**Action**:
One logical business operation with an external effect, whatever the number of tries it takes.
_Avoid_: Job, task, tool call, request

**Operation Key**:
The caller's stable business identity for an intended operation; reusing it with changed input is a conflict.
_Avoid_: Idempotency key (reserved for the provider's), request ID

**Input Fingerprint**:
A hash of an Action's canonicalized input, used to detect changed intent.
_Avoid_: Checksum, signature

**Attempt**:
One claimed execution of an Action. An Action may have several.
_Avoid_: Retry, run, job

**Claim**:
The exclusive grant that lets one caller start an Attempt.
_Avoid_: Lock (reserved for database row locking)

**Lease**:
The period during which an Attempt is considered active. Its expiry says nothing about whether the external operation stopped or took effect.
_Avoid_: Timeout, lock

**Fencing Token**:
An increasing number that lets Atlas refuse writes from a superseded Attempt. It does not protect the external system.
_Avoid_: Version, lock token

**Provider Idempotency Key**:
The key passed to the external system, stable across every Attempt of an Action.
_Avoid_: Operation key

### Authorization

**Operator**:
A person who may decide Approvals in a Project.
_Avoid_: Approver, reviewer (as a role name)

**Policy**:
Versioned, deterministic rules that allow, deny, or require Approval for an Action.
_Avoid_: Guardrail, permission

**Approval**:
A person's decision, bound to an exact fingerprint, resource, and Policy version, that expires.
_Avoid_: Confirmation, sign-off

### Outcomes

**Outcome Unknown**:
The operation may have taken effect, but Atlas lacks the evidence to say. It is not a failure.
_Avoid_: Failed, timed out, error

**Not Applied**:
Evidence establishes that the operation did not take effect; it may be tried again with fresh authorization.
_Avoid_: Failed, missing

**Failed**:
The operation did not take effect and trying again cannot succeed.
_Avoid_: Error, using it for an unknown outcome

**Receipt**:
Evidence of an external effect. An agent saying "done" is a claim, not a Receipt.
_Avoid_: Response, result, log

**Reconciliation**:
Establishing what happened to an Action whose outcome is unknown.
_Avoid_: Retry, sync

**Manual Review**:
Resolution by an authorized person when Reconciliation cannot settle the outcome.
_Avoid_: Override, escalation

### Record

**Action Event**:
An immutable entry in an Action's history.
_Avoid_: Log line, notification

**Outbox Event**:
A record awaiting delivery, saved together with the change it announces. It may be delivered more than once.
_Avoid_: Message, webhook

## Legacy

Document, Job, and Processing Stage belong to the frozen M4 pipeline and are defined in `server/app/legacy/documents/README.md`.
