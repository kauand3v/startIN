import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { approval, doubt, run, span, summary, task, waitingRun, workspace } from "@/test/fixtures";
import { goTo, router } from "@/test/navigation";
import { problem, server, show } from "@/test/render";
import { useToasts } from "@/stores/toasts";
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
    server({ details: [waitingRun()], approvals: [approval()] });
    const { user } = show(<Execution id="run-1" />);
    await user.click(await screen.findByRole("button", { name: "See the approvals" }));
    expect(screen.getByRole("tab", { name: /Approvals/ })).toHaveAttribute("aria-selected", "true");
    await user.click(await screen.findByRole("button", { name: /crm.add_note/ }));
    expect(await screen.findByRole("dialog", { name: /asks to use crm.add_note/ })).toBeVisible();
  });
});

describe("an action in doubt", () => {
  const RESOLVE = "POST /api/backend/operations/op-1/resolve";
  const card = () => screen.findByRole("article", { name: "crm.add_note, needs checking" });

  it("is shown on its execution, and settled by a person who looked", async () => {
    const backend = server({ details: [waitingRun("review")], routes: { "GET /api/backend/operations": [doubt(), doubt({ id: "op-2", run_id: "another" })] } });
    const { user } = show(<Execution id="run-1" />);
    await user.click(within(await card()).getByRole("button", { name: "Say what happened" }));
    expect(backend.to("GET /api/backend/operations")[0]!.search.get("status")).toBe("needs_review");
    const dialog = await screen.findByRole("dialog", { name: "Did crm.add_note happen?" });
    expect(dialog).toHaveTextContent("c42");
    expect(dialog).toHaveTextContent("the action may or may not have happened");
    expect(dialog).toHaveTextContent("Nothing is sent again");
    backend.set(RESOLVE, () => {
      backend.set("GET /api/backend/operations", []);
      return doubt({ status: "failed_no_effect", resolution: "not_done" });
    });
    await user.click(within(dialog).getByRole("button", { name: "It did not happen" }));
    // The list drops the action, and the form with it. What was recorded is still said.
    await waitFor(() => expect(useToasts.getState().toasts).toEqual([expect.objectContaining({ tone: "good", title: "Recorded that crm.add_note did not happen" })]));
    expect(backend.to(RESOLVE).map((c) => c.body)).toEqual([{ outcome: "not_done" }]);
    await waitFor(() => expect(screen.queryByRole("article")).toBeNull());
  });

  it("is not settled until the backend says so", async () => {
    const backend = server({ details: [waitingRun("review")], routes: { "GET /api/backend/operations": [doubt()], [RESOLVE]: problem(502, "The startIN backend cannot be reached.") } });
    const { user } = show(<Execution id="run-1" />);
    await user.click(within(await card()).getByRole("button", { name: "Say what happened" }));
    await user.click(await screen.findByRole("button", { name: "It happened" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("cannot be reached");
    expect(useToasts.getState().toasts).toEqual([]);
    expect(backend.to(RESOLVE)).toHaveLength(1);
  });

  it("tells a person who was not the first", async () => {
    const backend = server({ details: [waitingRun("review")], routes: { "GET /api/backend/operations": [doubt()] } });
    backend.set(RESOLVE, () => {
      backend.set("GET /api/backend/operations", []);
      return problem(409, "operation is succeeded: nothing to resolve");
    });
    const { user } = show(<Execution id="run-1" />);
    await user.click(within(await card()).getByRole("button", { name: "Say what happened" }));
    await user.click(await screen.findByRole("button", { name: "It happened" }));
    await waitFor(() => expect(useToasts.getState().toasts).toEqual([expect.objectContaining({ tone: "bad", title: "Somebody may have settled it first" })]));
  });

  it("can be read, and not settled, by other roles", async () => {
    server({ workspace: workspace({ role: "member" }), details: [waitingRun("review")], routes: { "GET /api/backend/operations": [doubt()] } });
    const { user } = show(<Execution id="run-1" />);
    await user.click(within(await card()).getByRole("button", { name: "See the action" }));
    expect(await screen.findByText(/It takes an approver or an admin/)).toBeVisible();
    expect(screen.queryByRole("button", { name: "It happened" })).toBeNull();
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

  it("resumes as a new execution, and says that nothing is done twice", async () => {
    const failed = run({
      status: "failed", output: null, review: null, error: "x",
      tasks: [task({ id: "t1" }), task({ id: "t2", status: "failed", tool_calls: [{ id: "c", tool: "crm.add_note", status: "executed" }] })],
    });
    const backend = server({ details: [failed], routes: { [RESUME]: run({ id: "run-2", status: "running", finished_at: null, resumed_from: "run-1" }) } });
    const { user } = show(<Execution id="run-1" />);
    await user.click(await screen.findByRole("button", { name: "Resume" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Resume this execution?" });
    expect(dialog).toHaveTextContent("1 finished task is kept. What a tool already did is not done again");
    backend.set("GET /api/backend/runs/run-1", run({ ...failed, resumed_by: "run-2" }));
    await user.click(within(dialog).getByRole("button", { name: "Resume" }));
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/executions/run-2"));
    expect(backend.to(RESUME)).toHaveLength(1);
    // It is resumed only once: the button goes, and its record names the one that took over.
    await waitFor(() => expect(screen.queryByRole("button", { name: "Resume" })).toBeNull());
    await user.click(screen.getByRole("tab", { name: "Record" }));
    expect(screen.getByRole("link", { name: "The execution after it" })).toHaveAttribute("href", "/executions/run-2");
  });

  it("says that it may have resumed when no answer came", async () => {
    const failed = run({ status: "cancelled", output: null, review: null });
    server({ details: [failed], routes: { [RESUME]: problem(504, "The startIN backend did not answer in time.", "backend_timeout") } });
    const { user } = show(<Execution id="run-1" />);
    await user.click(await screen.findByRole("button", { name: "Resume" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Resume this execution?" });
    await user.click(within(dialog).getByRole("button", { name: "Resume" }));
    expect(await within(dialog).findByText(/may have started anyway. It is safe to try again/)).toBeVisible();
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
