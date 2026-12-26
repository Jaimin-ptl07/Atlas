"use client";

import Link from "next/link";
import { useActionState } from "react";

import { decide } from "@/lib/actions";

export function DecisionForm({ approvalId }: { approvalId: string }) {
  const [state, action, pending] = useActionState(decide.bind(null, approvalId), {});
  return (
    <form action={action} className="space-y-4">
      <div>
        <label htmlFor="reason" className="font-semibold">
          Reason
        </label>
        <p id="reason-help" className="text-quiet">
          Kept in the action&apos;s history. The agent can see it.
        </p>
        <textarea
          id="reason"
          name="reason"
          required
          maxLength={500}
          rows={3}
          key={state.reason}
          defaultValue={state.reason}
          aria-describedby="reason-help"
          className="field mt-2"
        />
      </div>
      {state.message && (
        <p role="alert" className="border-l-4 border-stop pl-3">
          {state.message}{" "}
          {state.newApprovalId && (
            <Link className="link" href={`/approvals/${state.newApprovalId}`}>
              Open the new request
            </Link>
          )}
        </p>
      )}
      <div className="flex flex-wrap gap-3">
        <button name="decision" value="approve" disabled={pending} className="button button-solid">
          Approve
        </button>
        <button name="decision" value="reject" disabled={pending} className="button button-stop">
          Reject
        </button>
      </div>
    </form>
  );
}
