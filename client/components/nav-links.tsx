"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/", label: "Overview" },
  { href: "/actions", label: "Actions" },
  { href: "/approvals", label: "Approvals" },
  { href: "/exceptions", label: "Exceptions" },
];

export function NavLinks({ waiting }: { waiting: Record<string, number> }) {
  const path = usePathname();
  return (
    <nav aria-label="Main" className="flex flex-wrap gap-x-1">
      {LINKS.map(({ href, label }) => {
        const current = href === "/" ? path === "/" : path.startsWith(href);
        return (
          <Link
            key={href}
            href={href}
            aria-current={current ? "page" : undefined}
            className="flex min-h-11 items-center gap-2 border-b-4 border-transparent px-2 pt-1 font-semibold aria-[current=page]:border-ink sm:px-3"
          >
            {label}
            {waiting[href] > 0 && (
              <span
                className={`rounded-full px-2 pt-0.5 text-sm text-panel ${href === "/approvals" ? "bg-hold" : "bg-unknown"}`}
              >
                {waiting[href]}
                <span className="sr-only"> waiting</span>
              </span>
            )}
          </Link>
        );
      })}
    </nav>
  );
}
