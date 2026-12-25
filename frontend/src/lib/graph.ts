import type { Approval, Run, Task } from "./api/schemas";
import { approvalStatus, isTerminal } from "./execution";
import { plainText } from "./format";

/**
 * The structure of a run as a graph: the Planner, the tasks with their
 * dependencies, the approvals they asked for, and the review. Only what the
 * run holds is drawn. A task that does not exist yet has no node.
 */
export type GraphNode = {
  id: string;
  kind: "planner" | "task" | "approval" | "reviewer" | "result";
  agent: string | null;
  title: string;
  status: string;
  task: Task | null;
  approval: Approval | null;
  x: number;
  y: number;
};

export type GraphEdge = {
  id: string;
  source: string;
  target: string;
  /** Work is moving along it now. */
  active: boolean;
  kind: "dependency" | "approval";
  /** Heights and columns to pass through on the way, where it skips columns with tasks. */
  via: { x: number; y: number }[];
};

/** Narrow, because a plan is wider than it is tall: the text is larger when all of it is in view. */
export const NODE_WIDTH = 200;
export const NODE_HEIGHT = 196;
export const COLUMN = 236;
export const ROW = 232;
/** Extra room under a task for each approval it asked for. */
export const APPROVAL_ROW = 76;
/** Room left between tasks for a line that passes their column. */
const PASS = 96;

/** The calls a person had to decide. The record keeps the request after the decision. */
const askedCalls = (task: Task) => task.tool_calls.filter((call) => call.approval_id !== null);

/** What the call itself says of its request, for one that is not in the list, such as that of an earlier run. */
const requestStatus = (status: string) => ({ pending_approval: "pending", denied: "rejected" })[status] ?? status;

/** The column of each task: one after the last of those it depends on. */
export function levels(tasks: Pick<Task, "id" | "depends_on">[]): Map<string, number> {
  const byId = new Map(tasks.map((task) => [task.id, task]));
  const level = new Map<string, number>();
  const visit = (id: string, path: Set<string>): number => {
    const known = level.get(id);
    if (known !== undefined) return known;
    if (path.has(id)) return 0; // The backend refuses cycles: this only keeps a bad record from looping.
    const next = new Set(path).add(id);
    const above = (byId.get(id)?.depends_on ?? []).filter((d) => byId.has(d)).map((d) => visit(d, next) + 1);
    const value = Math.max(0, ...above);
    level.set(id, value);
    return value;
  };
  for (const task of tasks) visit(task.id, new Set());
  return level;
}

export function buildGraph(
  run: Run,
  approvals: Approval[] = [],
): { nodes: GraphNode[]; edges: GraphEdge[] } {
  const nodes: GraphNode[] = [];
  const edges: GraphEdge[] = [];
  const node = (n: Partial<GraphNode> & Pick<GraphNode, "id" | "kind" | "title" | "status" | "x" | "y">) =>
    nodes.push({ agent: null, task: null, approval: null, ...n });

  const column = levels(run.tasks);
  const columns = new Map<number, Task[]>();
  for (const task of run.tasks) {
    const c = column.get(task.id) ?? 0;
    columns.set(c, [...(columns.get(c) ?? []), task]);
  }
  const depth = columns.size === 0 ? 0 : Math.max(...columns.keys()) + 1;

  node({
    id: "planner",
    kind: "planner",
    agent: "planner",
    title: run.objective,
    status:
      run.status === "planning" ? "running" : run.plan ? "succeeded" : run.status === "failed" ? "failed" : "skipped",
    x: 0,
    y: 0,
  });

  const needed = new Set(run.tasks.flatMap((task) => task.depends_on));
  // Lines that skip a column get room of their own in it, so that they do not run behind a task.
  const lines = run.tasks.flatMap((task) => [
    ...task.depends_on
      .filter((id) => column.has(id))
      .map((id) => ({ from: id, to: column.get(task.id)!, id: `${id}>${task.id}`, via: [] as GraphEdge["via"] })),
    ...(needed.has(task.id) ? [] : [{ from: task.id, to: depth, id: `${task.id}>`, via: [] as GraphEdge["via"] }]),
  ]);
  const via = (id: string) => lines.find((line) => line.id === id)?.via ?? [];
  const middle = new Map<string, number>();
  const mean = (values: number[]) => (values.length ? values.reduce((a, b) => a + b, 0) / values.length : 0);
  for (let c = 0; c < depth; c++) {
    const slots = [
      ...(columns.get(c) ?? []).map((task) => ({
        task,
        line: null,
        room: ROW + askedCalls(task).length * APPROVAL_ROW,
        near: mean(task.depends_on.flatMap((id) => middle.get(id) ?? [])),
      })),
      ...lines
        .filter((line) => column.get(line.from)! < c && line.to > c)
        .map((line) => ({ task: null, line, room: PASS, near: middle.get(line.from) ?? 0 })),
    ].sort((a, b) => a.near - b.near || Number(a.task === null) - Number(b.task === null));
    let y = (ROW - slots.reduce((sum, slot) => sum + slot.room, 0)) / 2;
    for (const { task, line, room } of slots) {
      line?.via.push({ x: (c + 1) * COLUMN, y: y + (PASS - ROW + NODE_HEIGHT) / 2 });
      if (task) {
        middle.set(task.id, y);
        addTask(task, (c + 1) * COLUMN, y);
      }
      y += room;
    }
  }

  function addTask(task: Task, x: number, y: number) {
    node({ id: task.id, kind: "task", agent: task.agent, title: task.instruction, status: task.status, task, x, y });
    const from = task.depends_on.filter((id) => column.has(id));
    for (const source of from.length ? from : ["planner"]) {
      edges.push({ id: `${source}>${task.id}`, source, target: task.id, active: task.status === "running", kind: "dependency", via: via(`${source}>${task.id}`) });
    }
    askedCalls(task).forEach((call, i) => {
      if (!call.approval_id) return;
      const approval = approvals.find((a) => a.id === call.approval_id) ?? null;
      node({
        id: call.approval_id,
        kind: "approval",
        agent: task.agent,
        title: call.tool,
        status: approval ? approvalStatus(approval) : requestStatus(call.status),
        task,
        approval,
        x: x + 8,
        y: y + NODE_HEIGHT + 16 + i * APPROVAL_ROW,
      });
      edges.push({ id: `${task.id}>${call.approval_id}`, source: task.id, target: call.approval_id, active: false, kind: "approval", via: [] });
    });
  }

  const last = run.tasks.filter((task) => !needed.has(task.id)).map((task) => task.id);
  let sources = last;
  let x = (depth + 1) * COLUMN;
  if (run.review || run.status === "reviewing") {
    node({
      id: "reviewer",
      kind: "reviewer",
      agent: "reviewer",
      title: run.review?.verdict.summary || (run.review ? "Reviewed the result" : "Reviewing the result"),
      status: run.review ? (run.review.verdict.approved ? "succeeded" : "issues") : "running",
      x,
      y: 0,
    });
    for (const source of last) {
      edges.push({ id: `${source}>reviewer`, source, target: "reviewer", active: run.status === "reviewing", kind: "dependency", via: via(`${source}>`) });
    }
    sources = ["reviewer"];
    x += COLUMN;
  }
  if (isTerminal(run.status) && run.tasks.length > 0) {
    node({ id: "result", kind: "result", title: run.output ? plainText(run.output) : (run.error ?? "No result"), status: run.status, x, y: 0 });
    for (const source of sources) {
      edges.push({ id: `${source}>result`, source, target: "result", active: false, kind: "dependency", via: via(`${source}>`) });
    }
  }
  return { nodes, edges };
}

/** The node and everything it depends on or that depends on it, to follow one path through the graph. */
export function lineage(id: string, edges: Pick<GraphEdge, "source" | "target">[]): Set<string> {
  const found = new Set([id]);
  const walk = (from: "source" | "target", to: "source" | "target") => {
    const queue = [id];
    while (queue.length) {
      const current = queue.pop();
      for (const edge of edges) {
        if (edge[from] === current && !found.has(edge[to])) {
          found.add(edge[to]);
          queue.push(edge[to]);
        }
      }
    }
  };
  walk("source", "target");
  walk("target", "source");
  return found;
}
