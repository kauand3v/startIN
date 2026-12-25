import { describe, expect, it } from "vitest";
import { approval, heldTask, run, task } from "@/test/fixtures";
import { buildGraph, COLUMN, levels, lineage, NODE_HEIGHT } from "./graph";

/** a feeds b and c; d needs c; e needs b, c and d. */
const plan = [
  task({ id: "a", agent: "researcher" }),
  task({ id: "b", agent: "analyst", depends_on: ["a"] }),
  task({ id: "c", agent: "developer", depends_on: ["a"] }),
  task({ id: "d", agent: "creative", depends_on: ["c"] }),
  task({ id: "e", agent: "analyst", depends_on: ["b", "c", "d"] }),
];

describe("the graph of a run", () => {
  it("puts each task after the last one it needs", () => {
    expect(Object.fromEntries(levels(plan))).toEqual({ a: 0, b: 1, c: 1, d: 2, e: 3 });
  });

  it("does not hang on a cycle in a bad record", () => {
    expect(levels([{ id: "x", depends_on: ["y"] }, { id: "y", depends_on: ["x"] }]).size).toBe(2);
  });

  it("draws the plan, the review and the result, and only them", () => {
    const { nodes, edges } = buildGraph(run({ tasks: plan }));
    expect(nodes.map((n) => n.id).sort()).toEqual(["a", "b", "c", "d", "e", "planner", "result", "reviewer"]);
    expect(edges.map((e) => e.id).sort()).toEqual(["a>b", "a>c", "b>e", "c>d", "c>e", "d>e", "e>reviewer", "planner>a", "reviewer>result"]);
    expect(nodes.find((n) => n.id === "result")!.title).toBe("Launch plan Start with clinics.");
  });

  it("has only the Planner before there is a plan", () => {
    const { nodes, edges } = buildGraph(run({ status: "planning", plan: null, tasks: [], review: null, output: null, finished_at: null }));
    expect(nodes.map((n) => [n.id, n.status])).toEqual([["planner", "running"]]);
    expect(edges).toEqual([]);
  });

  it("keeps tasks of a column apart", () => {
    const { nodes } = buildGraph(run({ tasks: plan }));
    for (const one of nodes) {
      for (const other of nodes) {
        if (one !== other && one.x === other.x) expect(Math.abs(one.y - other.y)).toBeGreaterThanOrEqual(NODE_HEIGHT);
      }
    }
  });

  it("leads a line that skips a column past its tasks, not behind them", () => {
    const { nodes, edges } = buildGraph(run({ tasks: plan }));
    const skipping = edges.find((e) => e.id === "c>e")!;
    expect(skipping.via.map((v) => v.x)).toEqual([3 * COLUMN]);
    for (const { x, y } of skipping.via) {
      for (const n of nodes.filter((n) => n.x === x)) expect(y < n.y || y > n.y + NODE_HEIGHT).toBe(true);
    }
    expect(edges.find((e) => e.id === "a>b")!.via).toEqual([]);
  });

  it("shows a request for approval under its task, as it stands", () => {
    const graph = (approvals = [approval()]) => buildGraph(run({ tasks: [heldTask()] }), approvals).nodes.find((n) => n.kind === "approval");
    expect(graph()).toMatchObject({ id: "ap-1", status: "pending", title: "crm.add_note" });
    expect(graph([approval({ status: "executed" })])!.status).toBe("executed");
    // After the decision the call says what became of it, and the request stays on the graph.
    const decided = (status: string, known: ReturnType<typeof approval>[]) =>
      buildGraph(run({ tasks: [task({ id: "t1", tool_calls: [{ tool: "crm.add_note", status, approval_id: "ap-1" }] })] }), known).nodes.find((n) => n.kind === "approval")!.status;
    expect(decided("executed", [approval({ status: "executed" })])).toBe("executed");
    expect(decided("denied", [])).toBe("rejected"); // Made by the run that this one resumes.
    const { nodes } = buildGraph(run({ tasks: [heldTask()] }), [approval()]);
    expect(graph()!.y).toBeGreaterThan(nodes.find((n) => n.id === "t1")!.y + NODE_HEIGHT);
  });

  it("follows one path through the graph", () => {
    const { edges } = buildGraph(run({ tasks: plan }));
    expect([...lineage("b", edges)].sort()).toEqual(["a", "b", "e", "planner", "result", "reviewer"]);
  });
});
