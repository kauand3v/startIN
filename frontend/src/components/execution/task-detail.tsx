"use client";

import Link from "next/link";
import { useNow } from "@/hooks/use-now";
import type { Task, ToolCall } from "@/lib/api/schemas";
import { isTaskOver, waitedMs } from "@/lib/execution";
import { agentLabel, formatDuration, formatFull, formatNumber, modelName, plural } from "@/lib/format";
import { AgentGlyph } from "../agents/glyph";
import { Markdown } from "../ui/markdown";
import { Status } from "../ui/status";
import { Data, Facts } from "../ui/surface";
import { Elapsed } from "./progress";
import { Citations } from "./result";

/** One task in full: what it was asked, what it did, with which tools, and what it answered. */
export function TaskDetail({
  task,
  tasks,
  onPickTask,
}: {
  task: Task;
  /** All tasks of the run, to name those it depends on. */
  tasks: Task[];
  onPickTask?: (id: string) => void;
}) {
  const waited = waitedMs(task, useNow(1_000));
  const above = tasks.filter((t) => task.depends_on.includes(t.id));
  const below = tasks.filter((t) => t.depends_on.includes(task.id));
  const link = (t: Task) =>
    onPickTask ? (
      <button
        key={t.id}
        type="button"
        onClick={() => onPickTask(t.id)}
        className="flex max-w-full items-center gap-2 rounded-lg border border-line px-2.5 py-1.5 text-left text-sm hover:border-line-strong"
      >
        <AgentGlyph name={t.agent} className="size-4" />
        <span className="truncate">{t.instruction}</span>
      </button>
    ) : (
      <p key={t.id} className="text-sm">
        {t.instruction}
      </p>
    );

  return (
    <div className="space-y-6">
      <p className="whitespace-pre-wrap break-words text-base">{task.instruction}</p>
      <Facts
        items={[
          ["Status", <Status key="s" kind="task" value={task.status} />],
          ["Agent", agentLabel(task.agent)],
          ["Model", task.model ? modelName(task.model) : isTaskOver(task.status) ? "None" : "–"],
          ["Started", task.reused ? "Kept from the execution this one resumes" : formatFull(task.started_at)],
          ["Took", <Elapsed key="t" item={task} over={isTaskOver(task.status) || !task.started_at} />],
          ...(task.usage ? [["Tokens", `${formatNumber(task.usage.prompt_tokens)} in, ${formatNumber(task.usage.completion_tokens)} out`] as [string, string]] : []),
          ...(waited > 0 ? [["Waited for a person", formatDuration(waited)] as [string, string]] : []),
          ...(task.retry_errors.length > 0 ? [["Attempts", String(task.retry_errors.length + 1)] as [string, string]] : []),
        ]}
      />
      {task.error && (
        <p role="alert" className="break-words rounded-tile border border-danger/40 bg-danger/10 p-3 text-sm">
          {task.error}
        </p>
      )}
      {task.retry_errors.length > 0 && (
        <Block title={`${plural(task.retry_errors.length, "earlier attempt")} failed`}>
          <ul className="list-disc space-y-1 pl-5 text-sm text-ivory-soft">
            {task.retry_errors.map((error, i) => (
              <li key={i} className="break-words">
                {error}
              </li>
            ))}
          </ul>
        </Block>
      )}
      {task.tool_calls.length > 0 && (
        <Block title={plural(task.tool_calls.length, "tool call")}>
          <ul className="space-y-2">
            {task.tool_calls.map((call, i) => (
              <ToolCallRow key={call.id ?? i} call={call} />
            ))}
          </ul>
        </Block>
      )}
      {task.output && (
        <Block title="Output">
          <Markdown text={task.output} citations={task.citations} />
        </Block>
      )}
      {task.citations.length > 0 && <Citations citations={task.citations} />}
      {(above.length > 0 || below.length > 0) && (
        <div className="grid gap-5 sm:grid-cols-2">
          {above.length > 0 && (
            <Block title="Uses the output of">
              <div className="space-y-2">{above.map(link)}</div>
            </Block>
          )}
          {below.length > 0 && (
            <Block title="Is used by">
              <div className="space-y-2">{below.map(link)}</div>
            </Block>
          )}
        </div>
      )}
    </div>
  );
}

export function Block({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <h3 className="mb-2 text-sm font-medium text-ivory-soft">{title}</h3>
      {children}
    </div>
  );
}

export function ToolCallRow({ call }: { call: ToolCall }) {
  const took =
    call.started_at && call.finished_at
      ? new Date(call.finished_at).getTime() - new Date(call.started_at).getTime()
      : null;
  return (
    <li className="rounded-tile border border-line">
      <details className="group">
        <summary className="flex cursor-pointer list-none flex-wrap items-center gap-x-4 gap-y-1 px-3 py-2.5 text-sm [&::-webkit-details-marker]:hidden">
          <span className="font-medium">{call.tool}</span>
          <Status kind="tool" value={call.status} />
          <span className="ml-auto text-xs text-ivory-mute">
            {took !== null && call.status !== "pending_approval" ? formatDuration(took) : null}
          </span>
          <span className="text-xs text-ivory-mute underline underline-offset-2">
            <span className="group-open:hidden">Show</span>
            <span className="hidden group-open:inline">Hide</span>
          </span>
        </summary>
        <div className="space-y-3 border-t border-line p-3">
          <div>
            <p className="mb-1 text-xs text-ivory-mute">Received</p>
            {call.arguments_withheld ? (
              <p className="text-sm text-ivory-soft">Not recorded: the Guardian blocked these values.</p>
            ) : (
              <Data value={call.arguments ?? {}} />
            )}
          </div>
          {(call.result !== null || call.result_withheld) && (
            <div>
              <p className="mb-1 text-xs text-ivory-mute">Answered</p>
              {call.result_withheld ? (
                <p className="text-sm text-ivory-soft">The tool ran, but the Guardian kept its answer from the model.</p>
              ) : (
                <Data value={call.result} />
              )}
            </div>
          )}
          {call.error && <p className="break-words text-sm text-danger">{call.error}</p>}
          {call.reused && <p className="text-sm text-ivory-soft">Done by the execution this one resumes, and not done again.</p>}
          {call.approval_id && (
            <Link href={`/governance?approval=${call.approval_id}`} className="text-sm text-lime underline underline-offset-2">
              See the approval
            </Link>
          )}
        </div>
      </details>
    </li>
  );
}
