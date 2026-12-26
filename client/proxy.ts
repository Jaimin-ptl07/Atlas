import { NextResponse, type NextRequest } from "next/server";

/** Remember where a signed-out person was going. Pages do the real check. */
export function proxy(request: NextRequest) {
  if (request.cookies.has("atlas_session")) return NextResponse.next();
  const target = request.nextUrl.clone();
  const next = target.pathname + target.search;
  target.pathname = "/sign-in";
  target.search = next === "/" ? "" : `?${new URLSearchParams({ next })}`;
  return NextResponse.redirect(target);
}

export const config = {
  matcher: ["/", "/actions/:path*", "/approvals/:path*", "/exceptions", "/account"],
};
