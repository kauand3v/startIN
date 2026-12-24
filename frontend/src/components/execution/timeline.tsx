"use client";

import { useMemo, useState } from "react";
import { AgentGlyph } from "@/components/agents/glyph";
import { useNow } from "@/hooks/use-now";
import type { Run, Span, Trace } from "@/lib/api/schemas";
import { isTerminal } from "@/lib/execution";
import { agentLabel, formatDuration, humanize } from "@/lib/format";
import { cn } from "@/lib/utils";
import { Data } from "../ui/surface";

type Row = { span: Span; depth: number; agent: string | null; label: string };

const LABELS: Record<string, string> = {
  run: "Execution",
  plan: "Plan",
  images: "Read images",
  review: "Review",
  "retrieval.search": "Search documents",
};

function labelOf(span: Span, run: Run): string {
  const a = span.attributes;
  if (span.name === "task") return run.tasks.find((t) => t.id === a.task_id)?.instruction ?? String(a.task_id ?? "Task");
  if (span.name === "tool.call") return `Tool ${String(a.tool ?? "")}`;
  if (span.name === "llm.chat") return `Model ${String(a.model ?? "")}${a.cache_hit === true ? ", from the cache" : ""}`;
  return LABELS[span.name] ?? humanize(span.name);
}

/** The steps in the order they started, each under the one it is part of. */
export function rows(spans: Span[], run: Run): Row[] {
  const children = new Map<string | null, Span[]>();
  const ids = new Set(spans.map((s) => s.span_id));
  for (const span of spans) {
    const parent = span.parent_id && ids.has(span.parent_id) ? span.parent_id : null;
    children.set(parent, [...(children.get(parent) ?? []), span]);
  }
  const out: Row[] = [];
  const walk = (parent: string | null, depth: number, agent: string | null) => {
    const list = [...(children.get(parent) ?? [])].sort((a, b) => a.started_at.localeCompare(b.started_at));
    for (const span of list) {
      const own =
        span.name === "task" ? String(span.attributes.agent ?? "") || null
        : span.name === "plan" ? "planner"
        : span.name === "review" ? "reviewer"
        : agent;
      out.push({ span, depth, agent: own, label: labelOf(span, run) });
      walk(span.span_id, depth + 1, own);
    }
  };
  walk(null, 0, null);
  return out;
}

/** Every step the backend traced, over time. A step still open grows until it ends. */
export function Timeline({
  run,
  trace,
  taskId,
  onPickTask,
}: {
  run: Run;
  trace: Trace | undefined;
  taskId?: string | null;
  onPickTask?: (id: string) => void;
}) {
  const over = isTerminal(run.status);
  const now = useNow(over ? 60_000 : 500);
  const [open, setOpen] = useState<string | null>(null);
  const list = useMemo(() => rows(trace?.spans ?? [], run), [trace, run]);
  if (list.length === 0) return <p className="py-6 text-ivory-soft">No step was traced yet.</p>;

  const start = Math.min(...list.map((r) => new Date(r.span.started_at).getTime()));
  const end = Math.max(
    ...list.map((r) => (r.span.finished_at ? new Date(r.span.finished_at).getTime() : now)),
    start + 1,
  );
  const width = end - start;

  return (
    <div className="overflow-x-auto">
      <div className="min-w-[36rem]">
        <div className="grid grid-cols-[minmax(13rem,2fr)_3fr_4.5rem] items-end gap-4 border-b border-line pb-2 text-xs text-ivory-mute">
          <span>Step</span>
          <span className="flex justify-between">
            <span>0</span>
            <span>{formatDuration(width / 2)}</span>
            <span>{formatDuration(width)}</span>
          </span>
          <span className="text-right">Took</span>
        </div>
        <ul>
          {list.map(({ span, depth, agent, label }) => {
            const from = new Date(span.started_at).getTime() - start;
            const to = (span.finished_at ? new Date(span.finished_at).getTime() : now) - start;
            const failed = span.status === "error";
            const task = span.name === "task" ? String(span.attributes.task_id ?? "") : null;
            const expanded = open === span.span_id;
            return (
              <li key={span.span_id} className="border-b border-line">
                <button
                  type="button"
                  aria-expanded={expanded}
                  onClick={() => {
                    setOpen(expanded ? null : span.span_id);
                    if (task && !expanded) onPickTask?.(task);
                  }}
                  className={cn(
                    "grid w-full grid-cols-[minmax(13rem,2fr)_3fr_4.5rem] items-center gap-4 py-2 text-left text-sm hover:bg-ivory/[0.03]",
                    task && task === taskId && "bg-ivory/[0.05]",
                  )}
                >
                  <span className="flex min-w-0 items-center gap-2" style={{ paddingLeft: depth * 16 }}>
                    {agent && (span.name === "task" || span.name === "plan" || span.name === "review") && (
                      <AgentGlyph name={agent} className="size-4" />
                    )}
                    <span className={cn("truncate", depth > 1 && "text-ivory-soft")}>{label}</span>
                  </span>
                  <span className="relative block h-4">
                    <span
                      className={cn(
                        "absolute top-1/2 h-2 min-w-[3px] -translate-y-1/2 rounded-full",
                        failed ? "bg-danger" : span.name === "task" || depth === 0 ? "bg-lime" : "bg-ivory/45",
                        !span.finished_at && "animate-breathe",
                      )}
                      style={{ left: `${(from / width) * 100}%`, width: `${Math.max(0, ((to - from) / width) * 100)}%` }}
                    />
                  </span>
                  <span className="tabular text-right text-ivory-mute">
                    {span.finished_at ? formatDuration(span.duration_ms) : over ? "–" : formatDuration(to - from)}
                  </span>
                </button>
                {expanded && (
                  <div className="space-y-2 pb-4 pl-4">
                    {agent && <p className="text-sm text-ivory-soft">{agentLabel(agent)}</p>}
                    {span.error && <p className="break-words text-sm text-danger">{span.error}</p>}
                    <Data value={span.attributes} />
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}
