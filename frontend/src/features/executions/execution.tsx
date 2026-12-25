"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo } from "react";
import { AgentGlyph } from "@/components/agents/glyph";
import { RunActions } from "@/components/execution/actions";
import { ActivityList } from "@/components/execution/activity-list";
import { Elapsed, RunElapsed, TaskBar } from "@/components/execution/progress";
import { RunResult } from "@/components/execution/result";
import { TaskDetail } from "@/components/execution/task-detail";
import { Timeline } from "@/components/execution/timeline";
import { Page } from "@/components/shell/page";
import { Button } from "@/components/ui/button";
import { Empty, ErrorNote, SkeletonRows } from "@/components/ui/feedback";
import { Sheet, useDialogFor } from "@/components/ui/overlay";
import { Status } from "@/components/ui/status";
import { Data, Facts, Tabs } from "@/components/ui/surface";
import { ApprovalDialog } from "@/features/approvals/approval-dialog";
import { ApprovalRow } from "@/features/approvals/approval-row";
import { DoubtCard } from "@/features/approvals/doubt";
import { useNow } from "@/hooks/use-now";
import { useQueryState } from "@/hooks/use-query-state";
import { activityOf } from "@/lib/activity";
import { ApiError } from "@/lib/api/client";
import { useApprovals, useDoubts, useRun, useSelf, useTrace, useWorkspace } from "@/lib/api/queries";
import type { Approval, Run } from "@/lib/api/schemas";
import { isTaskOver, isTerminal, progressOf, waitedMs } from "@/lib/execution";
import { actorLabel, agentLabel, formatCost, formatDuration, formatFull, formatNumber, modelName, plural, sentence } from "@/lib/format";

export function Execution({ id }: { id: string }) {
  const query = useRun(id);
  if (query.data) return <Loaded run={query.data} />;
  return (
    <Page title="Execution">
      {query.error instanceof ApiError && query.error.status === 404 ? (
        <Empty
          title="There is no such execution"
          action={
            <Button asChild>
              <Link href="/executions">See all executions</Link>
            </Button>
          }
        >
          It may belong to another workspace, or the address may be incomplete.
        </Empty>
      ) : query.error ? (
        <ErrorNote error={query.error} retry={() => void query.refetch()} />
      ) : (
        <SkeletonRows rows={8} />
      )}
    </Page>
  );
}

function Loaded({ run }: { run: Run }) {
  const router = useRouter();
  const [tab, setTab] = useQueryState("tab", "result");
  const [taskId, setTask] = useQueryState("task");
  const trace = useTrace(run);
  const all = useApprovals();
  const toolsOn = useWorkspace().data?.features.tools ?? false;
  const approvals = useMemo(() => (all.data ?? []).filter((a) => a.run_id === run.id), [all.data, run.id]);
  const activity = useMemo(() => activityOf(run, trace.data, approvals), [run, trace.data, approvals]);
  const review = useDialogFor<Approval>();
  const task = run.tasks.find((t) => t.id === taskId);
  const progress = progressOf(run);
  const waiting = approvals.filter((a) => a.status === "pending");
  const doubts = useDoubts(run.id);

  return (
    <Page
      title={<span className="line-clamp-4 text-2xl">{run.objective}</span>}
      lead={
        <span className="flex flex-wrap items-center gap-x-5 gap-y-1 text-base">
          <Status kind="run" value={run.status} className="text-base" />
          <span className="text-ivory-mute">
            <RunElapsed run={run} />
          </span>
          {progress.total > 0 && (
            <span className="text-ivory-mute">
              {progress.succeeded} of {plural(progress.total, "task")} done
              {progress.failed > 0 && `, ${progress.failed} failed`}
              {progress.skipped > 0 && `, ${progress.skipped} skipped`}
            </span>
          )}
        </span>
      }
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <Button asChild size="sm" variant="ghost">
            <Link href="/executions">
              <ArrowLeft className="size-3.5" aria-hidden="true" />
              All executions
            </Link>
          </Button>
          <Button asChild size="sm">
            <Link href={`/orchestration?run=${run.id}`}>See the graph</Link>
          </Button>
          <RunActions run={run} onResumed={(next) => router.push(`/executions/${next}`)} />
        </div>
      }
    >
      <TaskBar run={run} className="mb-8" />
      {waiting.length > 0 && (
        <p className="mb-6 flex flex-wrap items-center gap-3 rounded-tile border border-amber/50 bg-amber/10 px-4 py-3 text-sm">
          {plural(waiting.length, "tool call")} {waiting.length === 1 ? "waits" : "wait"} for a decision.
          <button type="button" onClick={() => setTab("approvals")} className="text-lime underline underline-offset-2">
            See the approvals
          </button>
        </p>
      )}
      {doubts.length > 0 && (
        <section aria-label="Needs checking" className="mb-6 max-w-2xl space-y-2">
          {doubts.map((doubt) => (
            <DoubtCard key={doubt.id} doubt={doubt} />
          ))}
        </section>
      )}
      <Tabs
        label="About this execution"
        value={tab}
        onChange={setTab}
        tabs={[
          { value: "result", label: "Result", content: <div className="max-w-3xl"><RunResult run={run} /></div> },
          { value: "tasks", label: "Tasks", count: run.tasks.length, content: <Tasks run={run} onPick={setTask} /> },
          {
            value: "timeline",
            label: "Timeline",
            content: trace.error && !trace.data ? (
              <ErrorNote error={trace.error} retry={() => void trace.refetch()} />
            ) : trace.isPending ? (
              <SkeletonRows />
            ) : (
              <Timeline run={run} trace={trace.data} taskId={task?.id} />
            ),
          },
          {
            value: "activity",
            label: "Activity",
            content: (
              <div className="max-w-2xl">
                <ActivityList
                  items={activity}
                  onPick={(item) => {
                    const approval = approvals.find((a) => a.id === item.approvalId);
                    if (approval) review.show(approval);
                    else if (item.taskId) setTask(item.taskId);
                  }}
                />
              </div>
            ),
          },
          {
            value: "approvals",
            label: "Approvals",
            count: approvals.length,
            content: !toolsOn ? (
              <p className="text-ivory-soft">Tools are turned off on this server, so nothing asks for approval.</p>
            ) : all.error && !all.data ? (
              <ErrorNote error={all.error} retry={() => void all.refetch()} />
            ) : approvals.length === 0 ? (
              <p className="text-ivory-soft">No tool call of this execution needed approval.</p>
            ) : (
              <ul>
                {approvals.map((approval) => (
                  <ApprovalRow key={approval.id} approval={approval} onOpen={review.show} />
                ))}
              </ul>
            ),
          },
          { value: "record", label: "Record", content: <Record run={run} /> },
        ]}
      />
      <Sheet
        open={task !== undefined}
        onOpenChange={(open) => !open && setTask(null)}
        title={task ? agentLabel(task.agent) : "Task"}
        description="A task of this execution"
      >
        {task && <TaskDetail task={task} tasks={run.tasks} onPickTask={setTask} />}
      </Sheet>
      <ApprovalDialog
        approval={approvals.find((a) => a.id === review.subject?.id) ?? review.subject}
        open={review.open}
        onOpenChange={review.setOpen}
      />
    </Page>
  );
}

/** The tasks in the order they can run, each under the ones it waits for. */
function Tasks({ run, onPick }: { run: Run; onPick: (id: string) => void }) {
  const depth = useMemo(() => {
    const byId = new Map(run.tasks.map((t) => [t.id, t]));
    const known = new Map<string, number>();
    const of = (id: string, seen: string[]): number => {
      const cached = known.get(id);
      if (cached !== undefined) return cached;
      const above = (byId.get(id)?.depends_on ?? []).filter((d) => byId.has(d) && !seen.includes(d));
      const value = above.length === 0 ? 0 : 1 + Math.max(...above.map((d) => of(d, [...seen, id])));
      known.set(id, value);
      return value;
    };
    for (const task of run.tasks) of(task.id, []);
    return known;
  }, [run.tasks]);
  if (run.tasks.length === 0) {
    return <p className="text-ivory-soft">{isTerminal(run.status) ? "It ended before there was a plan." : "The Planner is writing the plan."}</p>;
  }
  const names = new Map(run.tasks.map((t, i) => [t.id, i + 1]));
  const sorted = [...run.tasks].sort((a, b) => (depth.get(a.id) ?? 0) - (depth.get(b.id) ?? 0));
  return (
    <ul>
      {sorted.map((task) => {
        const level = depth.get(task.id) ?? 0;
        return (
          <li key={task.id} className="border-b border-line" style={{ paddingLeft: `${Math.min(level, 5) * 1.5}rem` }}>
            <button type="button" onClick={() => onPick(task.id)} className="flex w-full gap-4 py-4 text-left hover:bg-ivory/[0.03]">
              <AgentGlyph name={task.agent} className="mt-0.5 size-6" />
              <span className="min-w-0 flex-1">
                <span className="flex flex-wrap items-center gap-x-4 gap-y-0.5 text-sm">
                  <span className="text-ivory-soft">{agentLabel(task.agent)}</span>
                  <Status kind="task" value={task.status} />
                  {task.depends_on.length > 0 && (
                    <span className="text-ivory-mute">
                      After {task.depends_on.map((id) => `task ${names.get(id) ?? id}`).join(", ")}
                    </span>
                  )}
                </span>
                <span className="mt-0.5 block text-base">
                  <span className="mr-2 text-ivory-mute">{names.get(task.id)}</span>
                  {task.instruction}
                </span>
                {task.error && <span className="mt-1 block break-words text-sm text-danger">{task.error}</span>}
              </span>
              <span className="tabular shrink-0 text-sm text-ivory-mute">
                {task.started_at && <Elapsed item={task} over={isTaskOver(task.status)} />}
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

function Record({ run }: { run: Run }) {
  const self = useSelf();
  const waited = waitedMs(run, useNow(1_000));
  const models = [...new Set([...run.tasks.map((t) => t.model), run.review?.model].filter((m): m is string => Boolean(m)))];
  return (
    <div className="max-w-3xl space-y-8">
      <Facts
        items={[
          ["Id", <span key="i" className="font-mono text-xs">{run.id}</span>],
          ["Started", formatFull(run.created_at)],
          ["Ended", run.finished_at ? formatFull(run.finished_at) : "Still in progress"],
          ...(waited > 0 ? [["Waited for a person", formatDuration(waited)] as [string, string]] : []),
          ["Started by", sentence(actorLabel(run.created_by, self))],
          ...(run.conversation_id
            ? [
                [
                  "Conversation",
                  <Link key="c" href={`/workspace?conversation=${run.conversation_id}`} className="text-lime underline underline-offset-2">
                    Open it
                  </Link>,
                ] as [string, React.ReactNode],
              ]
            : []),
          ...(run.resumed_from
            ? [
                [
                  "Resumes",
                  <Link key="p" href={`/executions/${run.resumed_from}`} className="text-lime underline underline-offset-2">
                    The execution before it
                  </Link>,
                ] as [string, React.ReactNode],
              ]
            : []),
          ...(run.resumed_by
            ? [
                [
                  "Resumed by",
                  <Link key="n" href={`/executions/${run.resumed_by}`} className="text-lime underline underline-offset-2">
                    The execution after it
                  </Link>,
                ] as [string, React.ReactNode],
              ]
            : []),
          ["Models", models.length ? models.map(modelName).join(", ") : "None recorded"],
          [
            "Tokens",
            run.usage
              ? `${formatNumber(run.usage.prompt_tokens)} in, ${formatNumber(run.usage.completion_tokens)} out`
              : "Not recorded",
          ],
          [
            "Cost",
            run.cost
              ? `${formatCost(run.cost.amount, run.cost.currency)}${run.cost.unpriced_calls > 0 ? `, and ${plural(run.cost.unpriced_calls, "model call")} without a price` : ""}`
              : "Not recorded",
          ],
          ...(run.trace_id ? [["Trace", <span key="t" className="font-mono text-xs">{run.trace_id}</span>] as [string, React.ReactNode]] : []),
        ]}
      />
      <details>
        <summary className="cursor-pointer text-sm text-ivory-soft hover:text-ivory">The full record, as the backend sent it</summary>
        <Data value={run} className="mt-3" />
      </details>
    </div>
  );
}
