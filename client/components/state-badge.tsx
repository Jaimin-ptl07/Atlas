import { STATES, type Signal } from "@/lib/states";
import type { ActionState } from "@/lib/types";

const STYLES: Record<Signal, string> = {
  clear: "border-clear text-clear",
  hold: "border-hold text-hold",
  stop: "border-stop text-stop",
  // Dotted, so that unknown differs from failed without relying on colour.
  unknown: "border-dotted border-2 border-unknown text-unknown",
  ahead: "border-quiet text-quiet",
};

export function StateBadge({ state }: { state: ActionState }) {
  const { label, signal } = STATES[state];
  return (
    <span
      className={`inline-block rounded border px-2 pt-0.5 text-sm font-semibold whitespace-nowrap ${STYLES[signal]}`}
    >
      {label}
    </span>
  );
}
