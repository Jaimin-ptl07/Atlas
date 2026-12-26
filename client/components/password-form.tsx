"use client";

import { useActionState } from "react";

import { changePassword } from "@/lib/actions";

const FIELDS = [
  { name: "current", label: "Current password", autoComplete: "current-password" },
  { name: "new", label: "New password", autoComplete: "new-password", minLength: 12 },
  { name: "repeated", label: "Repeat the new password", autoComplete: "new-password" },
];

export function PasswordForm() {
  const [state, action, pending] = useActionState(changePassword, {});
  return (
    <form action={action} className="max-w-sm space-y-4">
      {FIELDS.map(({ name, label, ...field }) => (
        <div key={name}>
          <label htmlFor={name} className="font-semibold">
            {label}
          </label>
          {name === "new" && (
            <p id="new-help" className="text-quiet">
              At least 12 characters. A few random words work well.
            </p>
          )}
          <input
            id={name}
            name={name}
            type="password"
            required
            maxLength={200}
            aria-describedby={name === "new" ? "new-help" : undefined}
            className="field mt-1"
            {...field}
          />
        </div>
      ))}
      {state.message && (
        <p role="alert" className="border-l-4 border-stop pl-3">
          {state.message}
        </p>
      )}
      {state.done && (
        <p role="status" className="border-l-4 border-clear pl-3">
          Your password was changed. Your other sessions were signed out.
        </p>
      )}
      <button disabled={pending} className="button button-solid">
        Change password
      </button>
    </form>
  );
}
