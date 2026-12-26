import { STATES, type Signal } from "@/lib/states";
import type { ActionDetail, Approval, Attempt } from "@/lib/types";

interface Stop {
  name: string;
  signal: Signal;
  caption: string;
}

function approvalStop(action: ActionDetail, latest: Approval | undefined): Stop {
  const name = "Approval";
  if (!latest) {
    const undecided = action.state === "REQUESTED" || action.state === "DENIED";
    return undecided
      ? { name, signal: "ahead", caption: "Not reached" }
      : { name, signal: "clear", caption: "Not required" };
  }
  switch (latest.status) {
    case "PENDING":
      return { name, signal: "hold", caption: "Waiting for an operator" };
    case "EXPIRED":
      return { name, signal: "hold", caption: "The request expired" };
    case "REJECTED":
      return { name, signal: "stop", caption: "Rejected" };
    case "SUPERSEDED":
      return { name, signal: "ahead", caption: "Withdrawn" };
    default:
      return { name, signal: "clear", caption: "Approved" };
  }
}

function attemptStop(action: ActionDetail, attempts: Attempt[]): Stop {
  const name = "Attempt";
  if (attempts.length === 0) return { name, signal: "ahead", caption: "Not started" };
  const caption = attempts.length === 1 ? "1 attempt" : `${attempts.length} attempts`;
  return action.state === "EXECUTING"
    ? { name, signal: "hold", caption: "Running now" }
    : { name, signal: "clear", caption };
}

function outcomeStop(action: ActionDetail, attempts: Attempt[]): Stop {
  const name = "Outcome";
  if (attempts.length === 0 || action.state === "EXECUTING") {
    return { name, signal: "ahead", caption: "None yet" };
  }
  const { signal, label } = STATES[action.state];
  const known = ["SUCCEEDED", "FAILED", "OUTCOME_UNKNOWN", "RECONCILING", "MANUAL_REVIEW"];
  return known.includes(action.state)
    ? { name, signal, caption: label }
    : { name, signal: "hold", caption: "Not applied" };
}

/** One action's stops, and where it is held. */
export function Line(props: {
  action: ActionDetail;
  latestApproval?: Approval;
  attempts: Attempt[];
}) {
  const { action, latestApproval, attempts } = props;
  const policy: Stop =
    action.state === "REQUESTED"
      ? { name: "Policy", signal: "ahead", caption: "Not decided" }
      : action.state === "DENIED"
        ? { name: "Policy", signal: "stop", caption: "Denied" }
        : { name: "Policy", signal: "clear", caption: "Passed" };
  const stops: Stop[] = [
    { name: "Request", signal: "clear", caption: "Recorded" },
    policy,
    approvalStop(action, latestApproval),
    attemptStop(action, attempts),
    outcomeStop(action, attempts),
  ];
  return (
    <ol className="line" aria-label="Progress">
      {stops.map((stop) => (
        <li key={stop.name} className="stop" data-signal={stop.signal}>
          <span className="lamp" aria-hidden />
          <span className="block font-bold">{stop.name}</span>
          <span className="block text-quiet">{stop.caption}</span>
        </li>
      ))}
    </ol>
  );
}
