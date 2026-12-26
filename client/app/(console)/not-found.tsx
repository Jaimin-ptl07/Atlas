import Link from "next/link";

export default function NotFound() {
  return (
    <>
      <h1>Not found in this project</h1>
      <p className="mt-2 mb-6 max-w-prose text-quiet">
        The link may be wrong, or the record belongs to another project. If you have several
        projects, switch at the top.
      </p>
      <Link className="link" href="/actions">
        See all actions
      </Link>
    </>
  );
}
