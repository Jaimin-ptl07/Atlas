import type { Metadata } from "next";
import Link from "next/link";

import { AutoRefresh } from "@/components/auto-refresh";
import { Time } from "@/components/time";
import { getDirectory, read } from "@/lib/api";
import type { Approval, Page } from "@/lib/types";

export const metadata: Metadata = { title: "Approvals" };

export default async function ApprovalsPage({ searchParams }: PageProps<"/approvals">) {
  const { cursor } = await searchParams;
  const query = new URLSearchParams({ status: "PENDING", limit: "25" });
  if (typeof cursor === "string") query.set("cursor", cursor);
  const [page, directory] = await Promise.all([
    read<Page<Approval>>(`/approvals?${query}`),
    getDirectory(),
  ]);
  const agents = new Map(directory.agents.map((agent) => [agent.id, agent.name]));
  return (
    <div className="space-y-6">
      <AutoRefresh />
      <h1>Waiting for a decision</h1>
      {page.items.length === 0 ? (
        <p className="max-w-prose text-quiet">
          Nothing is waiting. Requests appear here when a policy asks for approval.
        </p>
      ) : (
        <ul className="panel divide-y divide-rule">
          {page.items.map(({ id, action, ...approval }) => (
            <li
              key={id}
              className="grid gap-x-6 gap-y-1 px-4 py-4 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_10rem]"
            >
              <div>
                <Link href={`/approvals/${id}`} className="link">
                  {action.name}
                </Link>
                <div>
                  {action.resource.type} {action.resource.id}
                </div>
              </div>
              <div>
                <div>{approval.policy_reason}</div>
                <div className="text-quiet">Asked by {agents.get(action.agent_id)}</div>
              </div>
              <div className="text-hold md:text-right">
                Expires <Time at={approval.expires_at} />
              </div>
            </li>
          ))}
        </ul>
      )}
      {page.next_cursor && (
        <Link
          className="link"
          href={`/approvals?${new URLSearchParams({ cursor: page.next_cursor })}`}
        >
          Older
        </Link>
      )}
    </div>
  );
}
