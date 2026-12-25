"use client";

import { ChevronDown } from "lucide-react";
import { useState } from "react";
import { AgentGlyph } from "@/components/agents/glyph";
import { RunActions } from "@/components/execution/actions";
import { RunElapsed, TaskBar } from "@/components/execution/progress";
import { RunResult } from "@/components/execution/result";
import { TaskDetail } from "@/components/execution/task-detail";
import { Composer } from "@/features/composer/composer";
import { ApprovalCard } from "@/features/approvals/approval-card";
import { DoubtCard } from "@/features/approvals/doubt";
import { Status } from "@/components/ui/status";
import { useDoubts } from "@/lib/api/queries";
import type { Approval, Run } from "@/lib/api/schemas";
import { isTerminal, isWaiting } from "@/lib/execution";
import { agentLabel } from "@/lib/format";
import { cn } from "@/lib/utils";
import { ModeSwitch } from "./mode-switch";
import type { StageData } from "./use-stage";

/** One execution and nothing else: the plan as steps, the one in progress open, and the result at the end. */
export function FocusView({
  stage,
  onReview,
  onStarted,
}: {
  stage: StageData;
  onReview: (approval: Approval) => void;
  onStarted: (run: Run) => void;
}) {
  const { run, approvals } = stage;
  const waiting = approvals.filter((a) => isWaiting(a));
  const doubts = useDoubts(run?.id ?? "");
  return (
    <div className="mx-auto flex min-h-full max-w-3xl flex-col px-5 pb-12 pt-6 sm:px-8">
      <ModeSwitch className="self-end" />
      {!run ? (
        <div className="flex flex-1 flex-col justify-center gap-8 py-16">
          <h1 className="text-3xl font-normal">Start with an objective</h1>
          <Composer onStarted={onStarted} />
        </div>
      ) : (
        <article className="mt-6 space-y-10">
          <header className="space-y-5">
            <h1 className="whitespace-pre-wrap break-words text-2xl font-normal sm:text-3xl">{run.objective}</h1>
            <div className="flex flex-wrap items-center gap-x-5 gap-y-3 text-sm text-ivory-soft">
              <Status kind="run" value={run.status} />
              <RunElapsed run={run} />
              <span className="ml-auto">
                <RunActions run={run} onResumed={stage.select} />
              </span>
            </div>
            <TaskBar run={run} />
          </header>

          {waiting.length + doubts.length > 0 && (
            <section aria-label="Waiting for a decision" className="space-y-2">
              {waiting.map((approval) => (
                <ApprovalCard key={approval.id} approval={approval} onReview={onReview} />
              ))}
              {doubts.map((doubt) => (
                <DoubtCard key={doubt.id} doubt={doubt} />
              ))}
            </section>
          )}

          <section aria-label="Steps">
            {run.tasks.length === 0 ? (
              <p className="text-ivory-soft">
                {isTerminal(run.status) ? "It ended before there was a plan." : "The Planner is splitting the objective into tasks."}
              </p>
            ) : (
              <ol className="border-t border-line">
                {run.tasks.map((task) => (
                  // The step in progress is open until somebody chooses otherwise.
                  <Step key={task.id} run={run} task={task} />
                ))}
              </ol>
            )}
          </section>

          {isTerminal(run.status) && (
            <section aria-label="Result" className="border-t border-line pt-8">
              <h2 className="mb-5 text-xl font-medium">Result</h2>
              <RunResult run={run} />
              <button
                type="button"
                onClick={() => stage.select(null)}
                className="mt-10 rounded text-base text-lime underline underline-offset-4"
              >
                Start another objective
              </button>
            </section>
          )}
        </article>
      )}
    </div>
  );
}

function Step({ run, task }: { run: Run; task: Run["tasks"][number] }) {
  const [chosen, setChosen] = useState<boolean | null>(null);
  const open = chosen ?? task.status === "running";
  return (
    <li className="border-b border-line">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setChosen(!open)}
        className="flex w-full items-start gap-4 py-4 text-left hover:bg-ivory/[0.02]"
      >
        <AgentGlyph name={task.agent} className="mt-0.5 size-6" />
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-x-3 text-sm text-ivory-mute">
            {agentLabel(task.agent)}
            <Status kind="task" value={task.status} />
          </span>
          <span className={cn("mt-0.5 block text-base", !open && "line-clamp-2")}>{task.instruction}</span>
        </span>
        <ChevronDown className={cn("mt-1 size-4 shrink-0 text-ivory-mute transition-transform", open && "rotate-180")} aria-hidden="true" />
      </button>
      {open && (
        <div className="pb-7 pl-10">
          <TaskDetail task={task} tasks={run.tasks} />
        </div>
      )}
    </li>
  );
}
