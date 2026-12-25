import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { approval, heldTask, run, span, summary, task, workspace } from "@/test/fixtures";
import { goTo, router } from "@/test/navigation";
import { problem, server, show } from "@/test/render";
import { Execution } from "./execution";
import { Executions } from "./executions";

describe("the list of executions", () => {
  const runs = [
    summary({ id: "aaa", objective: "Prepare the launch", status: "running", finished_at: null }),
    summary({ id: "bbb", objective: "Review the contract", status: "failed" }),
    summary({ id: "ccc", objective: "Write a report", created_by: "key:other" }),
  ];
  const rows = () => within(screen.getByRole("table", { name: "Executions" })).getAllByRole("row").slice(1);

  it("shows each with its status and who started it", async () => {
    server({ runs });
    show(<Executions />);
    await screen.findByText("Prepare the launch");
    expect(rows()).toHaveLength(3);
    expect(rows()[1]).toHaveTextContent("Failed");
    await waitFor(() => expect(rows()[0]).toHaveTextContent("by you"));
    expect(rows()[2]).toHaveTextContent("Key other");
  });

  it("filters by status, in the address, and by text", async () => {
    server({ runs });
    const { user } = show(<Executions />);
    await screen.findByText("Prepare the launch");
    await user.click(screen.getByRole("radio", { name: "In progress" }));
    expect(rows()).toHaveLength(1);
    expect(window.location.search).toBe("?status=active");
    await user.type(screen.getByLabelText("Search executions"), "contract");
    expect(screen.getByText("No execution matches")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Clear the filters" }));
    expect(rows()).toHaveLength(3);
  });

  it("is empty, failing or loading, and says which", async () => {
    server({ runs: [] });
    const first = show(<Executions />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
    expect(await screen.findByText("Nothing was run yet")).toBeVisible();
    first.unmount();
    const backend = server({ routes: { "GET /api/backend/runs": problem(502, "The startIN backend cannot be reached.") } });
    const { user } = show(<Executions />);
    expect(await screen.findByRole("alert")).toHaveTextContent("The backend is not answering");
    backend.set("GET /api/backend/runs", runs);
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Prepare the launch")).toBeVisible();
  });
});

describe("one execution", () => {
  it("shows its result, its tasks with their hierarchy, its timeline and its record", async () => {
    server({
      details: [run()],
      routes: { "GET /api/backend/runs/run-1/trace": { run_id: "run-1", spans: [span({ name: "run", span_id: "r" }), span({ name: "plan", parent_id: "r", attributes: { tasks: 2 } })] } },
    });
    const { user } = show(<Execution id="run-1" />);
    expect(await screen.findByRole("heading", { name: "Launch plan" })).toBeVisible();
    expect(screen.getByText("2 of 2 tasks done", { exact: false })).toBeVisible();
    await user.click(screen.getByRole("tab", { name: /Tasks/ }));
    expect(screen.getByText("Size the market")).toBeVisible();
    expect(screen.getByText("After task 1")).toBeVisible();
    await user.click(screen.getByRole("tab", { name: "Timeline" }));
    expect(await screen.findByText("Plan")).toBeVisible();
    await user.click(screen.getByRole("tab", { name: "Record" }));
    expect(window.location.search).toBe("?tab=record");
  });

  it("shows why it failed", async () => {
    server({ details: [run({ status: "failed", output: null, review: null, error: "every model failed", tasks: [task({ status: "failed", error: "timed out" })] })] });
    show(<Execution id="run-1" />);
    expect(await screen.findByText(/every model failed/i)).toBeVisible();
    expect(screen.getByText(/1 failed/)).toBeVisible();
  });

  it("never runs what a result says", async () => {
    server({ details: [run({ output: '<img src=x onerror="alert(1)"><script>alert(2)</script>\n\n[here](javascript:alert(3)) ![x](http://evil.test/p.png)' })] });
    const { container } = show(<Execution id="run-1" />);
    await screen.findByRole("tab", { name: "Result" });
    const html = screen.getByRole("tabpanel");
    expect(html.querySelector("script, img, [onerror]")).toBeNull();
    expect(container.innerHTML).not.toContain("javascript:");
  });

  it("does not exist, or belongs to somebody else", async () => {
    server();
    show(<Execution id="nope" />);
    expect(await screen.findByText("There is no such execution")).toBeVisible();
  });

  it("says that a tool call waits, and opens the request", async () => {
    server({ details: [run({ tasks: [heldTask()] })], approvals: [approval()] });
    const { user } = show(<Execution id="run-1" />);
    await user.click(await screen.findByRole("button", { name: "See the approvals" }));
    expect(screen.getByRole("tab", { name: /Approvals/ })).toHaveAttribute("aria-selected", "true");
    await user.click(await screen.findByRole("button", { name: /crm.add_note/ }));
    expect(await screen.findByRole("dialog", { name: /asks to use crm.add_note/ })).toBeVisible();
  });
});

describe("what can be done with an execution", () => {
  const CANCEL = "POST /api/backend/runs/run-1/cancel";
  const RESUME = "POST /api/backend/runs/run-1/resume";
  const running = run({ status: "running", finished_at: null, output: null, review: null });

  it("cancels after asking, and shows what the backend answered", async () => {
    const backend = server({ details: [running], routes: { [CANCEL]: run({ status: "cancelled", output: null, review: null }) } });
    const { user } = show(<Execution id="run-1" />);
    await user.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(backend.to(CANCEL)).toEqual([]);
    const dialog = await screen.findByRole("alertdialog", { name: "Cancel this execution?" });
    backend.set("GET /api/backend/runs/run-1", run({ status: "cancelled", output: null, review: null }));
    await user.click(within(dialog).getByRole("button", { name: "Cancel execution" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(backend.to(CANCEL)).toHaveLength(1);
    expect((await screen.findAllByText("Cancelled")).length).toBeGreaterThan(0);
  });

  it("keeps the question open with the reason when it could not be cancelled", async () => {
    server({ details: [running], routes: { [CANCEL]: problem(409, "the run is already completed") } });
    const { user } = show(<Execution id="run-1" />);
    await user.click(await screen.findByRole("button", { name: "Cancel" }));
    const dialog = await screen.findByRole("alertdialog");
    await user.click(within(dialog).getByRole("button", { name: "Cancel execution" }));
    expect(await within(dialog).findByText("The run is already completed.")).toBeVisible();
  });

  it("resumes as a new execution, and warns about tools that would run again", async () => {
    const failed = run({
      status: "failed", output: null, review: null, error: "x",
      tasks: [task({ id: "t1" }), task({ id: "t2", status: "failed", tool_calls: [{ id: "c", tool: "crm.add_note", status: "executed" }] })],
    });
    const backend = server({ details: [failed], routes: { [RESUME]: run({ id: "run-2", status: "running", finished_at: null, resumed_from: "run-1" }) } });
    const { user } = show(<Execution id="run-1" />);
    await user.click(await screen.findByRole("button", { name: "Resume" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Resume this execution?" });
    expect(within(dialog).getByRole("alert")).toHaveTextContent("crm.add_note, by Analyst");
    await user.click(within(dialog).getByRole("button", { name: "Resume anyway" }));
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/executions/run-2"));
    expect(backend.to(RESUME)).toHaveLength(1);
  });

  it("warns before resuming when a held call was approved since, and when nobody knows whether it resumed", async () => {
    const failed = run({
      status: "cancelled", output: null, review: null,
      tasks: [task({ id: "t1", status: "failed", tool_calls: [{ id: "c", tool: "crm.add_note", status: "pending_approval", approval_id: "ap-9" }] })],
    });
    server({
      details: [failed],
      approvals: [approval({ id: "ap-9", status: "executed" })],
      routes: { [RESUME]: problem(504, "The startIN backend did not answer in time.", "backend_timeout") },
    });
    const { user } = show(<Execution id="run-1" />);
    await user.click(await screen.findByRole("button", { name: "Resume" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Resume this execution?" });
    await waitFor(() => expect(within(dialog).getByRole("alert")).toHaveTextContent("crm.add_note, by Analyst: it ran"));
    await user.click(within(dialog).getByRole("button", { name: "Resume anyway" }));
    expect(await within(dialog).findByText(/The new execution may have started anyway/)).toBeVisible();
  });

  it.each([
    ["completed", run()],
    ["without a plan", run({ status: "failed", plan: null, tasks: [], output: null, review: null })],
  ])("does not offer to resume one that is %s", async (_name, record) => {
    server({ details: [record] });
    show(<Execution id="run-1" />);
    await screen.findByRole("button", { name: "Download" });
    expect(screen.queryByRole("button", { name: "Resume" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
  });

  it("offers a viewer nothing that would be refused", async () => {
    server({ details: [running], workspace: workspace({ role: "viewer" }) });
    show(<Execution id="run-1" />);
    await screen.findByRole("tab", { name: "Result" });
    expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
  });
});

it("opens the tab the address names", async () => {
  goTo("/executions/run-1?tab=tasks");
  server({ details: [run()] });
  show(<Execution id="run-1" />);
  expect(await screen.findByRole("tab", { name: /Tasks/ })).toHaveAttribute("aria-selected", "true");
});
