# Data model

```mermaid
erDiagram
    tenants ||--o{ projects : owns
    projects ||--o{ agents : registers
    projects ||--o{ api_keys : issues
    tenants ||--o{ users : employs
    projects ||--o{ project_members : "grants roles to"
    users ||--o{ project_members : has
    users ||--o{ user_sessions : "signs in with"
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
    action_events ||--o{ outbox_events : "is announced by"
    projects ||--o{ webhooks : notifies
    webhooks ||--o{ outbox_events : receives
```

| Table | Owner | State |
|---|---|---|
| `tenants`, `projects`, `agents`, `api_keys`, `users`, `project_members`, `user_sessions` | `shared/auth` | Migrated |
| `actions` | `modules/actions` | Migrated |
| `action_events` | `modules/audit` | Migrated |
| `action_attempts` | `modules/attempts` | Migrated |
| `policies`, `policy_versions` | `modules/policies` | Migrated |
| `approvals` | `modules/approvals` | Migrated |
| `receipts`, `reconciliation_requests` | `modules/reconciliation` | Migrated |
| `webhooks`, `outbox_events` | `modules/notifications` | Migrated |

## What PostgreSQL enforces

| Rule | Constraint |
|---|---|
| One action per tenant, project, and operation key | `uq_actions_operation_key` |
| A row cannot reference another tenant's parent | Foreign keys include `tenant_id` and `project_id` |
| Only defined states | `ck_actions_state` |
| Events of an action have one order | `uq_action_events_sequence` |
| One open approval per action | `uq_approvals_open` |
| One open reconciliation request per action | `uq_reconciliation_requests_open` |
| One delivery per event and webhook | `uq_outbox_events_event` |
| One policy per action name | `uq_policies_action_name` |
| One active attempt per action | `uq_action_attempts_active` |
| One attempt per claim request, one number per attempt | `uq_action_attempts_claim_request`, `uq_action_attempts_number` |

Legal transitions, insert-only events, and immutable policy versions and receipts are enforced by the application, not the
database. `shared/auth` holds the ownership tables because every module needs them.
