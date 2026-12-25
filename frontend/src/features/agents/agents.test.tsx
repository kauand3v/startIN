import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { currentWork, recordOf } from "@/hooks/use-agent-work";
import { PERMISSIONS, registryAgent, run, summary, task, workspace } from "@/test/fixtures";
import { problem, server, show } from "@/test/render";
import { Agent } from "./agent";
import { Agents } from "./agents";

const busy = run({ id: "r2", status: "running", finished_at: null, output: null, review: null, tasks: [task({ id: "a", agent: "analyst", status: "running", instruction: "Size the market" })] });

describe("what is known of an agent", () => {
  it("is its work in the executions in progress, the most pressing first", () => {
    const waiting = run({ id: "r3", status: "waiting", finished_at: null, tasks: [task({ agent: "analyst", status: "waiting" })] });
    expect(currentWork([{ name: "analyst" }, { name: "creative" }], [busy, waiting, run()])).toEqual(new Map([
      ["analyst", { phase: "held", line: "Waiting for a decision", runId: "r3" }],
      ["creative", { phase: "idle", line: "Idle", runId: null }],
    ]));
  });

  it("is counted from its tasks, without those a resume only copied", () => {
    const usage = { prompt_tokens: 10, completion_tokens: 5 };
    const history = [run({ tasks: [
      task({ id: "a", latency_ms: 1000, usage }), task({ id: "b", latency_ms: 3000, usage }), task({ id: "c", status: "failed" }),
      task({ id: "d", reused: true, latency_ms: 9000, usage }), task({ id: "e", agent: "creative" }),
    ] })];
    expect(recordOf("analyst", history)).toMatchObject({ done: 2, failed: 1, medianMs: 2000, tokens: 30 });
    expect(recordOf("nobody", history)).toMatchObject({ done: 0, medianMs: null });
  });
});

describe("the directory", () => {
  it("lists every agent with what it is doing now, filters and finds", async () => {
    server({ runs: [summary({ id: "r2", status: "running", finished_at: null })], details: [busy] });
    const { user } = show(<Agents />);
    await screen.findByRole("link", { name: /Planner/ });
    expect(screen.getAllByRole("link")).toHaveLength(7);
    await waitFor(() => expect(screen.getByRole("link", { name: /Analyst/ })).toHaveTextContent("Working"));
    await user.click(screen.getByRole("radio", { name: "Busy now" }));
    const busyNow = screen.getAllByRole("link").map((l) => l.getAttribute("href"));
    expect(busyNow).toContain("/agents/analyst");
    expect(busyNow).not.toContain("/agents/creative");
    await user.click(screen.getByRole("radio", { name: "All" }));
    await user.type(screen.getByLabelText("Search agents"), "creative");
    expect(screen.getAllByRole("link")).toHaveLength(1);
    await user.type(screen.getByLabelText("Search agents"), "zz");
    expect(screen.getByText("No agent matches")).toBeVisible();
  });
});

describe("a profile", () => {
  it("shows the tools the operator gave it, its models and its recent tasks", async () => {
    server({ runs: [summary()], details: [run()] });
    show(<Agent name="analyst" />);
    expect(await screen.findByRole("heading", { level: 1, name: /Analyst/ })).toBeVisible();
    expect(await screen.findByText("crm.add_note")).toBeVisible();
    expect(screen.getByText("small")).toBeVisible();
    expect(await screen.findByText("Size the market")).toBeVisible();
    expect(screen.getByText("1 of 1")).toBeVisible();
  });

  it("does not ask for the registry where the backend has none", async () => {
    const backend = server({ runs: [] });
    show(<Agent name="analyst" />);
    await screen.findByText("crm.add_note");
    expect(backend.to("GET /api/backend/agents")).toEqual([]);
    expect(screen.queryByRole("button", { name: "Suspend" })).toBeNull();
  });

  it("suspends an agent, with a reason, where the backend offers it", async () => {
    const SUSPEND = "POST /api/backend/agents/analyst/suspend";
    const backend = server({
      workspace: workspace({ principal: { permissions: [...PERMISSIONS.admin, "agents:read", "agents:manage"] } }),
      routes: { "GET /api/backend/agents": [registryAgent()], [SUSPEND]: registryAgent({ status: "suspended" }) },
    });
    const { user } = show(<Agent name="analyst" />);
    await user.click(await screen.findByRole("button", { name: /Suspend/ }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByRole("textbox"), "Wrong answers");
    await user.click(within(dialog).getByRole("button", { name: /Suspend/ }));
    await waitFor(() => expect(backend.to(SUSPEND)[0]?.body).toEqual({ reason: "Wrong answers" }));
  });

  it("says when there is no such agent, or no backend", async () => {
    server();
    const first = show(<Agent name="nobody" />);
    expect(await screen.findByText("This workspace has no such agent")).toBeVisible();
    first.unmount();
    server({ routes: { "GET /api/backend/workspace": problem(502, "The startIN backend cannot be reached.") } });
    show(<Agent name="analyst" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("The backend is not answering");
  });
});
