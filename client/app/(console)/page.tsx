import type { Metadata } from "next";
import Link from "next/link";

import { ActionTable } from "@/components/action-table";
import { AutoRefresh } from "@/components/auto-refresh";
import { StateBadge } from "@/components/state-badge";
import { Time } from "@/components/time";
import { getDirectory, read } from "@/lib/api";
import { STATE_GROUPS } from "@/lib/states";
import type { ActionSummary, Overview, Page } from "@/lib/types";

export const metadata: Metadata = { title: "Overview" };

function headline(overview: Overview): string {
  const count = (state: string) =>
    overview.states.find((item) => item.state === state)?.count ?? 0;
  const unsettled = count("OUTCOME_UNKNOWN") + count("RECONCILING") + count("MANUAL_REVIEW");
  const parts = [];
  if (overview.pending_approvals > 0) {
    parts.push(
      overview.pending_approvals === 1
        ? "1 approval is waiting"
        : `${overview.pending_approvals} approvals are waiting`,
    );
  }
  if (unsettled > 0) {
    parts.push(unsettled === 1 ? "1 outcome is unsettled" : `${unsettled} outcomes are unsettled`);
  }
  return parts.join(", and ") || "Nothing needs a person right now";
}

export default async function OverviewPage() {
  const [overview, recent, directory] = await Promise.all([
    read<Overview>("/overview"),
    read<Page<ActionSummary>>("/actions?limit=8"),
    getDirectory(),
  ]);
  const byState = new Map(overview.states.map((item) => [item.state, item]));
  return (
    <div className="space-y-10">
      <AutoRefresh />
      <h1>{headline(overview)}</h1>
      <div className="grid gap-x-10 gap-y-8 md:grid-cols-3">
        {STATE_GROUPS.map((group) => (
          <section key={group.title}>
            <h2>{group.title}</h2>
            <ul className="mt-2 divide-y divide-rule border-y border-rule">
              {group.states.map((state) => {
                const item = byState.get(state);
                return (
                  <li key={state} className="flex min-h-14 items-center gap-3 py-2">
                    <span
                      className={`w-12 text-2xl font-bold tabular-nums ${item ? "" : "text-quiet"}`}
                    >
                      {item?.count ?? 0}
                    </span>
                    {item ? (
                      <Link href={`/actions?state=${state}`} className="hover:underline">
                        <StateBadge state={state} />
                      </Link>
                    ) : (
                      <span className="opacity-60">
                        <StateBadge state={state} />
                      </span>
                    )}
                    {item && group.title === "Needs a person" && (
                      <span className="ml-auto text-right text-sm text-quiet">
                        oldest <Time at={item.oldest_change_at} />
                      </span>
                    )}
                  </li>
                );
              })}
            </ul>
          </section>
        ))}
      </div>
      <section className="space-y-3">
        <h2>Latest actions</h2>
        {recent.items.length > 0 ? (
          <ActionTable items={recent.items} directory={directory} />
        ) : (
          <p className="max-w-prose text-quiet">
            No agent has sent an action to this project yet. Run <code>examples/run_action.py</code>{" "}
            with one of its API keys to see the first one.
          </p>
        )}
      </section>
    </div>
  );
}
