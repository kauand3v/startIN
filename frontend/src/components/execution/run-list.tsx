import Link from "next/link";
import type { RunSummary } from "@/lib/api/schemas";
import { formatAgo } from "@/lib/format";
import { statusInfo } from "@/lib/status";
import { StatusMark, TONE_TEXT } from "../ui/status";

/** Executions in short, for places where they are not the subject. */
export function RunList({
  runs,
  now,
  href = (id) => `/executions/${id}`,
}: {
  runs: RunSummary[];
  now: number;
  href?: (id: string) => string;
}) {
  return (
    <ul className="-mx-2">
      {runs.map((run) => {
        const status = statusInfo("run", run.status);
        return (
          <li key={run.id}>
            <Link href={href(run.id)} className="flex gap-3 rounded-lg px-2 py-2.5 hover:bg-ivory/[0.04]">
              <StatusMark icon={status.icon} className={`mt-0.5 ${TONE_TEXT[status.tone]}`} />
              <span className="min-w-0 flex-1">
                <span className="line-clamp-2 text-sm">{run.objective}</span>
                <span className="text-xs text-ivory-mute">
                  {status.label}, {formatAgo(run.finished_at ?? run.created_at, now)}
                </span>
              </span>
            </Link>
          </li>
        );
      })}
    </ul>
  );
}
