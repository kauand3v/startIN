"use client";

import Link from "next/link";
import dynamic from "next/dynamic";
import { useState } from "react";
import { RunActions } from "@/components/execution/actions";
import { RunElapsed } from "@/components/execution/progress";
import { RunResult, ReviewNote } from "@/components/execution/result";
import { TaskDetail } from "@/components/execution/task-detail";
import { Timeline } from "@/components/execution/timeline";
import { Button } from "@/components/ui/button";
import { Empty, ErrorNote, SkeletonRows } from "@/components/ui/feedback";
import { Segmented, Select } from "@/components/ui/field";
import { Sheet, useDialogFor } from "@/components/ui/overlay";
import { Status } from "@/components/ui/status";
import { ApprovalDialog } from "@/features/approvals/approval-dialog";
import { useStage } from "@/features/command/use-stage";
import { useRuns } from "@/lib/api/queries";
import type { Approval } from "@/lib/api/schemas";
import { agentLabel, formatDateTime } from "@/lib/format";
import { statusInfo } from "@/lib/status";

const RunGraph = dynamic(() => import("./graph").then((m) => m.RunGraph), {
  ssr: false,
  loading: () => <SkeletonRows rows={6} className="p-8" />,
});

export function Orchestration() {
  const stage = useStage();
  const runs = useRuns();
  const [view, setView] = useState<"graph" | "timeline">("graph");
  const [selected, setSelected] = useState<string | null>(null);
  const review = useDialogFor<Approval>();
  const { run, approvals, trace } = stage;

  const pick = (id: string | null) => {
    const approval = approvals.find((a) => a.id === id);
    if (approval) review.show(approval);
    else setSelected(id);
  };
  const task = run?.tasks.find((t) => t.id === selected);
  const latest = runs.data?.[0];

  return (
    <div className="flex h-full min-h-[36rem] flex-col">
      <header className="flex flex-wrap items-center gap-x-5 gap-y-3 border-b border-line px-5 py-4 sm:px-8">
        <h1 className="text-xl font-medium">Orchestration</h1>
        {runs.data && runs.data.length > 0 && (
          <Select
            aria-label="Execution"
            value={stage.id ?? ""}
            onChange={(event) => {
              setSelected(null);
              stage.select(event.target.value || null);
            }}
            className="w-full sm:w-96"
          >
            <option value="">Choose an execution</option>
            {stage.id && !runs.data.some((r) => r.id === stage.id) && <option value={stage.id}>{run?.objective ?? stage.id}</option>}
            {runs.data.map((item) => (
              <option key={item.id} value={item.id}>
                {item.objective.slice(0, 80)} ({statusInfo("run", item.status).label.toLowerCase()}, {formatDateTime(item.created_at)})
              </option>
            ))}
          </Select>
        )}
        {run && (
          <>
            <Status kind="run" value={run.status} />
            <span className="text-sm text-ivory-mute">
              <RunElapsed run={run} />
            </span>
            <span className="ml-auto flex flex-wrap items-center gap-3">
              <RunActions run={run} onResumed={stage.select} />
              <Segmented
                label="Show as"
                value={view}
                onChange={setView}
                options={[
                  { value: "graph", label: "Graph" },
                  { value: "timeline", label: "Timeline" },
                ]}
              />
            </span>
          </>
        )}
      </header>

      <div className="relative min-h-0 flex-1">
        {stage.id !== null && !run ? (
          stage.runQuery.error ? (
            <ErrorNote error={stage.runQuery.error} retry={() => void stage.runQuery.refetch()} className="px-8" />
          ) : (
            <SkeletonRows rows={6} className="p-8" />
          )
        ) : !run ? (
          <Empty
            title={latest ? "Choose an execution to see how it was put together" : "Nothing was orchestrated yet"}
            className="px-8 py-16"
            action={
              latest ? (
                <Button variant="ivory" onClick={() => stage.select(latest.id)}>
                  Show the latest one
                </Button>
              ) : (
                <Button asChild variant="ivory">
                  <Link href="/">Write an objective</Link>
                </Button>
              )
            }
          >
            The Planner splits an objective into tasks and says which ones depend on others. The graph shows that plan as it is carried out.
          </Empty>
        ) : view === "graph" ? (
          <RunGraph run={run} approvals={approvals} selected={selected} onSelect={pick} />
        ) : (
          <div className="h-full overflow-y-auto px-5 py-6 sm:px-8">
            <Timeline run={run} trace={trace} taskId={selected} />
          </div>
        )}
      </div>

      <Sheet
        beside
        className="max-w-md"
        open={selected !== null && run !== undefined}
        onOpenChange={(open) => !open && setSelected(null)}
        title={task ? agentLabel(task.agent) : selected === "planner" ? "The plan" : selected === "reviewer" ? "The review" : "Result"}
        description={task ? "A task of this execution" : run?.objective}
      >
        {run &&
          (task ? (
            <TaskDetail task={task} tasks={run.tasks} onPickTask={setSelected} />
          ) : selected === "planner" ? (
            run.plan ? (
              <ol className="space-y-4">
                {run.plan.tasks.map((planned, i) => (
                  <li key={planned.id} className="flex gap-3">
                    <span className="tabular text-ivory-mute">{i + 1}</span>
                    <button type="button" onClick={() => setSelected(planned.id)} className="text-left hover:text-lime">
                      {planned.instruction}
                      <span className="block text-sm text-ivory-mute">{agentLabel(planned.agent)}</span>
                    </button>
                  </li>
                ))}
              </ol>
            ) : (
              <p className="text-ivory-soft">{run.error ?? "The Planner is still writing it."}</p>
            )
          ) : selected === "reviewer" ? (
            run.review ? <ReviewNote run={run} /> : <p className="text-ivory-soft">The review is in progress.</p>
          ) : (
            <RunResult run={run} />
          ))}
      </Sheet>
      <ApprovalDialog
        approval={approvals.find((a) => a.id === review.subject?.id) ?? review.subject}
        open={review.open}
        onOpenChange={review.setOpen}
      />
    </div>
  );
}
