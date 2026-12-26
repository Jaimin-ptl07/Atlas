import type { Metadata } from "next";

import { SignInForm } from "@/components/sign-in-form";

export const metadata: Metadata = { title: "Sign in" };

export default async function SignInPage({ searchParams }: PageProps<"/sign-in">) {
  const { next } = await searchParams;
  return (
    <main className="mx-auto flex min-h-dvh max-w-sm flex-col justify-center gap-8 px-4 py-12">
      <div>
        <h1>Sign in to Atlas</h1>
        <p className="mt-2 text-quiet">
          No account? An administrator creates one with the <code>create-user</code> command.
        </p>
      </div>
      <SignInForm next={typeof next === "string" ? next : "/"} />
    </main>
  );
}
