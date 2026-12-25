"use client";

import { useMemo } from "react";
import { useNow } from "@/hooks/use-now";
import type { Run, Trace } from "@/lib/api/schemas";
import { concurrency, durationMs, isTerminal, progressOf } from "@/lib/execution";
import { formatDuration, plural } from "@/lib/format";
import { statusInfo } from "@/lib/status";
import { cn } from "@/lib/utils";
import { Tooltip } from "../ui/tooltip";

/** One block per task, in the colour of its state. */
export function TaskBar({ run, className }: { run: Run; className?: string }) {
  const progress = progressOf(run);
  if (progress.total === 0) return null;
  const COLOR: Record<string, string> = {
    succeeded: "bg-lime",
    running: "bg-lime/50 animate-breathe",
    failed: "bg-danger",
    skipped: "bg-ink-strong",
    waiting: "bg-amber",
  };
  return (
    <div
      role="img"
      aria-label={`${progress.succeeded} of ${plural(progress.total, "task")} done, ${progress.running} running, ${progress.failed} failed, ${progress.waiting} waiting for a person, ${progress.queued} queued, ${progress.skipped} skipped`}
      className={cn("flex h-1.5 gap-1", className)}
    >
      {run.tasks.map((task) => (
        <Tooltip key={task.id} text={`${statusInfo("task", task.status).label}: ${task.instruction.slice(0, 120)}`}>
          <span className={cn("h-full flex-1 rounded-full", COLOR[task.status] ?? "bg-ink-strong")} />
        </Tooltip>
      ))}
    </div>
  );
}

/** How many steps ran at the same time, from the start of the execution to now. Read from its trace. */
export function FlowLine({ trace, live, className }: { trace: Trace | undefined; live: boolean; className?: string }) {
  const now = useNow(live ? 1_000 : 60_000);
  const values = useMemo(() => concurrency(trace?.spans ?? [], now), [trace, now]);
  if (values.length === 0) return <div className={className} />;
  const top = Math.max(2, ...values);
  const points = values.map((v, i) => [(i / (values.length - 1)) * 100, 38 - (v / top) * 32] as const);
  const line = points
    .map(([x, y], i) => {
      if (i === 0) return `M${x} ${y}`;
      const [px, py] = points[i - 1]!;
      const mid = (px + x) / 2;
      return `C${mid} ${py} ${mid} ${y} ${x} ${y}`;
    })
    .join("");
  const [, lastY] = points.at(-1)!;
  return (
    <svg
      viewBox="0 0 100 40"
      preserveAspectRatio="none"
      role="img"
      aria-label={`Steps in progress over time. At most ${Math.max(...values)} at once.`}
      className={cn("overflow-visible", className)}
    >
      <path d={`${line}L100 40L0 40Z`} fill="rgb(var(--lime))" opacity="0.09" />
      <path d={line} fill="none" stroke="rgb(var(--lime))" strokeWidth="1.75" vectorEffect="non-scaling-stroke" />
      {live && <line x1="100" x2="100" y1={lastY - 3} y2={lastY + 3} stroke="rgb(var(--ivory))" strokeWidth="3" vectorEffect="non-scaling-stroke" strokeLinecap="round" />}
    </svg>
  );
}

/** How long it took, or has been taking: the server's times, counted on by this clock while it runs. */
export function Elapsed({
  item,
  over,
}: {
  item: { started_at?: string | null; created_at?: string; finished_at: string | null };
  over: boolean;
}) {
  const now = useNow(1_000);
  if (!item.finished_at && over) return "–";
  return <span className="tabular">{formatDuration(item.finished_at || now ? durationMs(item, now) : null)}</span>;
}

export const RunElapsed = ({ run }: { run: Pick<Run, "created_at" | "finished_at" | "status"> }) => (
  <Elapsed item={run} over={isTerminal(run.status)} />
);
