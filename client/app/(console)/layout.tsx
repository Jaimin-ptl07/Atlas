import Link from "next/link";

import { NavLinks } from "@/components/nav-links";
import { chooseProject, signOut } from "@/lib/actions";
import { callAsPerson, getMe, getMembership } from "@/lib/api";
import { unsettled } from "@/lib/states";
import type { Overview } from "@/lib/types";

export default async function ConsoleLayout({ children }: LayoutProps<"/">) {
  const [me, membership] = await Promise.all([getMe(), getMembership()]);
  const overview = membership ? await callAsPerson<Overview>("/overview") : null;
  return (
    <>
      <header className="border-b border-rule bg-panel">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-6 px-4">
          {overview && (
            <NavLinks
              waiting={{ "/approvals": overview.pending_approvals, "/exceptions": unsettled(overview) }}
            />
          )}
          <div className="ml-auto flex flex-wrap items-center gap-x-4 gap-y-2 py-2">
            {me.projects.length > 1 ? (
              <form action={chooseProject} className="flex gap-2">
                <select
                  name="project"
                  aria-label="Project"
                  defaultValue={membership?.project_id}
                  className="field"
                >
                  {me.projects.map((project) => (
                    <option key={project.project_id} value={project.project_id}>
                      {project.project_name}
                    </option>
                  ))}
                </select>
                <button className="button">Switch</button>
              </form>
            ) : (
              <span className="font-semibold">{membership?.project_name}</span>
            )}
            <span className="text-quiet">
              <Link href="/account" className="link">
                {me.email}
              </Link>
              {membership && `, ${membership.role}`}
            </span>
            <form action={signOut}>
              <button className="link min-h-11">Sign out</button>
            </form>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-8">
        {membership ? (
          children
        ) : (
          <>
            <h1>You are not in a project yet</h1>
            <p className="mt-2 max-w-prose text-quiet">
              Ask an administrator to give you a role with the <code>set-role</code> command. Your
              user ID is <span className="data">{me.user_id}</span>.
            </p>
          </>
        )}
      </main>
    </>
  );
}
