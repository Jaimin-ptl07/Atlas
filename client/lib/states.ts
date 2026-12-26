import type { ActionState, Overview } from "./types";

export type Signal = "clear" | "hold" | "stop" | "unknown" | "ahead";

interface StateInfo {
  label: string;
  signal: Signal;
  /** What it means and what may safely happen next. */
  next: string;
}

export const STATES: Record<ActionState, StateInfo> = {
  REQUESTED: {
    label: "Requested",
    signal: "ahead",
    next: "No policy has decided on this action yet.",
  },
  AWAITING_APPROVAL: {
    label: "Awaiting approval",
    signal: "hold",
    next: "It cannot run until an operator approves it.",
  },
  AUTHORIZED: {
    label: "Authorized",
    signal: "clear",
    next: "The agent may run it. Policy is checked again when it starts.",
  },
  EXECUTING: {
    label: "Running",
    signal: "hold",
    next: "An agent is running it now. If the agent stops responding, the outcome becomes unknown.",
  },
  OUTCOME_UNKNOWN: {
    label: "Outcome unknown",
    signal: "unknown",
    next: "It may or may not have happened. Check with the provider. It cannot run again until someone knows.",
  },
  RECONCILING: {
    label: "Checking outcome",
    signal: "unknown",
    next: "Atlas is asking the provider whether it happened.",
  },
  MANUAL_REVIEW: {
    label: "Needs review",
    signal: "unknown",
    next: "The evidence is contradictory or incomplete. A person has to decide what happened.",
  },
  NOT_APPLIED: {
    label: "Not applied",
    signal: "hold",
    next: "It did not happen. The agent may ask to run it again, which needs a new decision.",
  },
  SUCCEEDED: {
    label: "Succeeded",
    signal: "clear",
    next: "It happened, and it cannot run again.",
  },
  FAILED: {
    label: "Failed",
    signal: "stop",
    next: "It did not happen and cannot run again.",
  },
  DENIED: {
    label: "Denied by policy",
    signal: "stop",
    next: "It did not run and cannot run.",
  },
  REJECTED: {
    label: "Rejected",
    signal: "stop",
    next: "An operator rejected it. It cannot run.",
  },
};

export const STATE_GROUPS: { title: string; states: ActionState[] }[] = [
  {
    title: "Needs a person",
    states: ["AWAITING_APPROVAL", "OUTCOME_UNKNOWN", "RECONCILING", "MANUAL_REVIEW"],
  },
  { title: "In progress", states: ["REQUESTED", "AUTHORIZED", "EXECUTING", "NOT_APPLIED"] },
  { title: "Finished", states: ["SUCCEEDED", "FAILED", "DENIED", "REJECTED"] },
];

export const UNSETTLED: ActionState[] = ["OUTCOME_UNKNOWN", "RECONCILING", "MANUAL_REVIEW"];

export function unsettled(overview: Overview): number {
  return overview.states
    .filter((item) => UNSETTLED.includes(item.state))
    .reduce((sum, item) => sum + item.count, 0);
}
