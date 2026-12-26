import { relativeTime, utcTime } from "@/lib/format";

export function Time({ at }: { at: string }) {
  return (
    <time dateTime={at} title={utcTime(at)}>
      {relativeTime(at)}
    </time>
  );
}
