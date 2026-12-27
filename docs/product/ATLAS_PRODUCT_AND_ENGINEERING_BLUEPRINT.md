# Atlas — Product & Engineering Blueprint

> **Document type:** Product definition, architecture reference, MVP specification, and 12-week implementation plan  
> **Status:** Proposed baseline for implementation; validate against the current repository before changing code  
> **Planning window:** 28 December 2026 – 21 March 2027, with 22–24 March reserved for stabilization  
> **Primary audience:** Claude Code, developers, maintainers, and technical reviewers  
> **Product name:** Atlas  
> **Proposed category:** Action integrity platform for AI agents

---

## 0. How to use this document

This document is the working source of truth for Atlas's product intent and near-term engineering direction. It is not a claim that every described feature already exists.

When implementing:

1. Inspect the checked-out repository and current branch first. The repository may have changed since this document was written.
2. Treat sections labeled **Proposed**, **Target**, or **MVP** as requirements or design intent, not as existing implementation.
3. Do not silently change product positioning, state semantics, public API contracts, or architecture decisions. Raise a design question and update the relevant ADR/specification before making a material change.
4. Prefer small vertical slices over broad refactors.
5. Every behavior involving retries, authorization, external side effects, concurrency, or recovery must have an explicit invariant and automated test.
6. Never claim universal exactly-once execution for arbitrary external systems.
7. Do not introduce microservices, Kafka, Kubernetes, or a new infrastructure dependency without a specific, demonstrated requirement.

The product is intended to evolve. Keep decisions explicit and versioned rather than treating this document as immutable law.

---

# Part I — Product Definition

## 1. Executive summary

**Atlas is an open-source, self-hostable action integrity platform for AI agents.**

It helps engineering teams manage the lifecycle of consequential actions initiated by AI applications: actions that write to external systems, change business records, trigger workflows, or otherwise create real-world effects.

Examples include:

- Issuing a refund or creating a payment.
- Updating a CRM or ERP record.
- Creating, assigning, or closing a support ticket.
- Submitting an application or business request.
- Provisioning infrastructure.
- Updating a financial record.
- Sending an external communication.

Atlas is not an agent framework, RAG platform, model gateway, general-purpose workflow engine, or generic observability product. It does not build the agent or decide what the agent should reason about. It provides a control and evidence layer around selected consequential actions.

### 1.1 Product statement

> **Know what your agent attempted. Control what it is allowed to do. Establish what actually happened.**

### 1.2 Positioning

> **Atlas — the action integrity layer for AI agents.**

Atlas provides a developer SDK, a backend control plane, and a web-based operations console. Developers integrate Atlas into an existing AI application. Atlas manages action identity, policy decisions, approvals, attempt records, outcome reporting, reconciliation, and audit history. People use the console to investigate, approve, and resolve actions.

### 1.3 Three product surfaces

1. **SDK and integrations:** installed in the customer's application; instruments the business operations selected by developers.
2. **Control plane:** FastAPI backend, PostgreSQL action journal, policy and approval services, and background processing.
3. **Web console:** a web application for engineering, platform, security, and operations users to inspect and manage actions.

The three surfaces are one product, not three unrelated products.

---

## 2. Problem statement

AI applications increasingly use tools to perform real operations. Existing agent frameworks provide orchestration, tool calling, state management, and various checkpoint or interrupt mechanisms. Workflow engines provide durable execution and retry capabilities. Observability systems provide traces and evaluation workflows.

However, a consequential external side effect crosses multiple independent failure boundaries:

- Agent process and framework state.
- SDK or application runtime.
- Atlas control plane (when used).
- Network connection.
- External provider or business system.
- Customer's own database.
- Human approval or intervention.

A system can fail after the destination has committed an operation but before the caller receives or persists its response.

Example:

1. An agent proposes a refund.
2. The application sends a refund request to a payment provider.
3. The provider commits the refund.
4. The response is lost or times out.
5. The agent framework records a failed tool call or resumes from a checkpoint.
6. The application retries.
7. The business operation may be repeated unless the external side effect is idempotent or reconciled.

The key distinction is:

**A failed request is not necessarily a failed business operation.**

Atlas is designed to preserve that distinction and provide a controlled lifecycle for consequential actions.

### 2.1 Core user problem

> When an AI agent initiates a consequential operation in an external system, the engineering team needs stable action identity, current authorization, safe execution/retry semantics, and evidence of the external outcome—even when a worker crashes, a timeout is ambiguous, an approval pauses execution, or components restart.

### 2.2 What Atlas is not trying to solve

Atlas does not initially solve:

- Building or hosting LLMs.
- Prompt engineering or model selection.
- RAG and knowledge retrieval.
- Document parsing, OCR, or ETL.
- General agent planning, reasoning, or memory.
- General-purpose workflow orchestration.
- Full enterprise IAM or secrets management.
- Generic LLM tracing and evaluation.
- Model-provider routing or token-budget management.
- Arbitrary API proxying for every external request.

Those systems may integrate with Atlas, but they are not Atlas's core product responsibility.

---

## 3. Target customers and users

### 3.1 Initial ideal customer profile (hypothesis)

Initial beachhead:

**AI product companies and AI engineering teams operating production agents with write-capable tools.**

Likely characteristics (to validate, not hard market boundaries):

- Small or medium AI engineering team, approximately 5–50 engineers.
- One or more agents in production or controlled customer pilots.
- Uses LangGraph, LangChain, or a custom Python agent runtime.
- Integrates with CRM, support, finance, ERP, SaaS, internal APIs, or databases.
- Has actions capable of changing external/business state.
- Has written application-specific idempotency, retry, approval, audit, or reconciliation logic—or has known gaps in those areas.

### 3.2 Roles

| Role | Primary concern | Atlas value |
|---|---|---|
| AI/backend engineer | Integrate actions and prevent unsafe retries | SDK, action identity, execution protocol, debugging |
| Platform engineer/SRE | Operational ownership, recovery, concurrency, visibility | Action lifecycle, leases, event history, metrics, exception queue |
| Security engineer | What can an agent do and under whose authority? | Policy decisions, action-bound approvals, audit records |
| Operations reviewer | What is waiting, unresolved, or needs human judgement? | Approval inbox and exception management |
| CTO/engineering manager | Production risk and maintenance cost | Reduced custom action-control code and operational uncertainty |

### 3.3 Job to be done

> When my AI application attempts a consequential business operation, I need to know that the operation is permitted, identify it consistently across retries, prevent unsafe duplicate effects where the destination allows it, and establish whether it actually succeeded—even when the execution is interrupted or a human must intervene.

### 3.4 Adoption hypothesis

Teams will adopt Atlas if it is materially easier and safer than independently implementing action identity, idempotency coordination, action-bound approval, outcome reconciliation, and audit history in each AI application.

This is a hypothesis to validate through interviews and pilots. Technical evidence of a problem does not by itself prove willingness to adopt a separate platform.

---

## 4. Product principles

These principles govern design and implementation.

1. **Action, not agent, is the primary domain object.** Atlas manages a logical business operation, not an entire agent run.
2. **Unknown is a first-class outcome.** Never translate ambiguity into success or definite failure.
3. **Intent is not authorization.** A model's confidence or tool call does not grant permission.
4. **Approval binds to exact intent.** Approval is tied to an immutable input fingerprint, target resource, and policy version.
5. **External effects are not atomically controlled by Atlas.** Be explicit about the limits of local transactions and remote APIs.
6. **Stable logical identity survives retries.** Each attempt is separately identified.
7. **Evidence is different from a claim.** An agent message saying “done” is not a provider receipt.
8. **Customer business code and secrets remain in the customer's environment.** Atlas should not proxy every external call by default.
9. **Integration must be incremental.** Developers should instrument selected tools without rewriting their agent framework.
10. **Modular monolith first.** Strong internal boundaries, one backend codebase and database initially, independently runnable API and worker processes.
11. **Open-source and self-hostable first.** Cloud hosting may follow after the self-hosted product proves useful.
12. **Prefer deterministic control.** Authorization, state transitions, idempotency, and audit correctness must not depend on LLM judgement.

---

## 5. Product boundaries and competitive positioning

Atlas complements, rather than replaces, existing infrastructure.

| Category | Existing responsibility | Atlas boundary |
|---|---|---|
| Agent frameworks (e.g. LangGraph) | Agent state, planning, tool routing, orchestration | Controls selected consequential action lifecycles |
| Durable workflow engines (e.g. Temporal, Restate, DBOS, Inngest) | Workflow execution, persistence, retries, timers, recovery | Adds action-level business identity, authorization, approval, receipt and reconciliation; integrates rather than replaces |
| AI observability/evaluation (e.g. Langfuse, LangSmith) | Traces, prompts, datasets, scoring, evaluation | Tracks authoritative action lifecycle and external-effect evidence; can link traces |
| LLM gateways (e.g. LiteLLM) | Model routing, provider management, token usage and budgets | Focuses on downstream business actions, not model calls |
| IAM/secrets tools | Identity, credentials, permission infrastructure | Uses customer identity and authorization context; does not replace enterprise IAM or secrets managers |
| Human workflow systems | General task routing, forms, queues and approvals | Provides action-aware approvals and resume/reconciliation context |

Atlas must not claim a capability is unique until it has been compared with the current versions of relevant products.

### 5.1 Differentiation hypothesis

Atlas's potential wedge is the lifecycle boundary between an agent's proposed action and a verifiable external business effect:

- Stable business-action identity across attempts.
- Action-bound policy and human approval.
- A distinct unknown-outcome state.
- Reconciliation using destination evidence.
- A shared audit timeline across retries and operator intervention.
- Lightweight integration without migrating the whole workflow to Atlas.

### 5.2 Product validation questions

- Do target teams maintain this capability themselves?
- Which parts are not adequately solved by their existing framework or workflow engine?
- Does a small SDK plus control plane reduce complexity, or add another operational dependency?
- Which destination APIs support idempotency or status lookup?
- How often do unknown outcomes and approval pauses actually occur?
- Who owns the budget and operational responsibility?

---

# Part II — Product Architecture

## 6. Overall platform architecture

Atlas has three principal deployment surfaces.

### 6.1 Customer application environment

Runs in the customer's infrastructure:

- AI application and agent framework.
- Atlas SDK and framework adapter.
- Customer's business tool functions/handlers.
- Credentials for CRM/payment/ERP/SaaS systems.
- Customer databases and business services.

The SDK contacts the Atlas control plane for action registration, policy decisions, execution claims, and outcome reporting. The business handler runs locally in the customer application by default.

### 6.2 Atlas control plane

Runs as a self-hosted or hosted service:

- REST API.
- Action lifecycle application service.
- Policy and approval modules.
- PostgreSQL persistence.
- Event journal and transactional outbox.
- Background worker for outbox delivery, lease expiry, notifications, and reconciliation scheduling.

### 6.3 Atlas web console

Runs as a Next.js web application:

- Overview.
- Action explorer and action detail.
- Approval inbox.
- Exception/reconciliation queue.
- Agent/application/project views.
- Policy administration.
- Audit timeline.
- Users, API keys, and settings.

### 6.4 Architectural diagram

```mermaid
flowchart TB
  subgraph CUSTOMER[Customer environment]
    APP[AI application]
    AGENT[LangGraph / custom agent]
    SDK[Atlas Python SDK]
    HANDLER[Customer business handler]
    EXT[CRM / payment / ERP / SaaS API]
    APP --> AGENT --> SDK --> HANDLER --> EXT
  end

  subgraph ATLAS[Atlas deployment]
    API[FastAPI control API]
    CORE[Action lifecycle]
    POLICY[Policy and approval]
    DB[(PostgreSQL)]
    WORKER[Background worker]
    API --> CORE
    CORE --> POLICY
    CORE --> DB
    POLICY --> DB
    WORKER --> DB
  end

  subgraph CONSOLE[Atlas web console]
    WEB[Next.js application]
  end

  SDK <-->|Register / authorize / claim / report| API
  WEB <-->|REST API| API
```

### 6.5 Key runtime boundary

The customer executes the business operation locally. Atlas records and controls its lifecycle remotely (or within the customer's self-hosted environment).

Atlas does not proxy every business API request by default. This keeps customer credentials and business logic in the customer environment.

This introduces a control-plane dependency for protected actions. For the MVP, high-risk actions must fail closed when required authorization or claim state cannot be confirmed. Customer-defined fallback for lower-risk actions may be considered later, but must be explicit, auditable, and never silently assumed.

---

## 7. Modular monolith architecture

### 7.1 Decision

Atlas backend will use a **Modular Monolith** architecture.

It is one backend codebase with explicit domain modules and controlled internal interfaces. It is not a collection of microservices.

Initial deployment processes:

- API process: serves HTTP requests.
- Worker process: handles background tasks.
- Both run from the same codebase and use the same PostgreSQL database initially.

The Python SDK is separately installable but can live in the same repository/monorepo.

### 7.2 Why modular monolith

- Easier development and local operation for a small team.
- Atomic database transactions across related modules when appropriate.
- Less network failure and deployment complexity than early microservices.
- Clear domain ownership and testable module boundaries.
- Ability to extract a module later if independent scaling, deployment, or ownership is justified by evidence.

### 7.3 Proposed backend structure

This is a target shape, not an instruction to rewrite the existing repository in one large change.

```text
server/
  app/
    main.py
    api/
      v1/
        router.py
    modules/
      actions/
        domain/
        models/
        schemas/
        repository.py
        service.py
        api.py
      attempts/
        domain/
        models/
        repository.py
        service.py
      policies/
        domain/
        models/
        schemas/
        repository.py
        service.py
        api.py
      approvals/
        domain/
        models/
        schemas/
        repository.py
        service.py
        api.py
      reconciliation/
        domain/
        models/
        repository.py
        service.py
      audit/
        models/
        repository.py
        service.py
      notifications/
        models/
        outbox.py
        dispatcher.py
    shared/
      config/
      database/
      auth/
      security/
      observability/
      errors/
      clock/
    workers/
      main.py
      outbox_worker.py
      reconciliation_worker.py
  tests/
    unit/
    integration/
    concurrency/
    fault_injection/
  alembic/
```

SDK:

```text
packages/
  python-sdk/
    pyproject.toml
    src/atlas/
      __init__.py
      client.py
      config.py
      actions.py
      context.py
      results.py
      exceptions.py
      decorators.py
      integrations/
        langgraph/
```

Other repository areas:

```text
client/       # Next.js web console
examples/     # Runnable reference applications
experiments/  # Load tests, race probes, failure injection
 docs/        # Product, architecture, API, SDK and operations documentation
```

### 7.4 Module dependency rules

- Modules own their domain rules and persistence behavior.
- A module must not import another module's private repository or ORM internals.
- Cross-module interactions use public service interfaces, domain events, or application-level orchestrators.
- Shared code must remain genuinely generic; do not turn `shared/` into a miscellaneous dumping ground.
- API route handlers remain thin and call module services.
- Repositories do not own transaction commits. Application/domain services define transaction boundaries.
- Avoid circular imports.
- Avoid cross-module direct writes to another module's tables.

### 7.5 Database boundary

One PostgreSQL database initially. Tables are logically owned by modules. Cross-module SQL joins may be appropriate for read models, but writes must respect domain ownership and transaction boundaries.

### 7.6 Service extraction criteria

Do not extract a microservice merely because a module exists. Consider extraction only when there is a concrete need for:

- Independent scaling profile.
- Separate deployment cadence or fault isolation.
- Independent team ownership.
- Distinct security/network boundary.
- Resource isolation.

An ADR and migration plan are required before extraction.

---

## 8. Core domain model

The primary concept is an **Action**.

An Action represents one logical business operation, not one LLM tool call and not one execution attempt.

Example:

- `action_name`: `payments.refund`
- `resource`: invoice `INV-104`
- `operation_key`: `support-case:CASE-104:refund:1`
- `input`: refund amount and relevant business arguments

The logical action can have multiple attempts. It can require approval. It can produce a receipt. It can remain unresolved.

### 8.1 Entities

| Entity | Purpose |
|---|---|
| Tenant | Organization boundary |
| Project | Application/environment grouping inside a tenant |
| Agent | Registered initiator identity |
| Action | Logical business operation |
| Attempt | One claimed execution attempt |
| Policy | Versioned deterministic authorization rules |
| Approval | Human decision bound to an exact action fingerprint |
| ActionEvent | Append-only lifecycle/audit event |
| Receipt | Evidence of the external effect or its verification |
| OutboxEvent | Transactionally persisted event awaiting publication |
| APIKey | Scoped application/service credential |
| ReconciliationRequest | A request to establish an ambiguous outcome |

### 8.2 Identity separation

These identifiers have different meanings and must not be conflated.

| Identifier | Meaning | Stability |
|---|---|---|
| `action_id` | Atlas ID for one logical business operation | Stable across retries |
| `operation_key` | Caller-supplied business idempotency identity | Stable for the same intended operation |
| `attempt_id` | One execution attempt | New per attempt |
| `idempotency_key` | Key supplied to downstream provider if supported | Stable across retries of the same logical action |
| `approval_id` | One human authorization decision | Unique per decision |
| `receipt_id` | Evidence record | Unique per receipt/version |
| `event_id` | One immutable event | Stable across delivery retries |

### 8.3 Action key scope

Initial uniqueness constraint:

```sql
UNIQUE (tenant_id, project_id, operation_key)
```

The exact scope may be adjusted after domain review, but must be enforced by the database.

### 8.4 Input fingerprinting

- Canonicalize the action input deterministically.
- Include a canonicalization/schema version.
- Calculate a cryptographic hash (e.g. SHA-256) over the canonical representation.
- Persist the hash and the input, with fields the caller marks sensitive replaced by a marker (ADR-0015).
- If an existing operation key is submitted with a different input fingerprint, return a conflict rather than silently reusing the action.
- Exclude volatile fields (timestamps, random request IDs) from the business input fingerprint unless they are semantically meaningful.
- Document canonicalization rules and test them.

The exact rules are in `docs/architecture/input-fingerprint.md`.

Never use a hash as a substitute for authorization or payload validation.

---

## 9. Action lifecycle and state machine

### 9.1 MVP states

- `REQUESTED`: action intent persisted, policy evaluation pending or in progress.
- `DENIED`: policy or authorization rejects the operation.
- `AWAITING_APPROVAL`: human decision is required.
- `AUTHORIZED`: current policy and required approval permit an attempt.
- `EXECUTING`: one attempt has been claimed and dispatched/started according to the SDK protocol.
- `SUCCEEDED`: the external effect is supported by an accepted receipt or authoritative confirmation.
- `FAILED`: the operation is known not to have been applied, and a retry cannot succeed. Terminal.
- `OUTCOME_UNKNOWN`: the operation may have been applied, but Atlas does not have adequate evidence.
- `RECONCILING`: an authoritative lookup or evidence-gathering process is in progress.
- `NOT_APPLIED`: the current attempt or reconciliation has established that the operation did not occur. A new attempt still requires current authorization.
- `MANUAL_REVIEW`: automated reconciliation cannot establish the outcome and an operator is required.
- `REJECTED`: a reviewer rejected an approval request.

A terminal-state policy must be explicit. Some states may be terminal for a particular action version while allowing a separately identified new action. Do not reopen a successful action for a new business operation.

### 9.2 Permitted transitions

The transition table, its conditions, and the failure-mode matrix are in `docs/architecture/action-lifecycle.md`, which replaces the initial proposal that was here.

The domain layer must reject illegal transitions. The database should enforce appropriate optimistic version checks/constraints where practical. Every transition creates an ActionEvent in the same transaction as the state change.

### 9.3 Unknown is not failure

Do not implement:

```text
HTTP timeout => FAILED => retry
```

Correct default:

```text
Request dispatched
    -> response timeout / connection lost after possible dispatch
    -> OUTCOME_UNKNOWN
    -> reconcile
    -> SUCCEEDED if confirmed applied
    -> NOT_APPLIED if authoritatively absent
    -> MANUAL_REVIEW if unresolved
```

A connection failure before dispatch can sometimes be classified as not applied, but only if the SDK/transport can prove the request was never sent. Be conservative.

---

## 10. Execution protocol

The SDK and control plane need a small, explicit protocol.

### 10.1 Proposed flow

1. **Prepare/register:** SDK sends tenant/project/agent identity, action name, operation key, resource, input fingerprint, and relevant metadata.
2. **Resolve existing action:** identical operation-key + identical input returns the existing action; changed input returns conflict.
3. **Policy evaluation:** Atlas evaluates current policy. Result is allow, deny, or approval required.
4. **Approval pause:** if required, SDK does not invoke the handler. It returns or raises a typed approval-pending outcome to the application/framework adapter.
5. **Claim:** when authorized, SDK requests an atomic execution claim.
6. **Attempt:** Atlas creates an attempt ID, claim token/fencing version, lease expiry, and stable downstream idempotency key.
7. **Local execution:** SDK invokes the customer's handler in the customer's process. It does not hold a DB transaction open during the external request.
8. **Report:** SDK submits success with receipt, definite failure, or unknown outcome.
9. **Persist:** Atlas atomically updates action/attempt state, writes the action event and outbox event.
10. **Reconcile:** unknown outcomes are looked up via provider adapter or moved to manual review.

### 10.2 Provisional SDK interface

The public API is not frozen. It exists in `packages/python-sdk`:

```python
from atlas import Atlas, Resource

atlas = Atlas(
    "http://localhost:8000",
    api_key="atlas_dev_key",
)

async with atlas.action(
    name="payments.refund",
    operation_key="case:1042:refund:1",
    agent="refund-bot",
    resource=Resource(type="invoice", id="INV-104"),
    input={"amount": 2000},
) as attempt:
    result = await payment_provider.refund(
        invoice_id="INV-104",
        amount=2000,
        idempotency_key=attempt.idempotency_key,
    )
    attempt.mark_applied(provider_reference=result.refund_id)
```

Python cannot skip an `async with` body, so entering the context raises a specific exception when the action must not run: denied, rejected, approval pending, already finished, outcome unresolved, or claimed by another caller. The handler body runs only with a valid claim.

The body reports with `mark_applied`, `mark_not_applied`, or `mark_unknown`. Without a report, the outcome is unknown.

The final interface must avoid hiding important control flow in magic decorator behavior. Explicit async context managers and typed outcomes are acceptable starting points. A decorator may be a convenience layer after the underlying protocol is stable.

### 10.3 SDK responsibilities

- Configuration and authenticated HTTP client.
- Timeouts and bounded retries for safe control-plane requests.
- Action registration and lookup.
- Input fingerprinting or verified server fingerprint contract.
- Claim and lease context.
- Stable downstream idempotency key.
- Typed outcome reporting.
- Correlation IDs and OpenTelemetry context propagation.
- Clear errors for unavailable Atlas, denied action, approval pending, conflict, expired claim, and ambiguous result.

### 10.4 SDK must not

- Execute arbitrary customer tools on Atlas servers.
- Store the customer's payment/CRM credentials in Atlas by default.
- Retry a possibly applied non-idempotent side effect without reconciliation.
- Claim exactly-once behavior for arbitrary external systems.
- Expose a database session to application handlers.
- Keep a control-plane transaction open while handler code runs.

---

## 11. Idempotency, attempts, leases, and concurrency

### 11.1 Idempotency model

There are multiple distinct levels:

1. **Action creation idempotency:** a unique tenant/project/operation key creates one logical action.
2. **Claim idempotency:** an action cannot be claimed by multiple valid workers/attempts at the same time unless an explicitly designed mode permits it.
3. **Provider idempotency:** stable key is passed to the external provider if supported.
4. **Receipt deduplication:** repeated reports/events with the same stable IDs do not create duplicate logical receipts.
5. **Consumer idempotency:** outbox/webhook consumers deduplicate repeated deliveries.

Do not call this universal exactly-once execution. The expected delivery model is generally at-least-once with idempotent processing and explicit unknown outcomes.

### 11.2 Attempts

Each attempt stores:

- `attempt_id`.
- `action_id`.
- attempt number.
- status.
- worker/process identity (where useful).
- started, heartbeat, and finished timestamps.
- lease expiry.
- claim/fencing version.
- failure classification.
- provider request/correlation reference (redacted).

### 11.3 Claiming

Claims must be atomic. A read-then-write sequence is not acceptable.

Use a short transaction and row lock/conditional update. Create the attempt and update the action's version/state atomically.

### 11.4 Lease and fencing

- A lease describes the period during which an attempt is considered active.
- A heartbeat can extend the lease under defined rules.
- A monotonically increasing fencing/version token prevents stale attempts from updating Atlas state after a newer attempt/claim takes over.
- A lease expiry does not prove the external operation stopped.
- A stale worker may still complete an external request after its lease expires. Atlas must not allow that worker to overwrite current state. Record late observations as evidence/events where safe.
- Never assume a fencing token protects a downstream API unless the downstream system also enforces it.

### 11.5 Transaction boundaries

- Keep database transactions short.
- Never hold row locks while waiting for LLMs, tools, or external APIs.
- Use conditional updates/version checks for finalization.
- Persist action state, action event, and outbox event atomically.
- Do not pretend Atlas and the provider participate in a shared ACID transaction.

---

## 12. Policy and human approval

### 12.1 MVP policy model

Start with simple deterministic policies. Avoid building a general-purpose policy language before users need it.

The rule format and its semantics are in `docs/architecture/policies.md`.

The actual schema should be typed and validated; do not execute arbitrary YAML, Python expressions, or user-provided code.

### 12.2 Policy decision

The initial decision set:

- `ALLOW` / authorized.
- `DENY`.
- `REQUIRE_APPROVAL`.

If no policy matches an action, the decision is `DENY`, with a reason that names the missing policy.

Policy evaluation must record:

- policy ID and immutable version.
- action name.
- normalized input hash.
- resource identity.
- relevant actor/tenant identity.
- decision and reason.
- evaluation timestamp.

### 12.3 Approval binding

Approval must bind to:

- `action_id`.
- input fingerprint.
- resource identifier.
- policy version.
- requested operation.
- reviewer identity.
- decision and reason.
- expiry.

If material inputs or target resource change, prior approval is invalid. Re-evaluate current policy/authorization immediately before claim/execution.

### 12.4 MVP approval UX

- Pending approval list.
- Action name and resource.
- Redacted proposed arguments.
- Policy reason.
- Requesting agent/application.
- Approve/reject with reason.
- Expiration and status.
- Full audit trail.

Atlas must not use an LLM to make the final allow/deny decision in the MVP.

---

## 13. Receipts and reconciliation

### 13.1 Receipt model

A receipt is evidence about an external effect. It can include:

- Provider/system name.
- External reference ID.
- Verification status and method.
- Provider response classification.
- Hash or redacted response metadata.
- Observed timestamp.
- Source: SDK, provider adapter, webhook, or human evidence.

A receipt must not simply copy an agent's free-form success message.

### 13.2 Reconciliation

MVP reconciliation should support:

1. Manual operator review with evidence and reason.
2. One reference fake provider used for automated status lookup and fault injection.
3. A provider-adapter interface so additional lookups can be implemented later.

A provider adapter should specify:

- How to look up an operation.
- What result is authoritative.
- How absence is established.
- How eventual consistency or lookup lag is handled.
- Which results remain unknown.

Do not infer `NOT_APPLIED` from a temporarily empty or stale provider lookup.

### 13.3 Manual resolution

Only an authorized operator can resolve an action manually. Require a reason and evidence reference/description. Record the identity, time, and exact resolution decision in the immutable event history.

---

## 14. Audit journal, events, outbox, and notifications

### 14.1 Action event journal

Each important domain transition appends an event, for example:

- action requested.
- policy allowed/denied.
- approval requested.
- approval granted/rejected/expired.
- attempt claimed.
- attempt started.
- provider request outcome unknown.
- receipt received.
- reconciliation started/completed.
- manual review resolved.

The current action status can be stored as a projection for efficient reads. The event history provides the audit timeline.

### 14.2 Transactional outbox

When Atlas changes state and needs to publish an event/webhook, insert the outbox record in the same database transaction as the state change.

The background worker:

- Claims available outbox events atomically.
- Uses bounded leases/claiming.
- Publishes to webhook/notification destinations.
- Records delivery status and attempts.
- Retries with backoff.
- Uses stable event IDs for deduplication.
- Moves poison/exhausted delivery to a visible failed state/DLQ-like table or queue.

MVP can use PostgreSQL polling and `FOR UPDATE SKIP LOCKED`. Kafka is not required.

### 14.3 Event semantics

Assume at-least-once delivery. Consumers must be idempotent. Do not promise exactly-once event delivery.

---

# Part III — Web Application and API

## 15. Web console

The web application is a core product surface, not a decorative dashboard.

### 15.1 Initial sections

1. **Overview:** action volume and state counts, pending approvals, unknown outcomes, aging exceptions, recent activity.
2. **Actions:** search, filters, pagination, action detail and timeline.
3. **Approvals:** pending requests, exact action data, policy reason, approve/reject.
4. **Exceptions:** unknown outcomes, expired claims, reconciliation status, manual review and evidence capture.
5. **Agents/Applications:** registered identities, projects, framework metadata, environment (initial/basic).
6. **Policies:** create/version/view simple deterministic policies.
7. **Audit:** query lifecycle decisions/events.
8. **Settings:** API keys, user roles, project settings and deployment information (MVP scope limited).

### 15.2 Action detail page

Must show:

- Action ID and operation key (appropriately masked).
- Tenant/project/agent/application identity.
- Action name and resource.
- Input fingerprint and redacted summary.
- Current state and state version.
- Policy decision and policy version.
- Approval status and reviewer.
- Attempt list with timestamps and outcomes.
- Receipt/provider reference.
- Full event timeline.
- Available safe operator actions.

### 15.3 UX principles

- Make `OUTCOME_UNKNOWN` visually distinct from ordinary failure.
- Never offer a generic “retry” button for an unknown outcome.
- Show why an action is blocked or awaiting approval.
- Make the next safe operator action explicit.
- Display evidence quality/source.
- Require confirmation and reason for manual resolution.
- Enforce permissions in the backend; hiding buttons is not authorization.

---

## 16. Initial REST API (proposed)

The API is versioned. Exact request/response schemas must be documented before SDK release.

### Actions

```text
POST   /api/v1/actions
GET    /api/v1/actions
GET    /api/v1/actions/{action_id}
GET    /api/v1/actions/{action_id}/events
GET    /api/v1/actions/{action_id}/attempts
POST   /api/v1/actions/{action_id}/claims
POST   /api/v1/actions/{action_id}/attempts/{attempt_id}/heartbeat
POST   /api/v1/actions/{action_id}/attempts/{attempt_id}/outcomes
```

### Approvals

```text
GET    /api/v1/approvals
GET    /api/v1/approvals/{approval_id}
POST   /api/v1/approvals/{approval_id}/decision
```

### Policies

```text
GET    /api/v1/policies
POST   /api/v1/policies
GET    /api/v1/policies/{policy_id}
POST   /api/v1/policies/{policy_id}/versions
```

### Reconciliation

```text
GET    /api/v1/reconciliation
POST   /api/v1/actions/{action_id}/reconciliation
POST   /api/v1/actions/{action_id}/manual-resolution
```

### Registration and health

```text
POST   /api/v1/agents
GET    /api/v1/agents
GET    /health
GET    /ready
```

This is a proposed endpoint inventory. Do not implement every endpoint in one batch. Use typed schemas, explicit status codes, idempotency semantics, error codes, pagination, and auth requirements.

---

# Part IV — Security, Privacy, and Operations

## 17. Security and tenancy

### 17.1 Tenant boundaries

Every action, attempt, approval, policy, event, and receipt must be scoped to a tenant and project where applicable.

- Derive tenant/project access from the authenticated credential, not an untrusted request field alone.
- Enforce scoping in service/repository queries and where useful with database constraints/RLS as a later hardening option.
- Add cross-tenant negative tests for every relevant endpoint.
- Never rely on frontend filtering.

### 17.2 API keys

- Store only a secure hash of API keys, not plaintext.
- Show the secret only at creation time.
- Support revocation and rotation.
- Scope credentials to tenant/project and purpose.
- Use constant-time comparisons where applicable.
- Log key identifier, never key material.

### 17.3 Human identity

MVP can use basic local user authentication/roles if needed for a working console. Production hardening should add OIDC/SSO and more granular role management. Do not invent a full enterprise IAM implementation in the MVP.

### 17.4 Secrets and external credentials

Atlas does not store customer provider secrets by default. The customer handler uses local secrets or its own secret manager.

### 17.5 Sensitive payload handling

- Minimize persisted payloads.
- Replace fields the caller marks sensitive before storing the input (ADR-0015).
- Allow customer-configurable payload retention.
- Avoid logging raw inputs/provider responses by default.
- Store hashes and safe summaries where possible.
- Document which fields leave the customer's application and are sent to Atlas.

### 17.6 Audit integrity

Audit events should be append-only at the application level, with strict write permissions and an explicit retention/export model. Cryptographic hash chaining or external immutable storage may be considered after the MVP; do not claim tamper-proof audit without a defined threat model and implementation.

### 17.7 SDK/control-plane outage behavior

The SDK must have explicit behavior for:

- Atlas unavailable before action registration.
- Atlas unavailable after claim but before handler call.
- Atlas unavailable while handler is running.
- Atlas unavailable after external success but before outcome report.

For high-risk protected actions, failure to obtain a valid current authorization/claim should block execution. If Atlas becomes unavailable after the provider may have committed, the SDK/customer app must preserve an unknown state and reconcile later; it must not blindly dispatch again.

---

## 18. Observability

Atlas must instrument itself and propagate correlation context across SDK, API, worker, and customer app where possible.

### 18.1 Initial metrics

```text
atlas_actions_created_total
atlas_actions_succeeded_total
atlas_actions_failed_total
atlas_actions_unknown_total
atlas_action_claim_duration_seconds
atlas_action_completion_duration_seconds
atlas_action_resolution_duration_seconds
atlas_approval_pending
atlas_outbox_pending
atlas_outbox_delivery_failures_total
atlas_worker_active
atlas_worker_lease_expirations_total
atlas_database_pool_checked_out
atlas_database_pool_wait_seconds
```

### 18.2 Trace context

- Propagate W3C trace context from customer app through SDK to Atlas API.
- Record action_id and attempt_id as trace attributes (avoid sensitive values).
- Provide optional links to Langfuse/LangSmith trace IDs rather than duplicating LLM traces.
- Trace worker outbox and reconciliation processing.

### 18.3 Logs

Use structured logs with:

- timestamp.
- severity.
- service/process.
- tenant/project identifiers (non-sensitive).
- action_id and attempt_id.
- correlation/trace ID.
- event name and outcome.

Do not log API keys, secrets, full sensitive payloads, or payment data.

### 18.4 Health

- `/health`: process liveness.
- `/ready`: readiness of required dependencies, including database access/migration compatibility as appropriate.
- Worker heartbeat/health must be separately observable.

---

## 19. Deployment model

### 19.1 Initial release

Self-hosted Docker Compose deployment:

```text
Atlas deployment
├── Next.js web application
├── FastAPI API service
├── Python background worker
├── PostgreSQL
└── Reverse proxy / TLS termination (documented deployment option)
```

The API and worker run from the same backend codebase as separate processes. PostgreSQL can be part of the small installation or externally managed.

### 19.2 Development

- Compose development profile with PostgreSQL.
- Hot reload only where compatible with process model.
- Separate load generator.
- Local environment file ignored by Git.
- Test database isolated from developer data.

### 19.3 Production self-hosted baseline

- No source bind mounts.
- Non-root containers.
- Pinned image/runtime dependencies.
- Secrets supplied through environment/secret manager, not committed files.
- Persistent database volume or external database.
- Migration process executed deliberately before/with rollout.
- Health/readiness checks.
- Graceful shutdown.
- Resource limits and restart policies.
- Backup and tested restore instructions.
- TLS at the ingress/reverse proxy.
- Separate API and worker scaling.

### 19.4 Later deployment options

- Atlas Cloud managed service.
- Enterprise self-hosted with managed PostgreSQL.
- Private-network or hybrid deployment.
- Kubernetes deployment where customer needs justify it.

These are not MVP requirements.

---

# Part V — Repository Baseline and Migration

## 20. Existing repository facts to verify

Verified on 26 December 2026, after the foundation restructure and week 1 backend work:

- `server/` uses FastAPI, async SQLAlchemy, PostgreSQL/psycopg, Alembic, Pydantic settings, and Uvicorn, on Python 3.13 in both project metadata and Docker.
- The backend follows the section 7.3 layout. Every domain module works (week 8), and `examples/customer-support-agent` runs the end-to-end flow (week 9). Crash, concurrency, and performance suites run in CI (week 10), and so does a production installation with backup and restore (week 11).
- The M4 document/OCR pipeline works and is frozen in `server/app/legacy/documents` (ADR-0012). It includes a complete worker with claims, leases, retries, and a sweeper, and depends on Redis and SeaweedFS.
- Its claims have no fencing token: a stale worker can overwrite a newer run of the same job. Do not reuse that logic for attempts.
- Development Compose runs the API, legacy worker, PostgreSQL, Redis, SeaweedFS, and a load generator. Production Compose runs only the API.
- `/ready` returns 503 unless PostgreSQL answers a query within 2 seconds. It does not check migration state: the production image does not contain the migrations.
- Shutdown disposes the database pool and closes the legacy Redis client. Production refuses to start without an explicit `ATLAS_DATABASE_URL`.
- `client/` shows actions and decides approvals (week 7). `packages/python-sdk` registers and runs actions.
- CI is `.github/workflows/ci.yml`. There is no authentication or tenant model.

Current layout: `docs/architecture/repository-structure.md`. Confirm these facts before acting; they will go stale.

### 20.1 Existing code reuse policy

- Reuse reliable database session management, Alembic conventions, configuration patterns, idempotency experiments, tests, and performance experiments where appropriate.
- Do not repurpose generic `Job` as `Action` without explicit domain analysis.
- Do not assume a document CRUD endpoint belongs in Atlas's long-term product.
- Do not delete existing code until consumers, tests, migrations, and repository history have been reviewed.
- Preserve useful load/concurrency/MVCC experiments, but organize them and add Atlas-specific scenarios.

---

# Part VI — 12-Week MVP Roadmap

## 21. Schedule and target outcomes

Planning window: **28 December 2026 – 21 March 2027**. Reserve 22–24 March for stabilization, documentation corrections, and release packaging.

| Milestone | Weeks | Target |
|---|---:|---|
| Foundation and product design | 1–2 | Repository baseline, ADRs, domain semantics |
| Action integrity core | 3–5 | Action API, persistence, concurrency, Python SDK |
| Governance and operator experience | 6–8 | Policies, approvals, console, reconciliation |
| Functional MVP validation | 9 | End-to-end reference application |
| Reliability/security hardening | 10–11 | Fault-tested self-hosted deployment |
| Pilot and release candidate | 12 | FDI integration, MVP release |

This is an ambitious target for a small/solo engineering effort. If a critical correctness gate fails, reduce feature scope rather than skip the gate.

---

## 22. Week 1 — 28 Dec 2026 to 3 Jan 2027: repository and product foundation

### Objective

Understand the current codebase, resolve foundational inconsistencies, and document the product boundary before adding action endpoints.

### Tasks

1. Audit backend, frontend, migrations, tests, experiments, deployment, dependencies, and existing job/document flows.
2. Identify existing functionality that has consumers; do not delete blindly.
3. Resolve Python version mismatch between project metadata and container runtime. Pick one supported version and align local, Docker, lockfile, CI, and docs.
4. Separate development/test/production configuration. Ensure secrets are not committed.
5. Introduce explicit application startup/shutdown lifecycle for database engines and long-lived HTTP clients where required.
6. Establish repeatable commands for formatting/lint, typing if adopted, unit tests, integration tests, migrations, and Compose startup.
7. Confirm database migration and test behavior from a clean database.
8. Write the product definition and non-goals.
9. Create initial ADRs.

### ADRs (written; numbered from 0005 because 0001-0004 were taken)

- ADR-0005: Atlas product boundary and action-integrity positioning.
- ADR-0006: PostgreSQL as primary action store.
- ADR-0007: Customer-local execution and SDK/control-plane boundary.
- ADR-0008: Stable logical action identity vs attempt identity.
- ADR-0009: Unknown external outcome as a first-class state.
- ADR-0010: Modular Monolith architecture.
- ADR-0011: Self-hosted Docker Compose as initial deployment target.

### Deliverables

- Repository audit.
- Product requirements/non-goals.
- Domain glossary.
- Initial system/context diagram.
- ADR set.
- Corrected runtime/configuration.
- Baseline CI/test/lint commands.

### Exit gate

The existing project builds, starts, connects to PostgreSQL, runs migrations, and executes its test suite consistently from a clean environment.

---

## 23. Week 2 — 4–10 Jan 2027: domain and state-machine design

### Objective

Make action semantics precise before implementation.

### Tasks

1. Define Tenant, Project, Agent, Action, Attempt, Policy, Approval, Event, Receipt, Outbox, APIKey, ReconciliationRequest.
2. Define operation-key uniqueness scope.
3. Define deterministic input canonicalization and hashing.
4. Finalize action states and allowed transitions.
5. Define claim, lease, heartbeat, fencing, and stale-worker semantics.
6. Define outcomes: applied, definitely not applied, unknown.
7. Define what provider evidence is authoritative.
8. Design the initial relational schema and migrations.
9. Define API error codes/status semantics.
10. Write unit tests for state transitions before implementing repositories.

### Deliverables

- Domain model and glossary.
- State-machine diagram and transition table.
- ER diagram.
- API contract draft.
- Failure-mode matrix.
- Input fingerprint specification.

### Exit gate

Duplicate request, changed-input conflict, concurrency, approval expiry, process crash, and ambiguous outcome behaviors are specified precisely.

---

## 24. Week 3 — 11–17 Jan 2027: action persistence and registration API

### Objective

Implement a persistent action registry with database-enforced idempotency.

### Initial tables

- tenants.
- projects.
- agents.
- actions.
- action_events.
- api_keys (or a minimal auth table, depending on current auth baseline).

Attempts/approval/receipts/outbox can be added in later migrations.

### Initial endpoints

```text
POST   /api/v1/actions
GET    /api/v1/actions
GET    /api/v1/actions/{action_id}
GET    /api/v1/actions/{action_id}/events
GET    /api/v1/agents
```

### Tasks

- Build module domain/service/repository/schema/API layers.
- Add database constraints and indexes.
- Implement authenticated tenant/project scoping (MVP credential model).
- Implement identical replay behavior.
- Implement changed-input conflict.
- Record initial action events.
- Add PostgreSQL integration tests for concurrent creation.

### Exit gate

Concurrent duplicate submissions create one logical action; changed input under the same operation key is rejected; records survive API restart.

---

## 25. Week 4 — 18–24 Jan 2027: Python SDK

### Objective

Make Atlas usable from another application without requiring graph/framework changes.

### Tasks

- Create separately installable Python SDK package.
- Implement configuration, async HTTP client, authentication, timeouts and connection lifecycle.
- Implement action prepare/register and retrieval.
- Implement typed result/error classes.
- Raise a specific error for each state in which an action must not run.
- Define SDK/control-plane protocol and idempotency behavior.
- Implement request correlation and trace context propagation.
- Create a small example app.
- Add SDK tests with a mock transport and API contract tests.

### Exit gate

A separate Python application can install the SDK, register an action, and inspect the returned logical action ID/status.

---

## 26. Week 5 — 25–31 Jan 2027: attempts, claims, leases, recovery

### Objective

Implement concurrency-safe action claiming and execution-attempt lifecycle.

### Tasks

- Add `action_attempts` and attempt state model.
- Implement atomic claim operation.
- Create attempt ID and stable provider idempotency key.
- Implement lease expiry and heartbeat.
- Implement conditional state transitions and fencing/version checks.
- Implement outcome reporting endpoints.
- Add the SDK's `async with atlas.action(...)` execution interface (moved from week 4: it needs a claim).
- Implement conservative classification for ambiguous outcomes.
- Add late-worker result handling.
- Build fake provider capable of commit-then-timeout simulation.

### Exit gate

Two concurrent callers cannot obtain two valid claims for the same action; attempts and state survive process/worker restarts; a simulated commit-then-timeout becomes `OUTCOME_UNKNOWN`, not a blind retry.

---

## 27. Week 6 — 1–7 Feb 2027: deterministic policy and approvals

### Objective

Add action authorization and action-bound human approval.

### Tasks

- Add policies and immutable policy versions.
- Implement a small typed deterministic policy evaluator.
- Support allow, deny, require-approval.
- Add approval records.
- Bind approval to action/input hash/resource/policy version.
- Add expiry and one-time decision semantics.
- Recheck current policy/authorization before claim.
- Add a minimal role model: who may decide approvals.
- Add API routes and unit/integration tests.

### Exit gate

Denied actions never call handlers; changed action inputs invalidate prior approval; expired approval cannot authorize execution; only authorized reviewers can decide.

---

## 28. Week 7 — 8–14 Feb 2027: web console foundation

### Objective

Build the operator/developer experience around real persisted domain data.

### Tasks

- Build typed frontend API client.
- Implement authentication/session handling appropriate to MVP.
- Build overview cards from real API data.
- Build action list with pagination/filters.
- Build action detail and event timeline.
- Build approval inbox and decision view.
- Add loading, empty, error, and unauthorized states.
- Add UI authorization checks in addition to backend enforcement.

### Exit gate

An authorized user can inspect an action and complete an approval decision through the web interface.

---

## 29. Week 8 — 15–21 Feb 2027: exception management and reconciliation

### Objective

Make ambiguous external outcomes operationally manageable.

### Tasks

- Add receipts and reconciliation request records.
- Add manual evidence-backed resolution.
- Add reconciliation queue UI.
- Add provider-adapter interface.
- Implement fake provider adapter with lookup semantics.
- Add outbox table and polling worker.
- Persist domain state, event, and outbox record in one transaction.
- Implement delivery attempts/backoff/deduplication.
- Add aging/failed reconciliation visibility.

### Exit gate

An unknown outcome remains visible, can be reconciled through a fake provider or manually resolved with reason/evidence, and the audit timeline is complete.

---

## 30. Week 9 — 22–28 Feb 2027: end-to-end MVP

### Objective

Integrate SDK, backend, worker, provider simulator, and web UI.

### Reference application

Create `examples/customer-support-agent/` with:

- A simple agent or deterministic simulated agent.
- A protected refund tool.
- A fake payment provider.
- Configurable approval policy.
- Timeout/commit-then-timeout modes.
- A runnable setup guide.

### End-to-end flow

1. User requests a refund.
2. Agent proposes a refund action.
3. SDK registers action.
4. Policy requires approval.
5. Operator approves through console.
6. SDK claims action.
7. Customer handler executes refund locally.
8. Provider commits but response times out.
9. Atlas records unknown outcome.
10. Reconciliation finds provider receipt.
11. Atlas marks the action succeeded with evidence.
12. Console shows full history.

### Exit gate

A clean Docker Compose environment can run the complete example. All critical scenarios have automated tests.

---

## 31. Week 10 — 1–7 Mar 2027: reliability and performance

### Objective

Test Atlas as a distributed system.

### Test suites

```text
server/tests/
  unit/
  integration/
  concurrency/
  fault_injection/
  performance/
```

### Concurrency scenarios

- 10/50/100 simultaneous identical action registrations.
- Concurrent attempts to claim the same action.
- Multiple outbox consumers.
- Concurrent approval decisions.
- Lease expiry racing with finalization.
- Late result from stale worker.

### Fault-injection scenarios

- API killed after action creation.
- Worker killed after claim.
- Customer process killed after provider commit.
- Provider response lost after commit.
- Atlas unavailable after external operation.
- Database unavailable before claim.
- Duplicate outbox publication.
- Stale worker tries to finalize after new claim.
- Approval expires before claim.
- Policy changes while action is awaiting approval.

### Performance scenarios

Measure registration, claim, completion reporting, policy evaluation, outbox throughput, DB pool wait/usage, lock wait, API p50/p95/p99, worker recovery.

Initial targets (benchmarks to establish on documented hardware):

- Action API p95 under 150 ms for control-plane operations in the reference environment.
- SDK overhead p95 under 100 ms for a local-region control-plane interaction, excluding business handler latency.
- Zero duplicate logical action creation.
- Zero concurrent valid claims for one action under the MVP single-attempt model.
- Zero unknown actions automatically retried without a safe reconciliation/authorization path.
- Zero lost committed action/outbox records in tested failure scenarios.
- Zero cross-tenant reads/writes in security tests.

These are targets, not measured promises. Document environment and load profile.

### Exit gate

Critical concurrency and failure scenarios are reproducible and pass automatically.

---

## 32. Week 11 — 8–14 Mar 2027: security and production packaging

### Security tasks

- Hash API keys and support revocation/rotation.
- Enforce tenant/project scope on all queries.
- Complete the Developer, Operator, Administrator roles started in week 6.
- Enforce operator permissions on decisions and manual resolutions.
- Redact sensitive inputs and logs.
- Add request size/rate limits.
- Review CORS, cookies, session management and CSRF posture as applicable.
- Scan dependencies and container images.
- Document threat model and limitations.

### Production packaging

- Align pinned Python runtime and dependencies.
- Add production web, API, worker, and database/external DB configurations.
- Use non-root containers.
- Remove dev bind mounts.
- Add real readiness/liveness checks.
- Add graceful shutdown.
- Add migration procedure.
- Add backups and restore test.
- Add resource limits and restart policies.
- Document TLS and secrets configuration.
- Add structured logs, metrics, traces and alerts.

### Exit gate

A clean environment can deploy, migrate, operate, back up, restore, and upgrade Atlas using written instructions.

---

## 33. Week 12 — 15–21 Mar 2027: FDI pilot and release candidate

### Objective

Use FDI as the first integration customer for one meaningful business mutation. Do not migrate FDI's OCR, ETL, RAG, or agent runtime into Atlas.

### Pilot use case

Analyst-approved correction of an extracted financial field.

1. FDI has a source-backed extracted financial value.
2. Analyst/agent proposes a correction.
3. FDI calls Atlas to register `financial_field.update`.
4. Atlas evaluates policy and requests approval.
5. Operator approves exact field/value/source context.
6. FDI performs local database mutation.
7. FDI writes `processed_actions(action_id, result_hash)` and an outbox event in the same local transaction as the update.
8. FDI outbox publishes the completion event.
9. Atlas stores receipt and marks success.
10. Console shows the complete action history.

### Status, 27 December 2026

`examples/financial-correction/` implements this flow in Atlas's repository. It differs in one way: instead of a second outbox, the SDK's lookup reads `processed_actions`. The same transaction protects both, and there is one mechanism less to run. FDI's own integration follows the same pattern and was merged in its pull request 172, off by default. Its outbox relay runs the approved corrections and the lookups. See [MVP acceptance](mvp-acceptance.md).

### Required failure test

FDI commits the financial update but crashes before reporting to Atlas. On restart, FDI's outbox publishes the same event; Atlas deduplicates it and reconciles the action without repeating the business mutation.

### Release tasks

- Fix high/critical defects.
- Complete developer quickstart.
- Complete self-hosted deployment docs.
- Complete SDK API reference.
- Document state machine and failure semantics.
- Document security/privacy limitations.
- Add example screenshots/demo.
- Tag release candidate and MVP.

### Exit gate

The FDI pilot passes the action lifecycle and crash-recovery scenarios. The product can be installed and used by an engineer who did not write the core implementation.

---

## 34. Stabilization — 22–24 Mar 2027

Do not schedule new product features here. Use this time for:

- Release regression.
- Documentation correction.
- Version pinning.
- Migration/restore verification.
- Docker Compose clean-install test.
- SDK packaging verification.
- Security review of known critical paths.
- Final benchmark report.
- Release notes and known limitations.

---

# Part VII — Testing and Acceptance

## 35. MVP acceptance matrix

| Scenario | Expected result |
|---|---|
| First action request | One action is created |
| Same operation key + same canonical input | Existing action is returned |
| Same key + changed input | Conflict; no handler execution |
| Concurrent claims | Only one valid claim |
| Policy denial | Handler is never invoked |
| Approval required | Handler remains blocked until authorized |
| Approval input changes | Old approval cannot authorize changed intent |
| Approval expires | Claim is rejected |
| Provider commits then times out | State becomes `OUTCOME_UNKNOWN` |
| Provider confirms applied | Receipt recorded; state becomes `SUCCEEDED` |
| Provider confirms absence | State becomes `NOT_APPLIED`; fresh authorization required before retry |
| Provider cannot establish result | Action remains unresolved/manual review |
| Worker restart | Action/event/outbox history survives |
| Duplicate event delivery | Consumer deduplicates |
| Stale worker finalization | Cannot overwrite current action state |
| Unauthorized tenant query | Denied; no data leakage |
| Manual resolution | Requires authorized operator, reason, and evidence |
| Customer process restart | Customer outbox/processed-action record supports recovery |

## 36. Testing strategy

### Unit tests

- State transition validity.
- Policy evaluation.
- Input canonicalization/fingerprint.
- Authorization decisions.
- Result/error classification.
- SDK outcome classes.

### Integration tests

- Real PostgreSQL migrations and repositories.
- API authentication and scoping.
- Unique constraints and transaction rollback.
- Approval lifecycle.
- Action/attempt persistence.
- Outbox persistence/delivery.

### Concurrency tests

- Concurrent identical creation.
- Concurrent claim.
- Outbox worker competition.
- Approval race.
- Lease/finalization race.

### Fault injection

- Process kill at controlled boundaries.
- Provider commit and lost response.
- Network partition.
- Database disconnect.
- Duplicate delivery.
- Worker pause/resume and stale completion.

### End-to-end tests

- SDK + API + PostgreSQL + worker + fake provider + console/API.
- Reference customer-support refund scenario.
- FDI financial-field correction scenario.

Use deterministic barriers, test hooks, and controlled provider behavior. Avoid flaky random timing as the only way to reproduce a race.

---

## 37. Success metrics

North-star metric:

**Percentage of consequential agent actions that reach an evidence-backed terminal state.**

Supporting metrics:

- Verified outcome coverage.
- Duplicate external effect rate (measured in the reference provider/pilot).
- Unknown outcome rate.
- Time to resolve unknown outcomes.
- Human intervention rate.
- Approval-to-execution time.
- SDK integration time.
- Added SDK/control-plane latency.
- Outbox oldest-event age and delivery failure rate.
- Action claim conflicts and stale-worker events.

Do not optimize for “all actions completed” by automatically marking unknown results as successful. Evidence quality is part of the product.

---

# Part VIII — Post-MVP Production and Enterprise Roadmap

## 38. Production hardening after the first 12 weeks (next 8–12 weeks)

The March release is an MVP/production-pilot candidate, not automatically enterprise GA.

### Reliability

- Multiple API replicas.
- Independently scalable workers.
- Managed PostgreSQL option.
- Point-in-time recovery and restore drills.
- Better reconciliation adapters.
- Worker shutdown/recovery hardening.
- Operational runbooks.
- SLO definitions based on measured pilot data.

### Security

- OIDC/SSO.
- More granular RBAC.
- Organization/project administration.
- Stronger API key scopes and lifecycle.
- Audit export/retention controls.
- Threat modeling and external security review.

### Integration

- LangGraph adapter stabilization.
- Optional generic LangChain adapter.
- OpenTelemetry correlation.
- Langfuse/LangSmith trace linking.
- Webhooks and event subscriptions.
- Provider-specific reconciliation adapters selected from real customer demand.

### Deployment

- Externally managed PostgreSQL.
- Hardened self-hosted Compose release.
- Optional Kubernetes manifests only when justified.
- Upgrade/rollback procedures.
- Cloud hosting exploration after self-hosted adoption signals.

### Enterprise readiness

- Tenant isolation validation.
- SSO and role mapping.
- Retention/export policies.
- Audit controls.
- Availability and recovery commitments based on actual testing.
- Support/upgrade policy.
- Compliance assessment only after controls and evidence exist.

---

# Part IX — FDI Relationship

## 39. FDI is the first integration customer, not an Atlas module

FDI (Financial Document Intelligence) remains a separate AI application/product.

FDI owns:

- PDF ingestion and immutable document storage.
- OCR and layout processing.
- Document AST/normalization.
- Financial field extraction.
- Validation and provenance.
- Knowledge graph and vector retrieval.
- Financial analyst agent and harness.
- Planning, tool selection, and financial analysis.
- FDI business database and domain workflows.

Atlas owns:

- Action identity for selected consequential operations.
- Policy evaluation and approval record.
- Attempt and execution claim metadata.
- Action event journal.
- Outcome/receipt state.
- Reconciliation workflow.
- Atlas operator console.

FDI must not send every OCR/ETL stage through Atlas. Atlas is used for consequential business actions such as approved financial-field mutation, publishing a report, or triggering a workflow with external effects.

### 39.1 FDI integration rule

If FDI performs a local database mutation and then reports it to Atlas, FDI should use its own idempotency/processed-action table and transactional outbox. The FDI database transaction and Atlas database transaction are not one ACID transaction.

The integration must tolerate duplicate event delivery and process restart.

---

# Part X — Explicit Non-Goals and Risk Register

## 40. MVP non-goals

Do not build during the initial 12 weeks unless a documented product requirement changes:

- General-purpose agent builder or visual workflow designer.
- RAG/vector database/document processing.
- LLM hosting or inference scheduler.
- Full model gateway or token budget system.
- Replacement for LangGraph, Temporal, Restate, DBOS, or Inngest.
- Full generic distributed worker orchestration engine.
- Universal API proxy.
- Full enterprise IAM/secrets manager.
- Complex arbitrary policy DSL or user-executed policy code.
- Multi-region active-active architecture.
- Kubernetes-first deployment.
- Multiple language SDKs.
- Autonomous AI approval or autonomous manual resolution.

## 41. Main risks and mitigations

| Risk | Why it matters | Mitigation |
|---|---|---|
| Atlas becomes another workflow engine | Direct competition with mature products | Keep scope to business action integrity; integrate with workflow engines |
| SDK adds too much latency/dependency | Developers may bypass it | Measure overhead; keep protocol small; define availability behavior |
| False exactly-once claims | External systems cannot share arbitrary ACID transaction | Use idempotency, receipts, unknown state, reconciliation; document limits |
| Atlas outage blocks customer workflows | Control plane is in execution path | High-risk fail-closed semantics, redundancy later, small synchronous surface |
| Stale worker performs late external call | Lease cannot cancel remote request | Stable provider key, fencing for Atlas state, reconciliation, handler contract |
| Approval is replayed against changed inputs | Unsafe authorization | Bind to input hash/resource/policy version and reauthorize at claim |
| Sensitive data leakage | Customer payloads may include financial/PII data | Minimize, redact, retention settings, no secrets by default |
| Excessive scope | Solo/small-team delivery risk | Strict MVP non-goals and milestone exit gates |
| Enterprise readiness overstated | Security/availability obligations are substantial | Call March release an MVP/pilot candidate, not enterprise GA |
| Weak customer demand | Research issue reports do not prove purchase intent | Conduct interviews and pilots; measure workaround and adoption costs |

---

# Part XI — Working with Claude Code

## 42. Claude Code implementation contract

Claude Code should treat this document as product and architecture context. It must still inspect source files and current tests before implementing.

### 42.1 Before each implementation task

1. Read `CLAUDE.md` and this blueprint.
2. Inspect the relevant module, tests, migrations, and callers.
3. Run or identify the baseline test command.
4. State the intended change and affected boundaries.
5. Identify invariants and failure modes affected.
6. Propose an ADR/spec update if the task changes a material design decision.

### 42.2 During implementation

- Make the smallest coherent change.
- Follow the Modular Monolith boundaries.
- Keep route handlers thin.
- Put business rules in domain/application services.
- Keep repositories focused on persistence and free of transaction commits.
- Use explicit transaction boundaries.
- Use database constraints for uniqueness/concurrency invariants, not only Python pre-checks.
- Use typed schemas and explicit error semantics.
- Do not hold DB transactions open across network calls or business handlers.
- Add migration, tests, and documentation with behavior changes.
- Keep secrets out of source, tests, fixtures, logs, and example configs.
- Use real PostgreSQL for tests involving PostgreSQL locking, unique constraints, JSONB, and concurrency.
- Do not introduce new infrastructure dependencies without a stated reason.

### 42.3 Before completing a task

Report:

- What changed.
- Which files/modules changed.
- Which invariants are protected.
- Tests and commands run.
- Migration/deployment implications.
- Known gaps and assumptions.

Never say a test passed unless it was run and passed. Never describe a feature as implemented if only its interface or mock exists.

### 42.4 Do not do these things

- Do not convert Atlas to microservices.
- Do not create a generic workflow engine.
- Do not add Kafka/Kubernetes by default.
- Do not rename/remove existing models or endpoints without dependency audit and migration strategy.
- Do not silently redesign public SDK/API contracts.
- Do not let LLM output authorize actions.
- Do not auto-retry `OUTCOME_UNKNOWN` as though it were `FAILED`.
- Do not store customer provider secrets in Atlas by default.
- Do not treat a log line or agent message as an authoritative receipt.
- Do not bypass tenant scoping in internal routes.
- Do not introduce hidden background tasks inside API process lifespan when they need reliable worker execution.

---

# Part XII — Research Basis and Open Questions

## 43. Research signals informing the product

The product direction was informed by a research phase that examined production-agent studies, framework issue trackers, practitioner discussions, and enterprise research.

Recurring technical failure classes included:

- A long-running tool call being redispatched while an earlier execution may still be active.
- A remote write committing before a client timeout, followed by a retry that can duplicate the side effect.
- Parent/child task deduplication and checkpoint concurrency concerns.
- Human interrupt/resume paths that can re-run node code or side effects.
- Need for deterministic pre-execution tool policy boundaries.
- Production evaluation suites missing changes in execution behavior, tool use, latency, or cost.
- Need for explicit authorization, least-privilege tool access, and action audit evidence.
- Need to distinguish the agent's claim from the external business outcome.

These signals justify investigating the product category. Individual GitHub issues and Reddit posts are examples or leads, not measures of prevalence. Vendor and commissioned surveys have potential sampling and commercial bias. Customer interviews and pilots remain necessary.

### 43.1 Useful technical references

- LangGraph issue: long tool calls re-executed from checkpoint — https://github.com/langchain-ai/langgraph/issues/7417
- LangGraph issue: resume after tool error can repeat completed side effect — https://github.com/langchain-ai/langgraph/issues/9185
- LangGraph issue: child task deduplication on parent retry — https://github.com/langchain-ai/langgraph/issues/8393
- LangGraph issue: durable execution bug tracker — https://github.com/langchain-ai/langgraph/issues/9655
- LangGraph repository issues — https://github.com/langchain-ai/langgraph/issues
- Langfuse repository issues — https://github.com/langfuse/langfuse/issues
- Temporal repository issues — https://github.com/temporalio/temporal/issues
- Temporal documentation — https://docs.temporal.io/
- Restate documentation — https://docs.restate.dev/
- DBOS documentation — https://docs.dbos.dev/
- OpenTelemetry documentation — https://opentelemetry.io/docs/
- OWASP GenAI / Agentic Applications — https://genai.owasp.org/

Recheck current framework versions and issue statuses before relying on an issue as evidence of an unresolved defect.

## 44. Open product questions

Do not prematurely decide these without evidence:

- Should Atlas support only write-capable actions initially, or also consequential read/export operations?
- Should action registration be synchronous with policy decision, or can some low-risk policy checks be local/cached?
- Which provider adapters are most valuable for the first users?
- Is a customer-local Atlas agent/sidecar needed for private networking or low-latency control?
- Which approval workflows need assignment, escalation, delegation, or timeout in the first release?
- How should Atlas integrate with Temporal/Restate/DBOS execution contexts?
- What is the smallest useful integration contract that developers will retain?
- Which exact customer segment has enough incidents and engineering spend to adopt a separate action-control platform?

---

# 45. Final product definition

**Atlas is an open-source, self-hostable action integrity platform for AI agents.**

It combines:

- A Python SDK and framework integrations for developers.
- A Modular Monolith control plane for action lifecycle, policy, approval, attempts, receipts, events, and reconciliation.
- A PostgreSQL action journal and outbox.
- A background worker for reliable delivery and recovery operations.
- A Next.js web console for engineering and operations users.

The initial use case is safe management of consequential, side-effecting actions initiated by existing AI applications.

The first 12 weeks target a functional MVP, tested against duplicate requests, concurrency, worker crashes, provider commit-then-timeout, approval changes, unknown outcomes, and tenant isolation. FDI will be the first reference integration for an approved financial-field mutation.

The central promise is not that Atlas can make every distributed side effect exactly once. Its promise is that it gives teams a disciplined way to identify, authorize, track, reconcile, and prove the lifecycle of consequential agent actions—with uncertainty represented honestly.
