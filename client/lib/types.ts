/** The parts of the Atlas API that the console uses. See docs/api/action-api.md. */

export type Role = "developer" | "operator" | "administrator";

export type ActionState =
  | "REQUESTED"
  | "DENIED"
  | "AWAITING_APPROVAL"
  | "REJECTED"
  | "AUTHORIZED"
  | "EXECUTING"
  | "SUCCEEDED"
  | "FAILED"
  | "OUTCOME_UNKNOWN"
  | "RECONCILING"
  | "NOT_APPLIED"
  | "MANUAL_REVIEW";

export type Json = string | number | boolean | null | Json[] | { [key: string]: Json };

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

export interface Membership {
  project_id: string;
  project_name: string;
  role: Role;
}

export interface Me {
  user_id: string;
  email: string;
  projects: Membership[];
}

export interface Directory {
  id: string;
  name: string;
  agents: { id: string; name: string }[];
  applications: { id: string; name: string }[];
  members: { user_id: string; email: string; role: Role }[];
}

export interface Overview {
  states: { state: ActionState; count: number; oldest_change_at: string }[];
  pending_approvals: number;
}

export interface ActionSummary {
  id: string;
  name: string;
  operation_key: string;
  agent_id: string;
  resource: { type: string; id: string };
  input_fingerprint: string;
  state: ActionState;
  state_reason: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface ActionDetail extends ActionSummary {
  input: { [key: string]: Json } | null;
}

export interface ActionEvent {
  sequence: number;
  type: string;
  from_state: ActionState | null;
  to_state: ActionState | null;
  actor: { type: string; id: string };
  data: { [key: string]: Json };
  created_at: string;
}

export interface Attempt {
  id: string;
  number: number;
  status: string;
  claimed_at: string;
  lease_expires_at: string;
  reported_at: string | null;
  outcome: "applied" | "not_applied" | "unknown" | null;
  provider_reference: string | null;
  retriable: boolean | null;
  reason: string | null;
}

export type ApprovalStatus =
  | "PENDING"
  | "APPROVED"
  | "REJECTED"
  | "CONSUMED"
  | "SUPERSEDED"
  | "EXPIRED";

export interface Approval {
  id: string;
  status: ApprovalStatus;
  policy_version_id: string;
  policy_reason: string;
  requested_at: string;
  expires_at: string;
  decided_at: string | null;
  decided_by: string | null;
  decision_reason: string | null;
  action: ActionDetail;
}

export interface Lookup {
  status: "PENDING" | "RUNNING" | "RESOLVED" | "EXHAUSTED";
  unknown_since: string;
  lookups: number;
  next_lookup_at: string | null;
  overdue: boolean;
  last_result: "found" | "not_found" | "failed" | null;
  last_reason: string | null;
}

export interface UnsettledAction {
  action: ActionSummary;
  lookup: Lookup | null;
}

export interface Receipt {
  id: string;
  source: "report" | "lookup" | "operator";
  effect: "applied" | "not_applied";
  provider_reference: string | null;
  detail: string | null;
  recorded_by: string | null;
  created_at: string;
}

export interface Delivery {
  id: string;
  action_id: string;
  event_type: string;
  tries: number;
  last_error: string | null;
  created_at: string;
}
