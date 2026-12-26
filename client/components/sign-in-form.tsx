"use client";

import { useActionState } from "react";

import { signIn } from "@/lib/actions";

export function SignInForm({ next }: { next: string }) {
  const [state, action, pending] = useActionState(signIn, {});
  return (
    <form action={action} className="space-y-4">
      <input type="hidden" name="next" value={next} />
      <div>
        <label htmlFor="email" className="font-semibold">
          Email
        </label>
        <input
          id="email"
          name="email"
          type="email"
          autoComplete="username"
          required
          key={state.email}
          defaultValue={state.email}
          className="field mt-1"
        />
      </div>
      <div>
        <label htmlFor="password" className="font-semibold">
          Password
        </label>
        <input
          id="password"
          name="password"
          type="password"
          autoComplete="current-password"
          required
          className="field mt-1"
        />
      </div>
      {state.message && (
        <p role="alert" className="border-l-4 border-stop pl-3">
          {state.message}
        </p>
      )}
      <button disabled={pending} className="button button-solid w-full">
        {pending ? "Signing in" : "Sign in"}
      </button>
    </form>
  );
}
