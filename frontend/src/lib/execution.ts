import type { Approval, Run, Task, WorkspaceAgent } from "./api/schemas";

/**
 * What an execution's record says, in the terms the interface uses. Pure
 * functions: every value on screen can be traced to a field of the backend.
 */

/** Run statuses that will not change again. A status that is not listed is treated as still open. */
const TERMINAL = new Set(["completed", "failed", "cancelled"]);
const ACTIVE = new Set(["planning", "running", "reviewing", "waiting"]);

export const isTerminal = (status: string) => TERMINAL.has(status);
export const isActive = (status: string) => ACTIVE.has(status);

export const isTaskOver = (status: string) => ["succeeded", "failed", "skipped"].includes(status);

/** Tool calls that stopped at a request for approval. */
export const heldCalls = (task: Task) => task.tool_calls.filter((call) => call.status === "pending_approval");

export type Progress = {
  total: number;
  succeeded: number;
  running: number;
  failed: number;
  skipped: number;
  waiting: number;
  /** Finished tasks out of all of them, 0 to 100. Null while there is no plan. */
  percent: number | null;
};

export function progressOf(run: Run): Progress {
  const count = (...statuses: string[]) => run.tasks.filter((t) => statuses.includes(t.status)).length;
  const total = run.tasks.length;
  const succeeded = count("succeeded");
  const failed = count("failed");
  const skipped = count("skipped");
  return {
    total,
    succeeded,
    failed,
    skipped,
    running: count("running"),
    waiting: count("pending", "waiting"),
    percent: total === 0 ? null : Math.round(((succeeded + failed + skipped) / total) * 100),
  };
}

/** idle: nothing to do. queued: has a task that has not started. held: a tool call waits for a person. */
export type AgentPhase = "idle" | "queued" | "working" | "held" | "done" | "failed";

export type AgentState = {
  phase: AgentPhase;
  /** One line saying what it is doing, from the run. */
  line: string;
  /** Its tasks in this run. */
  tasks: Task[];
};

const clip = (text: string, max = 72) => {
  const line = text.replace(/\s+/g, " ").trim();
  return line.length <= max ? line : `${line.slice(0, max - 1).trimEnd()}…`;
};

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** What each agent is doing in the run. Without a run, everyone is idle. */
export function agentStates(
  agents: Pick<WorkspaceAgent, "name">[],
  run: Run | undefined,
  approvals: Approval[] = [],
): Map<string, AgentState> {
  const states = new Map<string, AgentState>();
  for (const { name } of agents) states.set(name, stateOf(name, run, approvals));
  // An agent of a past run that the workspace no longer has still did its work.
  for (const task of run?.tasks ?? []) {
    if (!states.has(task.agent)) states.set(task.agent, stateOf(task.agent, run, approvals));
  }
  return states;
}

function stateOf(name: string, run: Run | undefined, approvals: Approval[]): AgentState {
  if (!run) return { phase: "idle", line: "Idle", tasks: [] };
  if (name === "planner") return planner(run);
  if (name === "reviewer") return reviewer(run);
  if (name === "guardian") return guardian(run);

  const tasks = run.tasks.filter((task) => task.agent === name);
  const state = (phase: AgentPhase, line: string): AgentState => ({ phase, line, tasks });
  if (tasks.length === 0) {
    if (run.status === "planning") return state("idle", "Waiting for the plan");
    return state("idle", run.tasks.length > 0 ? "Not needed here" : "Not started");
  }

  const running = tasks.find((task) => task.status === "running");
  if (running) return state("working", clip(running.instruction));

  const open = new Set(approvals.filter((a) => a.status === "pending").map((a) => a.id));
  const held = tasks.flatMap(heldCalls).filter((call) => call.approval_id && open.has(call.approval_id));
  if (held.length > 0) return state("held", `Asked to use ${held[0]!.tool}`);

  if (tasks.some((task) => task.status === "waiting")) return state("held", "Waiting for a decision");
  if (tasks.some((task) => task.status === "pending")) {
    return isTerminal(run.status)
      ? state("idle", "Not started")
      : state("queued", `${plural(tasks.length, "task")} assigned`);
  }
  const failed = tasks.filter((task) => task.status === "failed");
  if (failed.length > 0) return state("failed", clip(failed[0]!.error ?? "Task failed"));
  if (tasks.every((task) => task.status === "skipped")) return state("idle", "Skipped");
  return state("done", `${plural(tasks.filter((t) => t.status === "succeeded").length, "task")} done`);
}

function planner(run: Run): AgentState {
  const state = (phase: AgentPhase, line: string): AgentState => ({ phase, line, tasks: [] });
  if (run.status === "planning") return state("working", "Writing the plan");
  if (run.plan) return state("done", `Planned ${plural(run.plan.tasks.length, "task")}`);
  return run.status === "failed" ? state("failed", clip(run.error ?? "No plan")) : state("idle", "No plan");
}

function reviewer(run: Run): AgentState {
  const state = (phase: AgentPhase, line: string): AgentState => ({ phase, line, tasks: [] });
  if (run.status === "reviewing") return state("working", "Reviewing the result");
  if (run.review) {
    return run.review.verdict.approved
      ? state("done", "Accepted the result")
      : state("done", `Raised ${plural(run.review.verdict.issues.length || 1, "issue")}`);
  }
  return isTerminal(run.status) ? state("idle", "Did not review") : state("queued", "Reviews at the end");
}

function guardian(run: Run): AgentState {
  const findings = run.guardian_findings.length;
  if (findings > 0) return { phase: "failed", line: `Blocked: ${clip(run.guardian_findings[0]!.rule)}`, tasks: [] };
  // It checks the objective, tool calls and outputs, and leaves no step of its
  // own in the run, so it is never shown as working at a given moment.
  return isTerminal(run.status)
    ? { phase: "done", line: "Nothing blocked", tasks: [] }
    : { phase: "queued", line: "Checks every step", tasks: [] };
}

/** Who handed work to whom: the Planner to the first tasks, each task to those that need it, the last to the Reviewer. */
export type Handoff = { from: string; to: string; active: boolean };

export function handoffs(run: Run | undefined): Handoff[] {
  if (!run) return [];
  const byId = new Map(run.tasks.map((task) => [task.id, task]));
  const seen = new Map<string, Handoff>();
  const add = (from: string, to: string, active: boolean) => {
    if (from === to) return;
    const key = `${from}>${to}`;
    const known = seen.get(key);
    if (known) known.active ||= active;
    else seen.set(key, { from, to, active });
  };
  const needed = new Set(run.tasks.flatMap((task) => task.depends_on));
  for (const task of run.tasks) {
    const active = task.status === "running";
    if (task.depends_on.length === 0) add("planner", task.agent, active);
    for (const id of task.depends_on) {
      const source = byId.get(id);
      if (source) add(source.agent, task.agent, active);
    }
    if (!needed.has(task.id) && (run.review || run.status === "reviewing")) {
      add(task.agent, "reviewer", run.status === "reviewing");
    }
  }
  return [...seen.values()];
}

/** How many steps were in progress at a moment, over the run. For the flow line. */
export function concurrency(
  spans: { started_at: string; finished_at: string | null; name: string }[],
  now: number,
  samples = 48,
): number[] {
  const steps = spans.filter((s) => s.name !== "run");
  if (steps.length === 0) return [];
  const ranges = steps.map((s) => [
    new Date(s.started_at).getTime(),
    s.finished_at ? new Date(s.finished_at).getTime() : now,
  ]) as [number, number][];
  const start = Math.min(...ranges.map(([a]) => a));
  const end = Math.max(...ranges.map(([, b]) => b), start + 1);
  const width = (end - start) / samples;
  return Array.from({ length: samples }, (_, i) => {
    const from = start + i * width;
    return ranges.filter(([a, b]) => a < from + width && b > from).length;
  });
}

/**
 * What a resume may do a second time: the calls of tasks that would start over,
 * and why each one counts. The record of a call that was held for a person does
 * not change when it is approved. Only its approval says what became of it.
 */
export function repeatableCalls(run: Run, approvals: Approval[] | undefined, now = Date.now()) {
  return run.tasks
    .filter((task) => task.status !== "succeeded")
    .flatMap((task) =>
      task.tool_calls.flatMap((call) => {
        const approval = approvals?.find(({ id }) => id === call.approval_id);
        const why = whyRepeated(call.status === "pending_approval" ? (approval ? approvalStatus(approval, now) : "lost") : call.status);
        return why ? [{ task, call, why }] : [];
      }),
    );
}

function whyRepeated(status: string): string | null {
  switch (status) {
    case "denied":
    case "rejected":
    case "expired":
    case "revoked":
      return null;
    case "executed":
      return "it ran";
    case "pending":
      return "it waits for a decision, and can still be approved";
    case "lost":
      return "it was held for a decision that cannot be read here";
    default:
      return "it may have had an effect";
  }
}

/** Only a failed or cancelled run with a plan can be resumed (the backend checks it again). */
export const canResume = (run: Run) =>
  (run.status === "failed" || run.status === "cancelled") && run.plan !== null;

export function durationMs(
  item: { started_at?: string | null; created_at?: string; finished_at: string | null },
  now: number,
): number | null {
  const start = item.started_at ?? item.created_at;
  if (!start) return null;
  return Math.max(0, (item.finished_at ? new Date(item.finished_at).getTime() : now) - new Date(start).getTime());
}

/** Whether somebody can still decide the request. */
export const isWaiting = (approval: Pick<Approval, "status" | "expires_at">, now = Date.now()) =>
  approval.status === "pending" && (approval.expires_at === null || new Date(approval.expires_at).getTime() > now);

/**
 * The status to show for a request. One out of time is expired even before
 * the backend marks it, and one whose tool may or may not have acted needs a
 * person to check, which is not the same as having failed.
 */
export function approvalStatus(approval: Approval, now = Date.now()): string {
  if (approval.outcome_unknown) return "unknown";
  return approval.status === "pending" && !isWaiting(approval, now) ? "expired" : approval.status;
}
