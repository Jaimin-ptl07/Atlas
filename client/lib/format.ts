import type { ActionEvent, Directory, Json } from "./types";

const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["day", 86_400],
  ["hour", 3_600],
  ["minute", 60],
];

export function relativeTime(iso: string, now = Date.now()): string {
  const seconds = Math.round((Date.parse(iso) - now) / 1000);
  const format = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
  for (const [unit, size] of UNITS) {
    if (Math.abs(seconds) >= size) return format.format(Math.trunc(seconds / size), unit);
  }
  return seconds > 0 ? "in less than a minute" : "just now";
}

export function utcTime(iso: string): string {
  const format = new Intl.DateTimeFormat("en-GB", {
    dateStyle: "medium",
    timeStyle: "medium",
    timeZone: "UTC",
  });
  return `${format.format(new Date(iso))} UTC`;
}

const EVENTS: Record<string, string> = {
  "action.requested": "Requested",
  "policy.allowed": "Policy allowed it",
  "policy.denied": "Policy denied it",
  "approval.requested": "Policy asked for approval",
  "approval.approved": "Approved",
  "approval.rejected": "Rejected",
  "attempt.claimed": "Attempt started",
  "attempt.reported": "Outcome reported",
  "attempt.reported_late": "Outcome reported after the attempt expired",
  "attempt.lease_expired": "The agent stopped responding",
  "action.review_required": "Needs review",
  "reconciliation.requested": "Asked for a lookup",
  "reconciliation.lookup_started": "Lookup started",
  "reconciliation.inconclusive": "Lookup settled nothing",
  "reconciliation.exhausted": "Lookups gave up",
  "reconciliation.review_started": "Review started",
  "reconciliation.resolved": "Outcome settled",
};

export function eventTitle(event: ActionEvent): string {
  return EVENTS[event.type] ?? event.type;
}

/** Who did it, by name if the project still knows them. */
export function actorName(actor: ActionEvent["actor"], directory: Directory): string {
  if (actor.type === "system") return "Atlas";
  const names = new Map<string, string>([
    ...directory.agents.map((item) => [item.id, item.name] as const),
    ...directory.applications.map((item) => [item.id, item.name] as const),
    ...directory.members.map((item) => [item.user_id, item.email] as const),
  ]);
  return names.get(actor.id) ?? `Unknown ${actor.type}`;
}

export interface Row {
  path: string;
  value: string;
  hidden: boolean;
}

/** Flatten an input to one row per value, so that nothing is easy to overlook. */
export function inputRows(value: Json, path = ""): Row[] {
  if (value !== null && typeof value === "object") {
    const entries = Object.entries(value);
    if (!Array.isArray(value) && entries.length === 1 && value["$atlas"] === "redacted") {
      return [{ path, value: "Hidden by the application", hidden: true }];
    }
    if (entries.length > 0) {
      return entries.flatMap(([key, item]) => inputRows(item, path ? `${path}.${key}` : key));
    }
  }
  return [{ path, value: JSON.stringify(value), hidden: false }];
}
