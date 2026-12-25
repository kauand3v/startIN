import { describe, expect, it } from "vitest";
import { approval, at, run, span, task } from "@/test/fixtures";
import type { Span } from "./api/schemas";
import { activityOf, expiryText } from "./activity";

const titles = (spans: Span[], changes = {}, approvals: Parameters<typeof activityOf>[2] = []) =>
  activityOf(run(changes), { run_id: "run-1", trace_id: null, spans }, approvals).map((i) => `${i.who}: ${i.title}`);
const open = { status: "running", finished_at: null, review: null, output: null };

describe("activity", () => {
  it("has only what the backend recorded, newest first", () => {
    const root = span({ span_id: "r", name: "run" });
    const job = span({ span_id: "k", parent_id: "r", name: "task", attributes: { task_id: "t2", agent: "analyst", attempts: 1 }, started_at: at(3), finished_at: at(6), duration_ms: 3000 });
    const items = activityOf(run(), { run_id: "run-1", trace_id: null, spans: [root, span({ span_id: "p", parent_id: "r", name: "plan", attributes: { tasks: 2 }, finished_at: at(1) }), job] });
    expect(items.map((i) => [i.who, i.title, i.detail])).toEqual([
      ["system", "Execution completed", null],
      ["analyst", "Finished a task", "3.0 s"],
      ["analyst", "Started a task", "Size the market"],
      ["planner", "Planned 2 tasks", "1.0 s"],
      ["system", "Objective received", null],
    ]);
  });

  it("tells a wait for a person from the end of a task, and does not list the call twice", () => {
    const call = { tool: "crm.add_note", approval_id: "ap-1" };
    const spans = [
      span({ span_id: "k", name: "task", attributes: { task_id: "t1", agent: "analyst", status: "waiting", attempts: 1 }, started_at: at(1), finished_at: at(2) }),
      span({ parent_id: "k", name: "tool.call", attributes: { ...call, status: "pending_approval" }, started_at: at(1), finished_at: at(2) }),
      span({ span_id: "l", name: "task", attributes: { task_id: "t1", agent: "analyst", status: "succeeded", attempts: 2 }, started_at: at(60), finished_at: at(61) }),
      span({ parent_id: "l", name: "tool.call", attributes: { ...call, status: "executed", replayed: true }, started_at: at(60), finished_at: at(60) }),
    ];
    expect(titles(spans, open, [approval({ status: "executed", decided_at: at(59), finished_at: at(59) })])).toEqual([
      "analyst: Finished a task", "analyst: Went on with a task", "analyst: crm.add_note ran", "person: Approved crm.add_note",
      "analyst: Asked to use crm.add_note", "analyst: Started a task", "system: Objective received",
    ]);
    const end = activityOf(run({ tasks: [task({ id: "t1" })] }), { run_id: "run-1", trace_id: null, spans }).find((i) => i.title === "Finished a task");
    expect(end!.detail).toBe("1.0 s"); // Going on after the decision is not another attempt.
  });

  it("counts as attempts only those that failed", () => {
    const job = span({ name: "task", attributes: { task_id: "t1", agent: "analyst" } });
    const items = activityOf(run({ tasks: [task({ id: "t1", retry_errors: ["timed out"] })] }), { run_id: "run-1", trace_id: null, spans: [job] });
    expect(items.find((i) => i.title === "Finished a task")!.detail).toBe("1.0 s, 2 attempts");
  });

  it("does not call an action in doubt a failure", () => {
    const lost = span({ name: "tool.call", status: "error", error: "no answer", attributes: { tool: "crm.add_note", status: "unknown" } });
    expect(titles([lost], open)).toContain("system: Nobody knows whether crm.add_note acted");
    const request = approval({ status: "failed", outcome_unknown: true, decided_at: at(4), finished_at: at(5) });
    expect(titles([], open, [request])).toEqual(["analyst: Nobody knows whether crm.add_note acted", "person: Approved crm.add_note", "system: Objective received"]);
  });

  it("without a trace shows the start and the end, and invents nothing between", () => {
    expect(activityOf(run(), undefined).map((i) => i.title)).toEqual(["Execution completed", "Objective received"]);
  });

  it("marks as live only what is still open", () => {
    const items = activityOf(run({ ...open, status: "planning", plan: null, tasks: [] }), { run_id: "run-1", trace_id: null, spans: [span({ name: "plan", finished_at: null, duration_ms: null })] });
    expect(items.filter((i) => i.live).map((i) => i.title)).toEqual(["Writing the plan"]);
  });

  it("puts a tool call under the agent of its task", () => {
    const spans = [
      span({ span_id: "k", name: "task", attributes: { task_id: "t1", agent: "analyst" }, finished_at: null }),
      span({ parent_id: "k", name: "tool.call", attributes: { tool: "crm.add_note", status: "pending_approval", approval_id: "ap-1" }, finished_at: at(2) }),
      span({ parent_id: "k", name: "tool.call", status: "error", error: "timeout", attributes: { tool: "crm.get", status: "failed" }, finished_at: at(3) }),
      span({ parent_id: "k", name: "retrieval.search", attributes: { results: 3 }, finished_at: at(4) }),
    ];
    expect(titles(spans, open)).toEqual(["analyst: Searched documents", "analyst: crm.get failed", "analyst: Asked to use crm.add_note", "analyst: Started a task", "system: Objective received"]);
  });

  it("does not list every model answer, but does list failures and fallbacks", () => {
    const chat = (attributes: object, status = "ok") => span({ name: "llm.chat", status, attributes: { model: "ollama/small", ...attributes } });
    expect(titles([chat({}), chat({ fallback: true }), chat({}, "error")], open)).toEqual(
      expect.arrayContaining(["system: Switched to ollama/small", "system: ollama/small did not answer"]),
    );
    expect(titles([chat({})], open)).toEqual(["system: Objective received"]);
  });

  it("adds the decision and what came of it", () => {
    const decided = { decided_at: at(4), finished_at: at(5) };
    expect(titles([], open, [approval({ ...decided, status: "executed" })])).toEqual(["analyst: crm.add_note ran", "person: Approved crm.add_note", "system: Objective received"]);
    expect(titles([], open, [approval({ ...decided, status: "rejected", finished_at: null })])).toContain("person: Denied crm.add_note");
    expect(titles([], open, [approval({ status: "expired", expires_at: at(9) })])).toContain("system: The request to use crm.add_note expired");
    expect(titles([], open, [approval({ run_id: "another", ...decided, status: "executed" })])).toEqual(["system: Objective received"]);
  });

  it("says when a request runs out", () => {
    const now = Date.parse(at(0));
    expect(expiryText({ expires_at: at(3 * 3600) }, now)).toBe("Expires in 3 h");
    expect(expiryText({ expires_at: at(-3) }, now)).toBe("Expired");
    expect(expiryText({ expires_at: null }, now)).toBeNull();
  });
});
