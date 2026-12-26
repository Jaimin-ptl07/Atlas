import "server-only";

import { cookies } from "next/headers";
import { notFound, redirect } from "next/navigation";
import { cache } from "react";

import type { Directory, Me, Membership, Role } from "./types";

// The browser never sees the token: it is in an HTTP-only cookie, and only this
// server calls the Atlas API.
export const SESSION_COOKIE = "atlas_session";
export const PROJECT_COOKIE = "atlas_project";

const TIMEOUT_MS = 10_000;

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly details: Record<string, unknown>,
  ) {
    super(message);
  }
}

interface Options {
  method?: "GET" | "POST" | "DELETE";
  body?: unknown;
  token?: string;
  projectId?: string;
}

/** Call the API. Throws ApiError if it answers with an error. */
export async function callApi<T>(path: string, options: Options = {}): Promise<T> {
  const base = process.env.ATLAS_API_URL ?? "http://localhost:8000";
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (options.token) headers.Authorization = `Bearer ${options.token}`;
  if (options.projectId) headers["X-Atlas-Project"] = options.projectId;
  const response = await fetch(`${base}/api/v1${path}`, {
    method: options.method ?? "GET",
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    cache: "no-store",
    signal: AbortSignal.timeout(TIMEOUT_MS),
  });
  if (response.status === 204) return undefined as T;
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const error = body?.error;
    throw new ApiError(
      response.status,
      error?.code ?? "UNEXPECTED_RESPONSE",
      error?.message ?? `Atlas answered with status ${response.status}.`,
      error?.details ?? {},
    );
  }
  return body as T;
}

async function signedIn<T>(call: (token: string) => Promise<T>): Promise<T> {
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  if (!token) redirect("/sign-in");
  try {
    return await call(token);
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) redirect("/sign-in");
    throw error;
  }
}

export const getMe = cache(() => signedIn((token) => callApi<Me>("/me", { token })));

/** The chosen project, or the first one. Null if the person has none. */
export const getMembership = cache(async (): Promise<Membership | null> => {
  const { projects } = await getMe();
  const chosen = (await cookies()).get(PROJECT_COOKIE)?.value;
  return projects.find((item) => item.project_id === chosen) ?? projects[0] ?? null;
});

/** Call the API as the signed-in person, in their chosen project. */
export async function callAsPerson<T>(path: string, options: Options = {}): Promise<T> {
  const projectId = (await getMembership())?.project_id;
  return signedIn((token) => callApi<T>(path, { ...options, token, projectId }));
}

/** Read something for a page. A missing record shows the not-found page. */
export async function read<T>(path: string): Promise<T> {
  try {
    return await callAsPerson<T>(path);
  } catch (error) {
    // 422: the ID in the address is not an ID.
    if (error instanceof ApiError && [404, 422].includes(error.status)) notFound();
    throw error;
  }
}

export const getDirectory = cache(() => callAsPerson<Directory>("/project"));

/** For deciding what to show. The API enforces the role on every request. */
export async function hasRole(role: Role): Promise<boolean> {
  const order: Role[] = ["developer", "operator", "administrator"];
  const membership = await getMembership();
  return membership !== null && order.indexOf(membership.role) >= order.indexOf(role);
}
