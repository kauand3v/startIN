import type { Approval, Run, Span, Trace } from "./api/schemas";
import { formatDuration, formatRelative, humanize, plural } from "./format";

/**
 * The activity of a run, read from its record, its trace and its approvals.
 * Every entry stands for something the backend recorded, at the time the
 * backend recorded it. Nothing is made up between two answers.
 */
export type ActivityTone = "neutral" | "good" | "bad" | "wait";

export type Activity = {
  id: string;
  /** When it happened, by the server's clock. */
  at: string;
  /** Who did it: an agent, `system`, or `person` for a decision. */
  who: string;
  title: string;
  detail: string | null;
  tone: ActivityTone;
  /** Still happening. */
  live: boolean;
  taskId: string | null;
  approvalId: string | null;
};

const str = (value: unknown) => (typeof value === "string" ? value : null);
const num = (value: unknown) => (typeof value === "number" ? value : null);

export function activityOf(run: Run, trace: Trace | undefined, approvals: Approval[] = []): Activity[] {
  const spans = trace?.spans ?? [];
  const byId = new Map(spans.map((span) => [span.span_id, span]));
  const items: Activity[] = [
    entry({
      id: "created",
      at: run.created_at,
      who: "system",
      title: run.resumed_from ? "Execution resumed" : "Objective received",
      detail: run.resumed_from ? "Finished tasks are kept" : null,
    }),
  ];
  const started = new Set<string>();
  for (const span of spans) {
    const task = taskOf(span, byId);
    items.push(...fromSpan(run, span, task, span.name === "task" && started.has(task?.id ?? "")));
    if (span.name === "task" && task) started.add(task.id);
  }
  for (const approval of approvals) {
    if (approval.run_id === run.id) items.push(...fromApproval(approval));
  }
  if (run.finished_at) items.push(ending(run, run.finished_at));

  // Newest first. Same time: the later step of the run first.
  return items
    .map((item, index) => ({ item, index, time: new Date(item.at).getTime() }))
    .sort((a, b) => b.time - a.time || b.index - a.index)
    .map(({ item }) => item);
}

function entry(item: Partial<Activity> & Pick<Activity, "id" | "at" | "who" | "title">): Activity {
  return { detail: null, tone: "neutral", live: false, taskId: null, approvalId: null, ...item };
}

/** The task a step belongs to: the closest `task` span above it. */
function taskOf(span: Span, byId: Map<string, Span>): { id: string; agent: string } | null {
  let current: Span | undefined = span;
  for (let depth = 0; current && depth < 20; depth += 1) {
    if (current.name === "task") {
      const id = str(current.attributes.task_id);
      const agent = str(current.attributes.agent);
      return id && agent ? { id, agent } : null;
    }
    current = current.parent_id ? byId.get(current.parent_id) : undefined;
  }
  return null;
}

/** `again`: the task was started before, in this run, and goes on after a person decided or checked something. */
function fromSpan(run: Run, span: Span, task: { id: string; agent: string } | null, again: boolean): Activity[] {
  const { span_id: id, attributes: a, error, started_at, finished_at } = span;
  const over = finished_at !== null;
  const failed = span.status === "error";
  const took = over && span.duration_ms !== null ? formatDuration(span.duration_ms) : null;
  const base = { taskId: task?.id ?? null };

  switch (span.name) {
    case "plan": {
      const tasks = num(a.tasks) ?? 0;
      if (a.mode === "resumed") {
        return [entry({ id, at: started_at, who: "planner", title: "Kept the original plan", detail: plural(tasks, "task") })];
      }
      if (!over) return [entry({ id, at: started_at, who: "planner", title: "Writing the plan", live: true })];
      return [
        failed
          ? entry({ id, at: finished_at, who: "planner", title: "Could not write a plan", detail: error, tone: "bad" })
          : entry({ id, at: finished_at, who: "planner", title: `Planned ${plural(tasks, "task")}`, detail: took }),
      ];
    }
    case "images":
      return over
        ? [entry({ id, at: finished_at, who: "system", title: `Read ${plural(num(a.count) ?? 0, "image")}`, detail: error, tone: failed ? "bad" : "neutral" })]
        : [entry({ id, at: started_at, who: "system", title: "Reading the images", live: true })];
    case "task": {
      const agent = task?.agent ?? "system";
      const record = run.tasks.find((t) => t.id === task?.id);
      const items = [
        entry({ ...base, id: `${id}:start`, at: started_at, who: agent, title: again ? "Went on with a task" : "Started a task", detail: record?.instruction ?? null, live: !over }),
      ];
      // One that stopped for a person did not finish: what it asked for is listed instead.
      if (over && a.status !== "waiting") {
        const attempts = (record?.retry_errors.length ?? 0) + 1;
        items.push(
          failed
            ? entry({ ...base, id: `${id}:end`, at: finished_at, who: agent, title: "Task failed", detail: error, tone: "bad" })
            : entry({
                ...base,
                id: `${id}:end`,
                at: finished_at,
                who: agent,
                title: "Finished a task",
                detail: [took, attempts > 1 ? `${attempts} attempts` : null].filter(Boolean).join(", ") || null,
                tone: "good",
              }),
        );
      }
      return items;
    }
    case "tool.call": {
      const tool = str(a.tool) ?? "a tool";
      const status = str(a.status);
      const who = task?.agent ?? "system";
      if (a.replayed === true) return []; // Its answer was read from the record. The call itself is listed where it was made.
      if (!over) return [entry({ ...base, id, at: started_at, who, title: `Using ${tool}`, live: true })];
      if (status === "unknown") return [entry({ ...base, id, at: finished_at, who, title: `Nobody knows whether ${tool} acted`, detail: error, tone: "bad" })];
      if (status === "pending_approval") {
        return [entry({ ...base, id, at: finished_at, who, title: `Asked to use ${tool}`, detail: "Waiting for a person", tone: "wait", approvalId: str(a.approval_id) })];
      }
      if (status === "denied") return [entry({ ...base, id, at: finished_at, who, title: `Was refused ${tool}`, detail: error, tone: "bad" })];
      if (failed) return [entry({ ...base, id, at: finished_at, who, title: `${tool} failed`, detail: error, tone: "bad" })];
      return [entry({ ...base, id, at: finished_at, who, title: `Used ${tool}`, detail: took })];
    }
    case "retrieval.search": {
      const who = task?.agent ?? "system";
      if (!over) return [entry({ ...base, id, at: started_at, who, title: "Searching documents", live: true })];
      return [
        failed
          ? entry({ ...base, id, at: finished_at, who, title: "Document search failed", detail: error, tone: "bad" })
          : entry({ ...base, id, at: finished_at, who, title: "Searched documents", detail: plural(num(a.results) ?? 0, "passage") }),
      ];
    }
    case "llm.chat": {
      // One line per answer would bury the rest: only fallbacks and failures are news.
      const model = str(a.model) ?? "The model";
      const who = task?.agent ?? (run.plan === null ? "planner" : "system");
      if (failed) return [entry({ ...base, id, at: finished_at ?? started_at, who, title: `${model} did not answer`, detail: error, tone: "bad" })];
      if (a.fallback === true && over) return [entry({ ...base, id, at: finished_at, who, title: `Switched to ${model}`, detail: "Its first model failed" })];
      return [];
    }
    case "review": {
      if (!over) return [entry({ id, at: started_at, who: "reviewer", title: "Reviewing the result", live: true })];
      if (failed) return [entry({ id, at: finished_at, who: "reviewer", title: "Could not review the result", detail: error, tone: "bad" })];
      return [
        entry({
          id,
          at: finished_at,
          who: "reviewer",
          title: a.approved === false ? "Raised issues with the result" : "Accepted the result",
          detail: took,
          tone: a.approved === false ? "wait" : "good",
        }),
      ];
    }
    default:
      return [];
  }
}

const DECISIONS: Record<string, [title: (tool: string) => string, tone: ActivityTone]> = {
  approved: [(tool) => `Approved ${tool}`, "good"],
  rejected: [(tool) => `Denied ${tool}`, "bad"],
  revoked: [(tool) => `Revoked ${tool}`, "bad"],
  executed: [(tool) => `Approved ${tool}`, "good"],
  failed: [(tool) => `Approved ${tool}`, "good"],
};

function fromApproval(approval: Approval): Activity[] {
  const base = { taskId: approval.task_id, approvalId: approval.id };
  const items: Activity[] = [];
  const decision = DECISIONS[approval.status];
  if (decision && approval.decided_at) {
    items.push(
      entry({ ...base, id: `${approval.id}:decided`, at: approval.decided_at, who: "person", title: decision[0](approval.tool), detail: approval.reason, tone: decision[1] }),
    );
  }
  if (approval.finished_at && approval.status === "executed") {
    items.push(entry({ ...base, id: `${approval.id}:ran`, at: approval.finished_at, who: approval.agent ?? "system", title: `${approval.tool} ran`, tone: "good" }));
  }
  if (approval.finished_at && approval.outcome_unknown) {
    items.push(entry({ ...base, id: `${approval.id}:ran`, at: approval.finished_at, who: approval.agent ?? "system", title: `Nobody knows whether ${approval.tool} acted`, detail: "It needs checking", tone: "bad" }));
  } else if (approval.finished_at && approval.status === "failed") {
    items.push(entry({ ...base, id: `${approval.id}:ran`, at: approval.finished_at, who: approval.agent ?? "system", title: `${approval.tool} failed`, detail: approval.error, tone: "bad" }));
  }
  if (approval.status === "expired" && approval.expires_at) {
    items.push(entry({ ...base, id: `${approval.id}:expired`, at: approval.expires_at, who: "system", title: `The request to use ${approval.tool} expired`, tone: "bad" }));
  }
  return items;
}

function ending(run: Run, at: string): Activity {
  const base = { id: "finished", at, who: "system" };
  if (run.status === "completed") return entry({ ...base, title: "Execution completed", tone: "good" });
  if (run.status === "cancelled") return entry({ ...base, title: "Execution cancelled", detail: run.error });
  if (run.status === "failed") return entry({ ...base, title: "Execution failed", detail: run.error, tone: "bad" });
  return entry({ ...base, title: `Execution ${humanize(run.status).toLowerCase()}` });
}

/** "Expires in 23 h", or that it did. */
export function expiryText(approval: Pick<Approval, "expires_at">, now: number): string | null {
  if (!approval.expires_at) return null;
  return new Date(approval.expires_at).getTime() > now
    ? `Expires ${formatRelative(approval.expires_at, now)}`
    : "Expired";
}
