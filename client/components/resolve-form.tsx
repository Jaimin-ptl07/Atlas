"use client";

import { useActionState, useState } from "react";

import { resolve } from "@/lib/actions";

const CHOICES = [
  {
    value: "applied",
    label: "It happened",
    effect: "The action is finished and cannot run again.",
  },
  {
    value: "not_applied",
    label: "It did not happen",
    effect: "The agent may run it again. If it did happen after all, that repeats it.",
  },
];

export function ResolveForm({ actionId }: { actionId: string }) {
  const [state, action, pending] = useActionState(resolve.bind(null, actionId), {});
  const [outcome, setOutcome] = useState("");
  const [sure, setSure] = useState(false);
  const [reason, setReason] = useState("");
  const [evidence, setEvidence] = useState("");
  return (
    <form action={action} className="max-w-prose space-y-5">
      <fieldset className="space-y-2">
        <legend className="font-semibold">What happened at the provider?</legend>
        {CHOICES.map((choice) => (
          <label key={choice.value} className="flex min-h-11 gap-3">
            <input
              type="radio"
              name="outcome"
              value={choice.value}
              required
              checked={outcome === choice.value}
              onChange={() => setOutcome(choice.value)}
              className="mt-1 size-4 shrink-0"
            />
            <span>
              {choice.label}
              <span className="block text-quiet">{choice.effect}</span>
            </span>
          </label>
        ))}
      </fieldset>
      <div>
        <label htmlFor="evidence" className="font-semibold">
          Evidence
        </label>
        <p id="evidence-help" className="text-quiet">
          Where someone else can verify this, such as a link or a provider reference.
        </p>
        <input
          id="evidence"
          name="evidence"
          required
          maxLength={500}
          value={evidence}
          onChange={(event) => setEvidence(event.target.value)}
          aria-describedby="evidence-help"
          className="field mt-2"
        />
      </div>
      <div>
        <label htmlFor="reason" className="font-semibold">
          Reason
        </label>
        <textarea
          id="reason"
          name="reason"
          required
          maxLength={500}
          rows={2}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          className="field mt-1"
        />
      </div>
      <label className="flex min-h-11 items-center gap-3">
        <input
          type="checkbox"
          name="sure"
          required
          checked={sure}
          onChange={(event) => setSure(event.target.checked)}
          className="size-4 shrink-0"
        />
        I checked this at the provider
      </label>
      {state.message && (
        <p role="alert" className="border-l-4 border-stop pl-3">
          {state.message}
        </p>
      )}
      <button disabled={pending} className="button button-solid">
        Record the outcome
      </button>
    </form>
  );
}
