import type { Metadata } from "next";

import { PasswordForm } from "@/components/password-form";
import { getMe } from "@/lib/api";

export const metadata: Metadata = { title: "Your account" };

export default async function AccountPage() {
  const me = await getMe();
  return (
    <div className="space-y-8">
      <div>
        <h1>Your account</h1>
        <p className="mt-2 text-quiet">{me.email}</p>
      </div>
      <section className="space-y-4">
        <h2>Change your password</h2>
        <PasswordForm />
      </section>
    </div>
  );
}
