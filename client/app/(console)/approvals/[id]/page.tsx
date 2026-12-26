import type { Metadata } from "next";
import Link from "next/link";

import { AutoRefresh } from "@/components/auto-refresh";
import { DecisionForm } from "@/components/decision-form";
import { InputTable } from "@/components/input-table";
import { Time } from "@/components/time";
import { getDirectory, hasRole, read } from "@/lib/api";
import { actorName, inputRows } from "@/lib/format";
import type { Approval, ApprovalStatus } from "@/lib/types";

export const metadata: Metadata = { title: "Approval" };

const TITLES: Record<ApprovalStatus, string> = {
  PENDING: "Approve this action?",
  APPROVED: "Approved",
  CONSUMED: "Approved and used",
  REJECTED: "Rejected",
  EXPIRED: "This request expired",
  SUPERSEDED: "This request was withdrawn",
};

function Status({ approval, reviewer }: { approval: Approval; reviewer: string }) {
  if (approval.decided_at) {
    return (
      <>
        <p>
          Decided by {reviewer} <Time at={approval.decided_at} />: {approval.decision_reason}
        </p>
        {approval.status === "APPROVED" && (
          <p className="mt-2 text-quiet">
            The agent can run it once, until <Time at={approval.expires_at} />.
          </p>
        )}
      </>
    );
  }
  return approval.status === "EXPIRED" ? (
    <p>Nobody decided in time. If the agent asks again, a new request appears.</p>
  ) : (
    <p>The policy or the action changed. Open the action to see where it stands.</p>
  );
}

export default async function ApprovalPage({ params }: PageProps<"/approvals/[id]">) {
  const [approval, directory, isOperator] = await Promise.all([
    read<Approval>(`/approvals/${encodeURIComponent((await params).id)}`),
    getDirectory(),
    hasRole("operator"),
  ]);
  const { action } = approval;
  const hidden = action.input === null || inputRows(action.input).some((row) => row.hidden);
  const agent = directory.agents.find((item) => item.id === action.agent_id)?.name;
  return (
    <div className="space-y-8">
      <AutoRefresh />
      <div className="space-y-2">
        <h1>{TITLES[approval.status]}</h1>
        <p className="text-lg">
          {agent} wants to run <strong>{action.name}</strong> on {action.resource.type}{" "}
          <strong>{action.resource.id}</strong>.
        </p>
      </div>
      <div className="grid gap-8 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <section className="panel p-5">
          <h2>What will be sent</h2>
          <div className="mt-2">
            <InputTable input={action.input} />
          </div>
          {hidden && (
            <p className="mt-3 border-l-4 border-hold pl-3">
              You cannot see every value. Check the hidden ones in the application before you
              approve.
            </p>
          )}
          <p className="mt-4 border-t border-rule pt-4">
            <Link href={`/actions/${action.id}`} className="link">
              Open the action
            </Link>
          </p>
        </section>
        <section className="space-y-4">
          <div>
            <h2>Why it needs approval</h2>
            <p>{approval.policy_reason}</p>
          </div>
          {approval.status !== "PENDING" ? (
            <Status
              approval={approval}
              reviewer={actorName({ type: "person", id: approval.decided_by ?? "" }, directory)}
            />
          ) : (
            <>
              <p className="text-hold">
                Expires <Time at={approval.expires_at} />
              </p>
              {isOperator ? (
                <DecisionForm approvalId={approval.id} />
              ) : (
                <p>Your role is developer. Only operators and administrators can decide.</p>
              )}
            </>
          )}
        </section>
      </div>
    </div>
  );
}
