"use client";

import { useActionState } from "react";

import type { FormState } from "@/lib/actions";

/** A button for a request that needs no input. */
export function ActionButton(props: { action: () => Promise<FormState>; children: string }) {
  const [state, action, pending] = useActionState(props.action, {});
  return (
    <form action={action}>
      <button disabled={pending} className="button">
        {props.children}
      </button>
      {state.message && (
        <p role="alert" className="mt-2 border-l-4 border-stop pl-3">
          {state.message}
        </p>
      )}
    </form>
  );
}
