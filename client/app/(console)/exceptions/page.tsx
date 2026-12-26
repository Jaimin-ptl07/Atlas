import type { Metadata } from "next";
import Link from "next/link";

import { ActionButton } from "@/components/action-button";
import { AutoRefresh } from "@/components/auto-refresh";
import { LookupStatus } from "@/components/lookup-status";
import { StateBadge } from "@/components/state-badge";
import { Time } from "@/components/time";
import { retryDelivery } from "@/lib/actions";
import { hasRole, read } from "@/lib/api";
import type { Delivery, Page, UnsettledAction } from "@/lib/types";

export const metadata: Metadata = { title: "Exceptions" };

export default async function ExceptionsPage({ searchParams }: PageProps<"/exceptions">) {
  const { cursor } = await searchParams;
  const query = new URLSearchParams({ limit: "25" });
  if (typeof cursor === "string") query.set("cursor", cursor);
  const [page, failed, isOperator] = await Promise.all([
    read<Page<UnsettledAction>>(`/reconciliation?${query}`),
    read<Page<Delivery>>("/deliveries?status=FAILED&limit=25"),
    hasRole("operator"),
  ]);
  return (
    <div className="space-y-10">
      <AutoRefresh />
      <section className="space-y-4">
        <div>
          <h1>Outcomes nobody knows yet</h1>
          <p className="mt-2 max-w-prose text-quiet">
            These may or may not have happened. They cannot run again until that is settled.
            Longest waiting first.
          </p>
        </div>
        {page.items.length === 0 ? (
          <p>Every outcome is known.</p>
        ) : (
          <ul className="panel divide-y divide-rule">
            {page.items.map(({ action, lookup }) => (
              <li
                key={action.id}
                className="grid gap-x-6 gap-y-2 px-4 py-4 md:grid-cols-[minmax(0,1fr)_minmax(0,1.6fr)_10rem]"
              >
                <div>
                  <Link href={`/actions/${action.id}`} className="link">
                    {action.name}
                  </Link>
                  <div>
                    {action.resource.type} {action.resource.id}
                  </div>
                  <div className="text-quiet">
                    Unknown since <Time at={lookup?.unknown_since ?? action.updated_at} />
                  </div>
                </div>
                <div>
                  {action.state_reason && <p>{action.state_reason}</p>}
                  <LookupStatus state={action.state} lookup={lookup} />
                </div>
                <div className="md:text-right">
                  <StateBadge state={action.state} />
                </div>
              </li>
            ))}
          </ul>
        )}
        {page.next_cursor && (
          <Link
            className="link"
            href={`/exceptions?${new URLSearchParams({ cursor: page.next_cursor })}`}
          >
            More recent
          </Link>
        )}
      </section>

      {failed.items.length > 0 && (
        <section className="space-y-4">
          <div>
            <h2>Webhook messages that were not delivered</h2>
            <p className="max-w-prose text-quiet">
              Atlas stopped trying. Sending one again repeats the message, not the action.
            </p>
          </div>
          <ul className="panel divide-y divide-rule">
            {failed.items.map((delivery) => (
              <li key={delivery.id} className="flex flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
                <Link href={`/actions/${delivery.action_id}`} className="link">
                  {delivery.event_type}
                </Link>
                <span className="grow">
                  {delivery.last_error} after {delivery.tries} tries, <Time at={delivery.created_at} />
                </span>
                {isOperator && (
                  <ActionButton action={retryDelivery.bind(null, delivery.id)}>
                    Send again
                  </ActionButton>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
