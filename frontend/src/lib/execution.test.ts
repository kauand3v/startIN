import { describe, expect, it } from "vitest";
import { approval, at, heldTask, run, span, task, workspace } from "@/test/fixtures";
import {
  agentStates, approvalStatus, canResume, concurrency, durationMs, handoffs, isWaiting, progressOf, repeatableCalls,
} from "./execution";

const { agents } = workspace();
const lines = (...args: Parameters<typeof agentStates>) =>
  Object.fromEntries([...agentStates(...args)].map(([name, { phase, line }]) => [name, `${phase}: ${line}`]));

describe("what each agent is doing", () => {
  it("is nothing without an execution", () => {
    expect(new Set(Object.values(lines(agents, undefined)))).toEqual(new Set(["idle: Idle"]));
  });

  it("while the plan is written", () => {
    const now = lines(agents, run({ status: "planning", plan: null, tasks: [], review: null, output: null, finished_at: null }));
    expect(now).toMatchObject({ planner: "working: Writing the plan", analyst: "idle: Waiting for the plan", reviewer: "queued: Reviews at the end" });
  });

  it("when no plan came of it", () => {
    const now = lines(agents, run({ status: "failed", plan: null, tasks: [], review: null, output: null, error: "no answer" }));
    expect(now).toMatchObject({ planner: "failed: no answer", analyst: "idle: Not started", reviewer: "idle: Did not review" });
  });

  it("while tasks run", () => {
    const now = lines(agents, run({
      status: "running", review: null, output: null, finished_at: null,
      tasks: [
        task({ id: "a", agent: "researcher", status: "running", instruction: "Map the market" }),
        task({ id: "b", agent: "analyst", status: "pending", depends_on: ["a"] }),
      ],
    }));
    expect(now).toMatchObject({
      planner: "done: Planned 2 tasks", researcher: "working: Map the market", analyst: "queued: 1 task assigned",
      creative: "idle: Not needed here", guardian: "queued: Checks every step",
    });
  });

  it("when a tool waits for a person, and after the decision", () => {
    const held = run({ tasks: [heldTask()] });
    expect(lines(agents, held, [approval()])).toMatchObject({ analyst: "held: Asked to use crm.add_note" });
    expect(lines(agents, held, [approval({ status: "executed" })])).toMatchObject({ analyst: "done: 1 task done" });
  });

  it("when something failed or was blocked", () => {
    const now = lines(agents, run({
      status: "failed", output: null, review: null,
      tasks: [task({ agent: "analyst", status: "failed", error: "timed out" }), task({ id: "t2", agent: "creative", status: "skipped" })],
      guardian_findings: [{ rule: "credentials" }],
    }));
    expect(now).toMatchObject({ analyst: "failed: timed out", creative: "idle: Skipped", guardian: "failed: Blocked: credentials", reviewer: "idle: Did not review" });
  });

  it("keeps an agent of a past execution that no longer exists", () => {
    expect(lines(agents, run({ tasks: [task({ agent: "translator" })] }))).toMatchObject({ translator: "done: 1 task done" });
  });

  it("never says the Guardian is working, because the backend does not tell when it is", () => {
    for (const status of ["planning", "running", "reviewing", "completed"]) {
      expect(agentStates(agents, run({ status })).get("guardian")!.phase).not.toBe("working");
    }
  });
});

describe("progress", () => {
  it("counts finished tasks, and is unknown before there is a plan", () => {
    const tasks = ["succeeded", "failed", "skipped", "running", "pending"].map((status, i) => task({ id: `t${i}`, status }));
    expect(progressOf(run({ tasks }))).toEqual({ total: 5, succeeded: 1, failed: 1, skipped: 1, running: 1, waiting: 1, percent: 60 });
    expect(progressOf(run({ tasks: [], plan: null })).percent).toBeNull();
  });
});

describe("handoffs", () => {
  it("follow the plan's dependencies up to the review", () => {
    expect(handoffs(run()).map(({ from, to }) => `${from}>${to}`)).toEqual(["planner>researcher", "researcher>analyst", "analyst>reviewer"]);
  });

  it("move only towards an agent that is working", () => {
    const active = handoffs(run({
      status: "running", review: null,
      tasks: [task({ id: "a", agent: "researcher", status: "succeeded" }), task({ id: "b", agent: "analyst", status: "running", depends_on: ["a"] })],
    })).filter((h) => h.active);
    expect(active).toEqual([{ from: "researcher", to: "analyst", active: true }]);
  });
});

describe("time", () => {
  it("counts the steps in progress over the run", () => {
    const spans = [span({ name: "run", finished_at: at(10) }), span({ name: "task", finished_at: at(10) }), span({ name: "task", started_at: at(5), finished_at: at(10) })];
    const flow = concurrency(spans, Date.parse(at(10)), 10);
    expect(flow.slice(0, 4)).toEqual([1, 1, 1, 1]);
    expect(flow.slice(6)).toEqual([2, 2, 2, 2]);
    expect(concurrency([], 0)).toEqual([]);
  });

  it("goes on until the end is known", () => {
    expect(durationMs({ created_at: at(0), finished_at: null }, Date.parse(at(4)))).toBe(4000);
    expect(durationMs({ created_at: at(0), finished_at: at(2) }, Date.parse(at(9)))).toBe(2000);
    expect(durationMs({ finished_at: null }, 0)).toBeNull();
  });
});

describe("resuming", () => {
  it("is offered only for a stopped execution with a plan", () => {
    expect(canResume(run({ status: "failed" }))).toBe(true);
    expect(canResume(run({ status: "failed", plan: null }))).toBe(false);
    expect(canResume(run({ status: "completed" }))).toBe(false);
    expect(canResume(run({ status: "running" }))).toBe(false);
  });

  it("warns about calls that would be made again", () => {
    const calls = [{ tool: "crm.add_note", status: "executed" }, { tool: "crm.get", status: "denied" }];
    const stopped = run({ status: "failed", tasks: [task({ id: "a", status: "succeeded", tool_calls: calls }), task({ id: "b", status: "failed", tool_calls: calls })] });
    expect(repeatableCalls(stopped, []).map(({ task: t, call }) => [t.id, call.tool])).toEqual([["b", "crm.add_note"]]);
  });

  it("warns about calls that a person approved since, or still can, and about those that may have arrived", () => {
    const held = (id: string) => ({ tool: id, status: "pending_approval", approval_id: id });
    const stopped = run({
      status: "cancelled",
      tasks: [task({ id: "a", status: "failed", tool_calls: [...["done", "broke", "no", "late", "open", "gone"].map(held), { tool: "timeout", status: "failed" }] })],
    });
    const known = [
      approval({ id: "done", status: "executed" }),
      approval({ id: "broke", status: "failed" }),
      approval({ id: "no", status: "rejected" }),
      approval({ id: "late", status: "pending", expires_at: at(-1) }),
      approval({ id: "open", status: "pending", expires_at: at(9) }),
    ];
    expect(repeatableCalls(stopped, known, Date.parse(at(0))).map(({ call, why }) => [call.tool, why])).toEqual([
      ["done", "it ran"],
      ["broke", "it may have had an effect"],
      ["open", "it waits for a decision, and can still be approved"],
      ["gone", "it was held for a decision that cannot be read here"],
      ["timeout", "it may have had an effect"],
    ]);
    expect(repeatableCalls(stopped, undefined)).toHaveLength(7);
  });
});

describe("approvals", () => {
  const now = Date.parse(at(0));
  it("are over when their time is, whatever the backend still says", () => {
    const late = approval({ expires_at: at(-1) });
    expect(isWaiting(late, now)).toBe(false);
    expect(approvalStatus(late, now)).toBe("expired");
    expect(approvalStatus(approval({ expires_at: at(5) }), now)).toBe("pending");
    expect(approvalStatus(approval({ expires_at: null }), now)).toBe("pending");
  });

  it("need checking when nobody knows what the tool did", () => {
    expect(approvalStatus(approval({ status: "failed", outcome_unknown: true }), now)).toBe("unknown");
  });
});
