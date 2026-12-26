import type { Metadata } from "next";
import Link from "next/link";

import { AutoRefresh } from "@/components/auto-refresh";
import { InputTable } from "@/components/input-table";
import { Line } from "@/components/line";
import { StateBadge } from "@/components/state-badge";
import { Time } from "@/components/time";
import { getDirectory, hasRole, read } from "@/lib/api";
import { actorName, eventTitle, utcTime } from "@/lib/format";
import { STATES } from "@/lib/states";
import type { ActionDetail, ActionEvent, Approval, Attempt, Page } from "@/lib/types";

export const metadata: Metadata = { title: "Action" };

function eventFacts(event: ActionEvent): string[] {
  const { data } = event;
  const facts = [];
  if (data.policy_version) facts.push(`Policy version ${data.policy_version}`);
  if (data.attempt_number) facts.push(`Attempt ${data.attempt_number}`);
  if (data.outcome) facts.push(`Outcome: ${String(data.outcome).replace("_", " ")}`);
  if (data.provider_reference) facts.push(`Provider reference ${data.provider_reference}`);
  if (data.reason) facts.push(String(data.reason));
  return facts;
}

const OUTCOMES = { applied: "Applied", not_applied: "Not applied", unknown: "Unknown" };

export default async function ActionPage({ params }: PageProps<"/actions/[id]">) {
  const id = encodeURIComponent((await params).id);
  const [action, events, attempts, approvals, directory, isOperator] = await Promise.all([
    read<ActionDetail>(`/actions/${id}`),
    read<{ items: ActionEvent[] }>(`/actions/${id}/events`),
    read<{ items: Attempt[] }>(`/actions/${id}/attempts`),
    read<Page<Approval>>(`/approvals?action_id=${id}`),
    getDirectory(),
    hasRole("operator"),
  ]);
  const agent = directory.agents.find((item) => item.id === action.agent_id)?.name;
  const latestApproval = approvals.items[0];
  const pending = latestApproval?.status === "PENDING" ? latestApproval : undefined;
  const reviewer = (approval: Approval) =>
    actorName({ type: "person", id: approval.decided_by ?? "" }, directory);
  return (
    <div className="space-y-10">
      <AutoRefresh />
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <h1 className="break-words">{action.name}</h1>
          <StateBadge state={action.state} />
        </div>
        <p className="text-lg">
          {action.resource.type} {action.resource.id}, requested by {agent}{" "}
          <Time at={action.created_at} />
        </p>
      </div>

      <section className="panel space-y-6 p-5">
        <Line action={action} latestApproval={latestApproval} attempts={attempts.items} />
        <div className="border-t border-rule pt-4">
          {action.state_reason && <p className="font-semibold">{action.state_reason}</p>}
          <p className="max-w-prose">{STATES[action.state].next}</p>
          {pending && isOperator && (
            <Link href={`/approvals/${pending.id}`} className="button button-solid mt-4">
              Review the request
            </Link>
          )}
        </div>
      </section>

      <div className="grid gap-10 lg:grid-cols-2">
        <section>
          <h2>Input</h2>
          <div className="mt-2">
            <InputTable input={action.input} />
          </div>
        </section>
        <section>
          <h2>Identity</h2>
          <dl className="mt-2 grid grid-cols-[8rem_minmax(0,1fr)] gap-y-2">
            <dt className="text-quiet">Operation key</dt>
            <dd className="data">{action.operation_key}</dd>
            <dt className="text-quiet">Action ID</dt>
            <dd className="data">{action.id}</dd>
            <dt className="text-quiet">Fingerprint</dt>
            <dd className="data">{action.input_fingerprint}</dd>
            <dt className="text-quiet">State version</dt>
            <dd>{action.version}</dd>
          </dl>
        </section>
      </div>

      {attempts.items.length > 0 && (
        <section>
          <h2>Attempts</h2>
          <ul className="mt-2 divide-y divide-rule border-y border-rule">
            {attempts.items.map((attempt) => (
              <li key={attempt.id} className="flex flex-wrap gap-x-8 gap-y-1 py-3">
                <span className="font-semibold">Attempt {attempt.number}</span>
                <span>
                  Started <Time at={attempt.claimed_at} />
                </span>
                <span>
                  {attempt.outcome
                    ? OUTCOMES[attempt.outcome]
                    : attempt.status === "EXPIRED"
                      ? "The agent never reported"
                      : "Running"}
                </span>
                {attempt.provider_reference && (
                  <span>
                    Provider reference <span className="data">{attempt.provider_reference}</span>
                  </span>
                )}
                {attempt.reason && <span className="basis-full">{attempt.reason}</span>}
              </li>
            ))}
          </ul>
        </section>
      )}

      {approvals.items.length > 0 && (
        <section>
          <h2>Approvals</h2>
          <ul className="mt-2 divide-y divide-rule border-y border-rule">
            {approvals.items.map((approval) => (
              <li key={approval.id} className="py-3">
                <Link href={`/approvals/${approval.id}`} className="link">
                  Requested <Time at={approval.requested_at} />
                </Link>
                <p>
                  {approval.decided_at
                    ? `${approval.status === "REJECTED" ? "Rejected" : "Approved"} by ${reviewer(approval)}: ${approval.decision_reason}`
                    : approval.policy_reason}
                </p>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section>
        <h2>History</h2>
        <ol className="mt-3">
          {events.items.map((event) => (
            <li
              key={event.sequence}
              className="grid gap-x-6 border-t border-rule py-3 sm:grid-cols-[15rem_minmax(0,1fr)]"
            >
              <time dateTime={event.created_at} className="text-quiet">
                {utcTime(event.created_at)}
              </time>
              <div>
                <span className="font-semibold">{eventTitle(event)}</span>{" "}
                <span className="text-quiet">by {actorName(event.actor, directory)}</span>
                {eventFacts(event).map((fact) => (
                  <p key={fact}>{fact}</p>
                ))}
              </div>
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
