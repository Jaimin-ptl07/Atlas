import type { ActionState, Lookup } from "@/lib/types";

import { Time } from "./time";

/** Where the search for the outcome stands, in a sentence or two. */
export function LookupStatus({ state, lookup }: { state: ActionState; lookup: Lookup | null }) {
  if (state === "RECONCILING") return <>The application is asking the provider now.</>;
  if (state === "MANUAL_REVIEW" || !lookup) return <>No more lookups are planned.</>;
  const last = lookup.last_reason && `Last lookup: ${lookup.last_reason} `;
  if (lookup.overdue) {
    return (
      <>
        {last}
        <strong className="text-stop">
          No application is running lookups for this action. Resolve it by hand, or check the
          application.
        </strong>
      </>
    );
  }
  return (
    <>
      {last}
      {lookup.next_lookup_at && (
        <>
          Next lookup: <Time at={lookup.next_lookup_at} />.
        </>
      )}
    </>
  );
}
