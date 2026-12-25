"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { useRef, type ReactNode } from "react";
import { ActivityList } from "@/components/execution/activity-list";
import { RunActions } from "@/components/execution/actions";
import { RunElapsed, TaskBar } from "@/components/execution/progress";
import { RunList } from "@/components/execution/run-list";
import { Empty, ErrorNote, SkeletonRows } from "@/components/ui/feedback";
import { Status, StatusMark } from "@/components/ui/status";
import { Facts } from "@/components/ui/surface";
import { ApprovalCard } from "@/features/approvals/approval-card";
import { DoubtCard } from "@/features/approvals/doubt";
import { useNow } from "@/hooks/use-now";
import type { Activity } from "@/lib/activity";
import { useApprovals, useDoubts, usePendingApprovals, useRuns } from "@/lib/api/queries";
import type { Approval } from "@/lib/api/schemas";
import { isTerminal } from "@/lib/execution";
import { formatCost, formatNumber, plural } from "@/lib/format";
import { PANEL, useUi } from "@/stores/ui";
import type { StageData } from "./use-stage";

type Props = {
  stage: StageData;
  onPick: (item: Activity) => void;
  onReview: (approval: Approval) => void;
};

/** What is happening, what waits for a person, and how far the execution is. */
export function ActivityPanel({ stage, onPick, onReview }: Props) {
  const { run } = stage;
  const pending = usePendingApprovals();
  const doubts = useDoubts();
  const waiting = pending.length + doubts.length;
  const approvals = useApprovals();
  return (
    <div className="flex h-full flex-col">
      <Part
        title={run ? (isTerminal(run.status) ? "Activity" : "Live activity") : "Recent executions"}
        mark={run ? (stage.activity.some((a) => a.live) ? "pulse" : "dot") : undefined}
        href={run ? `/executions/${run.id}` : "/executions"}
        className="min-h-40 flex-1"
      >
        {run ? <ActivityList items={stage.activity} onPick={onPick} label="Live activity" /> : <Recent />}
      </Part>

      <Part
        title={`Pending approvals${waiting > 0 ? ` (${waiting})` : ""}`}
        mark={waiting > 0 ? "warning" : undefined}
        href="/governance"
        className="max-h-[38%] shrink-0"
      >
        {approvals.error && !approvals.data ? (
          <p className="text-sm text-danger">{approvals.error.message}</p>
        ) : waiting === 0 ? (
          <p className="text-sm text-ivory-mute">Nothing is waiting for a decision.</p>
        ) : (
          <div className="space-y-2">
            {pending.map((approval) => (
              <ApprovalCard key={approval.id} approval={approval} onReview={onReview} />
            ))}
            {doubts.map((doubt) => (
              <DoubtCard key={doubt.id} doubt={doubt} />
            ))}
          </div>
        )}
      </Part>

      {run && (
        <Part title="Execution details" href={`/executions/${run.id}`} className="shrink-0">
          <TaskBar run={run} className="mb-3.5" />
          <Facts
            className="grid-cols-[auto_1fr] gap-y-1.5"
            items={[
              ["Status", <Status key="s" kind="run" value={run.status} />],
              ["Tasks", stage.progress?.percent === null ? "Not planned yet" : breakdown(stage)],
              [isTerminal(run.status) ? "Took" : "Time so far", <RunElapsed key="e" run={run} />],
              ["Estimated time", "Not provided by the backend"],
              ["Used", run.usage ? `${formatNumber(run.usage.prompt_tokens + run.usage.completion_tokens)} tokens` : "–"],
              ["Cost", run.cost && run.cost.priced_calls > 0 ? formatCost(run.cost.amount, run.cost.currency) : "Not priced"],
            ]}
          />
          <div className="mt-3.5">
            <RunActions run={run} onResumed={stage.select} />
          </div>
        </Part>
      )}
    </div>
  );
}

function breakdown({ progress }: StageData): string {
  if (!progress) return "–";
  const parts = [
    [progress.succeeded, "done"],
    [progress.running, "running"],
    [progress.waiting, "waiting for a person"],
    [progress.queued, "queued"],
    [progress.failed, "failed"],
    [progress.skipped, "skipped"],
  ] as const;
  return parts.filter(([n]) => n > 0).map(([n, word]) => `${n} ${word}`).join(", ") || plural(progress.total, "task");
}

function Recent() {
  const runs = useRuns();
  const now = useNow(30_000);
  if (runs.error && !runs.data) return <ErrorNote error={runs.error} retry={() => void runs.refetch()} />;
  if (!runs.data) return <SkeletonRows rows={4} />;
  if (runs.data.length === 0) {
    return (
      <Empty title="Nothing was executed yet" className="py-2">
        Write what you want to accomplish below. What the agents do appears here as it happens.
      </Empty>
    );
  }
  return <RunList runs={runs.data.slice(0, 8)} now={now} href={(id) => `/?run=${id}`} />;
}

function Part({
  title,
  mark,
  href,
  className,
  children,
}: {
  title: string;
  mark?: "pulse" | "dot" | "warning";
  href: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <section aria-label={title} className={`flex flex-col border-b border-line last:border-b-0 ${className ?? ""}`}>
      <div className="flex shrink-0 items-center gap-2 px-5 pb-1.5 pt-4">
        {mark && <StatusMark icon={mark} className={mark === "warning" ? "text-coral" : "text-lime"} />}
        <h2 className="text-base font-medium">{title}</h2>
        <Link
          href={href}
          aria-label={`${title}: view all`}
          className="ml-auto flex items-center gap-1.5 rounded text-sm text-ivory-soft hover:text-ivory"
        >
          View all
          <ArrowRight className="size-3.5" aria-hidden="true" />
        </Link>
      </div>
      <div className="min-h-0 overflow-y-auto px-5 pb-4 pt-1">{children}</div>
    </section>
  );
}

/** The panel can be made wider or narrower by dragging its edge, or with the arrow keys. */
export function ResizeHandle() {
  const width = useUi((s) => s.panelWidth);
  const setWidth = useUi((s) => s.setPanelWidth);
  const start = useRef<{ x: number; width: number } | null>(null);
  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label="Width of the activity panel"
      aria-valuenow={width}
      aria-valuemin={PANEL.min}
      aria-valuemax={PANEL.max}
      tabIndex={0}
      onPointerDown={(event) => {
        event.currentTarget.setPointerCapture(event.pointerId);
        start.current = { x: event.clientX, width };
      }}
      onPointerMove={(event) => {
        if (start.current) setWidth(start.current.width + start.current.x - event.clientX);
      }}
      onPointerUp={() => (start.current = null)}
      onDoubleClick={() => setWidth(PANEL.initial)}
      onKeyDown={(event) => {
        if (event.key === "ArrowLeft") setWidth(width + 16);
        else if (event.key === "ArrowRight") setWidth(width - 16);
        else if (event.key === "Home") setWidth(PANEL.initial);
        else return;
        event.preventDefault();
      }}
      className="group relative z-10 -mr-1.5 hidden w-1.5 shrink-0 cursor-col-resize touch-none desk:block"
    >
      <span className="absolute inset-y-0 right-0 w-px bg-line-strong transition-colors group-hover:bg-lime group-focus-visible:bg-lime" />
    </div>
  );
}
