import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { approval, heldTask, run, summary } from "@/test/fixtures";
import { goTo } from "@/test/navigation";
import { server, show } from "@/test/render";
import { Orchestration } from "./orchestration";

// React Flow measures the screen, which jsdom does not have: what it draws is tested in lib/graph
// and in the browser. Here it stands as a list of what it was given, and what it calls back.
vi.mock("./graph", async () => {
  const { buildGraph } = await import("@/lib/graph");
  return {
    RunGraph: ({ run, approvals, onSelect }: { run: never; approvals: never; onSelect: (id: string) => void }) => (
      <div role="group" aria-label="Graph">
        {buildGraph(run, approvals).nodes.map((node) => (
          <button key={node.id} onClick={() => onSelect(node.approval?.id ?? node.id)}>{`${node.kind}: ${node.title}`}</button>
        ))}
      </div>
    ),
  };
});

describe("orchestration", () => {
  it("draws the plan of the chosen execution, and opens any part of it", async () => {
    server({ runs: [summary()], details: [run()] });
    const { user } = show(<Orchestration />);
    await user.click(await screen.findByRole("button", { name: "Show the latest one" }));
    expect(window.location.search).toBe("?run=run-1");
    await user.click(await screen.findByRole("button", { name: /task: Size the market/ }));
    const task = await screen.findByRole("dialog", { name: "Analyst" });
    expect(task).toHaveTextContent("Map the market");
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: /^planner/ }));
    const plan = await screen.findByRole("dialog", { name: "The plan" });
    expect(within(plan).getAllByRole("listitem")).toHaveLength(2);
  });

  it("opens the decision from its place in the graph", async () => {
    goTo("/orchestration?run=run-1");
    server({ runs: [summary({ status: "running" })], details: [run({ status: "running", finished_at: null, tasks: [heldTask()] })], approvals: [approval()] });
    const { user } = show(<Orchestration />);
    await user.click(await screen.findByRole("button", { name: /^approval/ }));
    expect(await screen.findByRole("dialog", { name: "Analyst asks to use crm.add_note" })).toBeVisible();
  });

  it("shows the same execution as a timeline, and changes execution", async () => {
    goTo("/orchestration?run=run-1");
    server({ runs: [summary(), summary({ id: "run-2", objective: "Another one" })], details: [run(), run({ id: "run-2", objective: "Another one" })] });
    const { user } = show(<Orchestration />);
    await user.click(await screen.findByRole("radio", { name: "Timeline" }));
    expect(screen.queryByRole("group", { name: "Graph" })).toBeNull();
    fireEvent.change(screen.getByLabelText("Execution"), { target: { value: "run-2" } });
    await waitFor(() => expect(window.location.search).toBe("?run=run-2"));
  });

  it("invites to write the first objective in an empty workspace", async () => {
    server();
    show(<Orchestration />);
    expect(await screen.findByText("Nothing was orchestrated yet")).toBeVisible();
    expect(screen.getByRole("link", { name: "Write an objective" })).toHaveAttribute("href", "/");
  });

  it("says when the execution of a link does not exist", async () => {
    goTo("/orchestration?run=gone");
    server({ runs: [summary()] });
    show(<Orchestration />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Not found");
  });
});
