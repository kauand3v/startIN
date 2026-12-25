import { describe, expect, it } from "vitest";
import { approval, at, run, span, task, waitingRun, workspace } from "@/test/fixtures";
import {
  agentStates, approvalStatus, canResume, concurrency, durationMs, handoffs, isWaiting, pauses, progressOf, waitedMs, worked,
} from "./execution";

const { agents } = workspace();
const lines = (...args: Parameters<typeof agentStates>) =>
  Object.fromEntries([...agentStates(...args)].map(([name, { phase, line }]) => [name, `${phase}: ${line}`]));

describe("what each agent is doing", () => {
  it("is nothing without an execution", () => {
    expect(new Set(Object.values(lines(agents, undefined)))).toEqual(new Set(["idle: Idle"]));
  });

  it("is nothing for an agent that gets no work, and it says so", () => {
    const stopped = agents.map((a) => ({ ...a, available: a.name !== "analyst" }));
    expect(lines(stopped, undefined)).toMatchObject({ analyst: "idle: Gets no work now", creative: "idle: Idle" });
    // What it did before it was stopped stays what it was.
    expect(lines(stopped, run())).toMatchObject({ analyst: "done: 1 task done" });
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

  it("when a tool waits for a person, to decide or to check", () => {
    expect(lines(agents, waitingRun())).toMatchObject({ analyst: "held: Asked to use crm.add_note" });
    expect(lines(agents, waitingRun("review"))).toMatchObject({ analyst: "held: Nobody knows whether crm.add_note acted" });
    expect(lines(agents, waitingRun("approval", { waiting_for: [] }))).toMatchObject({ analyst: "held: Waiting for a decision" });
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
    const tasks = ["succeeded", "failed", "skipped", "running", "pending", "waiting"].map((status, i) => task({ id: `t${i}`, status }));
    expect(progressOf(run({ tasks }))).toEqual({ total: 6, succeeded: 1, failed: 1, skipped: 1, running: 1, queued: 1, waiting: 1, percent: 50 });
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

  it("leaves out the time a run stood still for a person", () => {
    const spans = [
      span({ name: "run", finished_at: at(2) }), span({ name: "task", finished_at: at(2) }),
      span({ name: "run", started_at: at(3602), finished_at: at(3604) }), span({ name: "task", started_at: at(3602), finished_at: at(3604) }),
    ];
    const stops = pauses(spans);
    expect(stops).toEqual([{ from: Date.parse(at(2)), to: Date.parse(at(3602)) }]);
    expect([1, 2, 1800, 3602, 3604].map((s) => (worked(Date.parse(at(s)), stops) - Date.parse(at(0))) / 1000)).toEqual([1, 2, 2, 2, 4]);
    expect(concurrency(spans, Date.parse(at(9000)), 4)).toEqual([1, 1, 1, 1]);
    // The run that waits now has no pause yet: nothing was traced after it.
    expect(pauses(spans.slice(0, 2))).toEqual([]);
  });

  it("counts how long people were waited for, with the wait that goes on", () => {
    expect(waitedMs({ waited_seconds: 5, waiting_since: null }, Date.parse(at(9)))).toBe(5000);
    expect(waitedMs({ waited_seconds: 5, waiting_since: at(7) }, Date.parse(at(9)))).toBe(7000);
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
    expect(canResume(waitingRun())).toBe(false);
    expect(canResume(run({ status: "failed", resumed_by: "run-2" }))).toBe(false);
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
