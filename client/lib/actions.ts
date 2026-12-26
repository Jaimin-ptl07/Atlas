"use server";

import { cookies } from "next/headers";
import { refresh } from "next/cache";
import { redirect } from "next/navigation";

import { ApiError, callApi, callAsPerson, PROJECT_COOKIE, SESSION_COOKIE } from "./api";

const text = (form: FormData, name: string) => String(form.get(name) ?? "").trim();

function cookieOptions(expires?: Date) {
  return {
    httpOnly: true,
    sameSite: "lax",
    path: "/",
    expires,
    // Set ATLAS_INSECURE_COOKIES=true only to try the console over plain HTTP.
    secure:
      process.env.NODE_ENV === "production" && process.env.ATLAS_INSECURE_COOKIES !== "true",
  } as const;
}

function explain(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  console.error(error);
  return "Atlas did not answer. Check that the API is running, then try again.";
}

export interface SignInState {
  message?: string;
  email?: string;
}

export async function signIn(_: SignInState, form: FormData): Promise<SignInState> {
  const email = text(form, "email");
  let session: { token: string; expires_at: string };
  try {
    session = await callApi("/sessions", {
      method: "POST",
      body: { email, password: String(form.get("password") ?? "") },
    });
  } catch (error) {
    return { message: explain(error), email };
  }
  (await cookies()).set(
    SESSION_COOKIE,
    session.token,
    cookieOptions(new Date(session.expires_at)),
  );
  const next = text(form, "next");
  // Only a path on this site: "//host" and "/\host" would leave it.
  redirect(/^\/(?![/\\])/.test(next) ? next : "/");
}

export async function signOut(): Promise<void> {
  const jar = await cookies();
  const token = jar.get(SESSION_COOKIE)?.value;
  jar.delete(SESSION_COOKIE);
  jar.delete(PROJECT_COOKIE);
  if (token) {
    await callApi("/sessions/current", { method: "DELETE", token }).catch((error) => {
      if (!(error instanceof ApiError && error.status === 401)) console.error(error);
    });
  }
  redirect("/sign-in");
}

export async function chooseProject(form: FormData): Promise<void> {
  (await cookies()).set(PROJECT_COOKIE, text(form, "project"), cookieOptions());
  redirect("/");
}

export interface DecisionState {
  message?: string;
  reason?: string;
  newApprovalId?: string;
}

export async function decide(
  approvalId: string,
  _: DecisionState,
  form: FormData,
): Promise<DecisionState> {
  const reason = text(form, "reason");
  const decision = text(form, "decision");
  if (!reason) return { message: "Enter a reason. It is kept in the history." };
  try {
    await callAsPerson(`/approvals/${encodeURIComponent(approvalId)}/decision`, {
      method: "POST",
      body: { decision, reason },
    });
  } catch (error) {
    if (!(error instanceof ApiError) || error.status >= 500) {
      return {
        message: "Atlas did not answer, so your decision may or may not be recorded. Reload to check.",
        reason,
      };
    }
    const newApprovalId = error.details.approval_id;
    return {
      message: error.message,
      reason,
      newApprovalId: typeof newApprovalId === "string" ? newApprovalId : undefined,
    };
  }
  refresh();
  return {};
}

export interface FormState {
  message?: string;
}

/** Send a request that may already have had its effect when the answer is lost. */
async function send(path: string, body?: unknown): Promise<FormState> {
  try {
    await callAsPerson(path, { method: "POST", body });
  } catch (error) {
    if (error instanceof ApiError && error.status < 500) return { message: error.message };
    console.error(error);
    return { message: "Atlas did not answer. Reload to see whether it was recorded." };
  }
  refresh();
  return {};
}

export async function resolve(
  actionId: string,
  _: FormState,
  form: FormData,
): Promise<FormState> {
  const [outcome, reason, evidence] = ["outcome", "reason", "evidence"].map((name) =>
    text(form, name),
  );
  if (!reason || !evidence) return { message: "Enter the evidence and a reason." };
  if (!form.has("sure")) return { message: "Check the provider first, then confirm it." };
  return send(`/actions/${encodeURIComponent(actionId)}/manual-resolution`, {
    outcome,
    reason,
    evidence,
  });
}

export async function lookUpNow(actionId: string): Promise<FormState> {
  return send(`/actions/${encodeURIComponent(actionId)}/reconciliation`);
}

export async function retryDelivery(deliveryId: string): Promise<FormState> {
  return send(`/deliveries/${encodeURIComponent(deliveryId)}/retry`);
}

export async function changePassword(
  _: FormState & { done?: boolean },
  form: FormData,
): Promise<FormState & { done?: boolean }> {
  // Passwords are not trimmed.
  const [current, next, repeated] = ["current", "new", "repeated"].map((name) =>
    String(form.get(name) ?? ""),
  );
  if (next !== repeated) return { message: "The new passwords are different. Enter them again." };
  if (next.length < 12) return { message: "Use at least 12 characters." };
  try {
    await callAsPerson("/me/password", {
      method: "POST",
      body: { current_password: current, new_password: next },
    });
  } catch (error) {
    if (error instanceof ApiError && error.status < 500) return { message: error.message };
    console.error(error);
    return { message: "Atlas did not answer. Try to sign in with the new password." };
  }
  return { done: true };
}
