import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { approval, doubt, run, summary, waitingRun, workspace } from "@/test/fixtures";
import { goTo, router } from "@/test/navigation";
import { problem, server, show } from "@/test/render";
import { useUi } from "@/stores/ui";
import { CommandCenter } from "./command-center";

const active = run({
  id: "live", status: "running", finished_at: null, output: null, review: null,
  tasks: [{ id: "t1", agent: "researcher", instruction: "Map the market", status: "running", depends_on: [] }, { id: "t2", agent: "analyst", instruction: "Size it", status: "pending", depends_on: ["t1"] }],
});
const agentButton = (name: string) => screen.getByRole("button", { name: new RegExp(`^${name}\\.`) });

beforeEach(() => {
  // The stage waits for its size, and draws flat agents where there is no WebGL.
  vi.stubGlobal("ResizeObserver", class {
    constructor(private readonly tell: ResizeObserverCallback) {}
    observe() { this.tell([{ contentRect: { width: 900, height: 700 } } as ResizeObserverEntry], this as never); }
    unobserve() {}
    disconnect() {}
  });
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
});

describe("the Command Center", () => {
  it("is quiet and honest in an empty workspace", async () => {
    server();
    show(<CommandCenter />);
    expect(await screen.findByText("Nothing was executed yet")).toBeVisible();
    expect(within(screen.getByRole("list", { name: "Agents" })).getAllByRole("listitem")).toHaveLength(7);
    for (const name of ["Planner", "Researcher", "Guardian"]) expect(agentButton(name)).toHaveAttribute("data-phase", "idle");
    expect(screen.getByText("Nothing is waiting for a decision.")).toBeVisible();
    expect(screen.queryByText(/%$/)).toBeNull();
  });

  it("puts the execution in progress on stage, with what each agent really does", async () => {
    server({ runs: [summary({ id: "live", status: "running", finished_at: null })], details: [active] });
    show(<CommandCenter />);
    await waitFor(() => expect(agentButton("Researcher")).toHaveAttribute("data-phase", "working"));
    expect(agentButton("Researcher")).toHaveAccessibleName(/Map the market/);
    expect(agentButton("Developer")).toHaveAttribute("data-phase", "idle");
    expect(screen.getByText("0%")).toBeVisible();
    expect(screen.getByText("Not provided by the backend")).toBeVisible();
  });

  it("keeps the execution, the draft and the open work when the mode changes", async () => {
    goTo("/?run=run-1");
    server({ runs: [summary()], details: [run()] });
    const { user, container } = show(<CommandCenter />);
    await screen.findByRole("heading", { level: 1, name: "Prepare the launch" });
    await user.type(screen.getByRole("textbox", { name: /objective/i }), "Next one");
    await user.click(screen.getByRole("radio", { name: "Immersive" }));
    expect(container.querySelector("[data-mode=immersive]")).not.toBeNull();
    expect(screen.getByRole("heading", { level: 1, name: "Prepare the launch" })).toBeVisible();
    expect(screen.getByRole("textbox", { name: /objective/i })).toHaveValue("Next one");
    await user.click(screen.getByRole("radio", { name: "Focus" }));
    expect(screen.getByRole("heading", { level: 1, name: "Prepare the launch" })).toBeVisible();
    expect(screen.getByRole("region", { name: "Result" })).toHaveTextContent("Launch plan");
    await user.click(screen.getByRole("radio", { name: "Command" }));
    expect(screen.getByRole("textbox", { name: /objective/i })).toHaveValue("Next one");
    expect(window.location.search).toBe("?run=run-1");
  });

  it("opens an agent, and hands the composer to it", async () => {
    goTo("/?run=run-1");
    server({ runs: [summary()], details: [run()] });
    const { user } = show(<CommandCenter />);
    await screen.findByRole("heading", { level: 1, name: "Prepare the launch" });
    await user.click(agentButton("Analyst"));
    const sheet = await screen.findByRole("dialog", { name: "Analyst" });
    expect(sheet).toHaveTextContent("Receives work from");
    expect(sheet).toHaveTextContent("Size the market");
    expect(sheet).toHaveTextContent("Asks for approval");
    await user.click(within(sheet).getByRole("button", { name: "Give it an objective" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Analyst" })).toBeNull());
    expect(screen.getByRole("textbox", { name: /objective/i }).closest("form")).toHaveTextContent("Analyst");
  });

  it("shows a held agent, and the request that holds it, up to the decision", async () => {
    server({
      runs: [summary({ id: "run-1", status: "waiting", finished_at: null })],
      details: [waitingRun()],
      approvals: [approval()],
    });
    const { user } = show(<CommandCenter />);
    await waitFor(() => expect(agentButton("Analyst")).toHaveAttribute("data-phase", "held"));
    const panel = screen.getByRole("region", { name: "Pending approvals (1)" });
    await user.click(within(panel).getByRole("button", { name: /Review and decide/ }));
    expect(await screen.findByRole("dialog", { name: "Analyst asks to use crm.add_note" })).toBeVisible();
  });

  it("counts an action in doubt with what needs a person, in every mode", async () => {
    server({
      runs: [summary({ id: "run-1", status: "waiting", finished_at: null })], details: [waitingRun("review")],
      routes: { "GET /api/backend/operations": [doubt()] },
    });
    const { user } = show(<CommandCenter />);
    expect(within(await screen.findByRole("region", { name: "Pending approvals (1)" })).getByRole("article")).toHaveTextContent("Nobody knows whether it happened.");
    await user.click(screen.getByRole("radio", { name: "Focus" }));
    expect(screen.getByRole("article", { name: "crm.add_note, needs checking" })).toBeVisible();
    await user.click(screen.getByRole("radio", { name: "Immersive" }));
    await user.click(screen.getByRole("button", { name: "1 action to check" }));
    expect(router.push).toHaveBeenCalledWith("/governance");
  });

  it("offers the result, and says which execution it is of", async () => {
    goTo("/?run=run-1");
    server({ runs: [summary()], details: [run()] });
    const { user } = show(<CommandCenter />);
    await user.click(await screen.findByRole("button", { name: "Read the result" }));
    const result = await screen.findByRole("dialog", { name: "Result" });
    expect(result).toHaveTextContent("Prepare the launch");
    expect(within(result).getByRole("heading", { name: "Launch plan" })).toBeVisible();
  });

  it("clears the stage without touching the execution", async () => {
    goTo("/?run=run-1");
    const backend = server({ runs: [summary()], details: [run()] });
    const { user } = show(<CommandCenter />);
    await user.click(await screen.findByRole("button", { name: "Clear the stage" }));
    expect(await screen.findByText("Recent executions")).toBeVisible();
    expect(backend.calls.filter((c) => c.method !== "GET")).toEqual([]);
  });

  it("says why an execution cannot be shown", async () => {
    goTo("/?run=gone");
    server({ runs: [summary()] });
    show(<CommandCenter />);
    expect(await screen.findByText("This execution cannot be shown")).toBeVisible();
  });

  it("goes on without agents when the backend does not answer", async () => {
    server({ routes: { "GET /api/backend/workspace": problem(502, "The startIN backend cannot be reached."), "GET /api/backend/runs": problem(502, "The startIN backend cannot be reached.") } });
    show(<CommandCenter />);
    expect(await screen.findByRole("alert")).toHaveTextContent("cannot be reached");
    expect(within(screen.getByRole("list", { name: "Agents" })).queryAllByRole("listitem")).toEqual([]);
  });

  it("lets the panel be resized with the keyboard, within its limits", async () => {
    server({ workspace: workspace() });
    const { user } = show(<CommandCenter />);
    const handle = screen.getByRole("separator", { name: "Width of the activity panel" });
    handle.focus();
    await user.keyboard("{ArrowLeft}");
    expect(useUi.getState().panelWidth).toBe(340);
    for (let i = 0; i < 40; i++) await user.keyboard("{ArrowLeft}");
    expect(handle).toHaveAttribute("aria-valuenow", "520");
  });
});
