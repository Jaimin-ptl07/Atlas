import type { Metadata } from "next";
import Link from "next/link";

import { ActionTable } from "@/components/action-table";
import { getDirectory, read } from "@/lib/api";
import { STATE_GROUPS, STATES } from "@/lib/states";
import type { ActionSummary, Page } from "@/lib/types";

export const metadata: Metadata = { title: "Actions" };

export default async function ActionsPage({ searchParams }: PageProps<"/actions">) {
  const given = await searchParams;
  const one = (name: string) => {
    const value = given[name];
    return (Array.isArray(value) ? value[0] : value)?.trim() ?? "";
  };
  const search = one("search");
  const state = one("state") in STATES ? one("state") : "";
  const cursor = one("cursor");

  const filters = new URLSearchParams();
  if (search) filters.set("search", search);
  if (state) filters.set("state", state);
  const query = new URLSearchParams(filters);
  query.set("limit", "25");
  if (cursor) query.set("cursor", cursor);
  const [page, directory] = await Promise.all([
    read<Page<ActionSummary>>(`/actions?${query}`),
    getDirectory(),
  ]);

  const older = new URLSearchParams(filters);
  if (page.next_cursor) older.set("cursor", page.next_cursor);
  return (
    <div className="space-y-6">
      <h1>Actions</h1>
      <form className="flex flex-wrap items-end gap-3" key={filters.toString()}>
        <div className="grow basis-64">
          <label htmlFor="search" className="font-semibold">
            Operation key or resource ID starts with
          </label>
          <input
            id="search"
            name="search"
            type="search"
            maxLength={255}
            defaultValue={search}
            className="field mt-1"
          />
        </div>
        <div className="basis-56">
          <label htmlFor="state" className="font-semibold">
            State
          </label>
          <select id="state" name="state" defaultValue={state} className="field mt-1">
            <option value="">Any</option>
            {STATE_GROUPS.map((group) => (
              <optgroup key={group.title} label={group.title}>
                {group.states.map((item) => (
                  <option key={item} value={item}>
                    {STATES[item].label}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </div>
        <button className="button">Filter</button>
      </form>
      {page.items.length > 0 ? (
        <ActionTable items={page.items} directory={directory} />
      ) : (
        <p className="text-quiet">
          {filters.size > 0 ? (
            <>
              No action matches.{" "}
              <Link className="link" href="/actions">
                Clear the filters
              </Link>
            </>
          ) : (
            "No agent has sent an action to this project yet."
          )}
        </p>
      )}
      <div className="flex gap-6">
        {cursor && (
          <Link className="link" href={`/actions?${filters}`}>
            Newest
          </Link>
        )}
        {page.next_cursor && (
          <Link className="link" href={`/actions?${older}`}>
            Older
          </Link>
        )}
      </div>
    </div>
  );
}
