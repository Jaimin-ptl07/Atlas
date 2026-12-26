# Data model

```mermaid
erDiagram
    tenants ||--o{ projects : owns
    projects ||--o{ agents : registers
    projects ||--o{ api_keys : issues
    projects ||--o{ policies : defines
    policies ||--|{ policy_versions : has
    agents ||--o{ actions : initiates
    actions ||--|{ action_events : records
    actions ||--o{ action_attempts : "is tried by"
    actions ||--o{ approvals : needs
    policy_versions ||--o{ approvals : requires
    actions ||--o{ receipts : "is evidenced by"
    action_attempts |o--o{ receipts : reports
    actions ||--o{ reconciliation_requests : "is resolved by"
    action_events ||--o{ outbox_events : announces
```

| Table | Owner | State |
|---|---|---|
| `tenants`, `projects`, `agents` | `shared/auth` | Migrated |
| `actions` | `modules/actions` | Migrated |
| `action_events` | `modules/audit` | Migrated |
| `api_keys` | `shared/auth` | Week 3 |
| `action_attempts` | `modules/attempts` | Week 5 |
| `policies`, `policy_versions` | `modules/policies` | Week 6 |
| `approvals` | `modules/approvals` | Week 6 |
| `receipts`, `reconciliation_requests` | `modules/reconciliation` | Week 8 |
| `outbox_events` | `modules/notifications` | Week 8 |

Tables that are not migrated are a sketch. Settle their columns with their first use.

## What PostgreSQL enforces

| Rule | Constraint |
|---|---|
| One action per tenant, project, and operation key | `uq_actions_operation_key` |
| A row cannot reference another tenant's parent | Foreign keys include `tenant_id` and `project_id` |
| Only defined states | `ck_actions_state` |
| Events of an action have one order | `uq_action_events_sequence` |

Planned for week 5: unique `(action_id, attempt_number)`, unique
`(action_id, claim_request_id)`, and a partial unique index that allows one active
attempt per action.

Legal transitions and insert-only events are enforced by the application, not the
database. `shared/auth` holds the ownership tables because every module needs them.
