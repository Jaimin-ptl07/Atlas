"use client";

export default function ErrorPage({ retry }: { retry: () => void }) {
  return (
    <main className="mx-auto max-w-6xl px-4 py-12">
      <h1>This page could not load</h1>
      <p className="mt-2 mb-6 max-w-prose text-quiet">
        The Atlas API did not answer as expected. Check that it is running. The console&apos;s log
        has the details.
      </p>
      <button className="button" onClick={() => retry()}>
        Try again
      </button>
    </main>
  );
}
