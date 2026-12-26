"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/", label: "Overview" },
  { href: "/actions", label: "Actions" },
  { href: "/approvals", label: "Approvals" },
];

export function NavLinks({ pendingApprovals }: { pendingApprovals: number }) {
  const path = usePathname();
  return (
    <nav aria-label="Main" className="flex gap-1">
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
            {href === "/approvals" && pendingApprovals > 0 && (
              <span className="rounded-full bg-hold px-2 pt-0.5 text-sm text-panel">
                {pendingApprovals}
                <span className="sr-only"> pending</span>
              </span>
            )}
          </Link>
        );
      })}
    </nav>
  );
}
