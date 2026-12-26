import Link from "next/link";

import type { ActionSummary, Directory } from "@/lib/types";

import { StateBadge } from "./state-badge";
import { Time } from "./time";

export function ActionTable({ items, directory }: { items: ActionSummary[]; directory: Directory }) {
  const agents = new Map(directory.agents.map((agent) => [agent.id, agent.name]));
  return (
    <ul className="panel divide-y divide-rule">
      {items.map((action) => (
        <li
          key={action.id}
          className="grid gap-x-6 gap-y-1 px-4 py-3 md:grid-cols-[minmax(0,2fr)_minmax(0,1.5fr)_11rem_8rem] md:items-center"
        >
          <div className="min-w-0">
            <Link href={`/actions/${action.id}`} className="link">
              {action.name}
            </Link>
            <div className="truncate text-quiet" title={action.operation_key}>
              {action.operation_key}
            </div>
          </div>
          <div className="min-w-0">
            <div className="truncate">
              {action.resource.type} {action.resource.id}
            </div>
            <div className="truncate text-quiet">{agents.get(action.agent_id)}</div>
          </div>
          <div>
            <StateBadge state={action.state} />
          </div>
          <div className="text-quiet md:text-right">
            <Time at={action.created_at} />
          </div>
        </li>
      ))}
    </ul>
  );
}
