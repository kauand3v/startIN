import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { approval, doubt, tool, workspace } from "@/test/fixtures";
import { goTo } from "@/test/navigation";
import { problem, server, show } from "@/test/render";
import { useToasts } from "@/stores/toasts";
import { groupOf } from "./approvals";
import { Governance } from "./governance";

const requests = [
  approval({ id: "w", tool: "crm.add_note" }),
  approval({ id: "d", tool: "mail.send", status: "rejected" }),
  approval({ id: "x", tool: "crm.delete", expires_at: new Date(Date.now() - 1000).toISOString() }),
  approval({ id: "e", tool: "crm.update", status: "executed" }),
  approval({ id: "f", tool: "crm.merge", status: "failed" }),
];

describe("approvals", () => {
  it("are sorted by what became of them", () => {
    expect(requests.map((r) => groupOf(r, Date.now()))).toEqual(["waiting", "denied", "expired", "approved", "approved"]);
  });

  it("show first the ones that wait, and count each kind", async () => {
    server({ approvals: requests });
    const { user } = show(<Governance />);
    const list = await screen.findByRole("list", { name: "Requests" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(1);
    for (const name of ["Waiting (1)", "Approved (2)", "Denied (1)", "Expired (1)"]) expect(screen.getByRole("radio", { name })).toBeVisible();
    await user.click(screen.getByRole("radio", { name: "Expired (1)" }));
    expect(screen.getByRole("list", { name: "Requests" })).toHaveTextContent("crm.delete");
  });

  it("come after the actions nobody knows the outcome of", async () => {
    server({ approvals: requests, routes: { "GET /api/backend/operations": [doubt()] } });
    show(<Governance />);
    expect(within(await screen.findByRole("region", { name: "Needs checking" })).getByRole("article")).toHaveTextContent("crm.add_note");
    expect(screen.getByRole("tab", { name: /Approvals/ })).toHaveTextContent("2");
  });

  it("open from a link, also one that is not in the list", async () => {
    goTo("/governance?approval=old");
    server({ approvals: requests, routes: { "GET /api/backend/approvals/old": approval({ id: "old", tool: "crm.archive", status: "executed" }) } });
    const { user } = show(<Governance />);
    expect(await screen.findByRole("dialog", { name: "Analyst asks to use crm.archive" })).toBeVisible();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(window.location.search).toBe(""));
  });

  it("say when a linked request is not there", async () => {
    goTo("/governance?approval=gone");
    server({ approvals: requests });
    show(<Governance />);
    await waitFor(() => expect(useToasts.getState().toasts).toEqual([expect.objectContaining({ title: "That approval could not be opened" })]));
    expect(window.location.search).toBe("");
  });

  it("are not said to be empty when tools are off", async () => {
    server({ workspace: workspace({ features: { tools: false } }) });
    show(<Governance />);
    expect(await screen.findByText("Tool use is turned off on this server")).toBeVisible();
    expect(screen.getByText("TOOLS_ENABLED=true")).toBeVisible();
  });
});

describe("permissions", () => {
  it("are the ones the backend reports, and which agent may use which tool", async () => {
    goTo("/governance?tab=permissions");
    server({ workspace: workspace({ role: "viewer" }), routes: { "GET /api/backend/tools": [tool({ agents: ["analyst"] }), tool({ name: "crm.get", requires_approval: false, risk: "low_risk_read" })] } });
    show(<Governance />);
    await screen.findByText("Viewer");
    expect(screen.getByText(/See executions, their steps and results/).closest("li")).toHaveTextContent("(allowed)");
    expect(screen.getByText(/Approve or deny tool calls/).closest("li")).toHaveTextContent("(not allowed)");
    expect((await screen.findByText("crm.add_note")).closest("li")).toHaveTextContent("A person approves");
    expect(screen.getByText("crm.get").closest("li")).toHaveTextContent("Used without asking");
  });

  it("say when everybody shares one key", async () => {
    goTo("/governance?tab=permissions");
    server({ workspace: workspace({ principal: { auth_mode: "shared_key" } }) });
    show(<Governance />);
    expect(await screen.findByText(/the audit log cannot tell who used it/)).toBeVisible();
  });
});

describe("the audit log", () => {
  const event = (id: number, changes = {}) => ({
    id, occurred_at: "2026-05-04T10:00:00Z", actor: "key:self", action: "run.created", outcome: "success", target_type: "run", target_id: `run-${id}`, details: {}, ...changes,
  });
  const log = [event(1), event(2, { action: "access.denied", outcome: "denied", actor: "key:747121d9dce6", target_id: null, details: { permission: "audit:read" } }), event(3, { action: "future.thing" })];
  const items = () => within(screen.getByRole("list", { name: "Events" })).getAllByRole("listitem");

  it("filters on the server by action, and here by outcome and text", async () => {
    goTo("/governance?tab=audit");
    const backend = server({ routes: { "GET /api/backend/audit": log } });
    const { user } = show(<Governance />);
    await screen.findByRole("list", { name: "Events" });
    expect(items()).toHaveLength(3);
    expect(items()[2]).toHaveTextContent("Future thing");
    await user.selectOptions(screen.getByLabelText("Outcome"), "denied");
    expect(items()).toHaveLength(1);
    expect(items()[0]).toHaveTextContent("Access denied");
    await user.selectOptions(screen.getByLabelText("Outcome"), "");
    await user.type(screen.getByLabelText("Search the log"), "run-1");
    expect(items()).toHaveLength(1);
    await user.selectOptions(screen.getByLabelText("What happened"), "access.denied");
    await waitFor(() => expect(backend.to("GET /api/backend/audit").at(-1)!.search.get("action")).toBe("access.denied"));
  });

  it("is closed to other roles without asking the backend for it", async () => {
    goTo("/governance?tab=audit");
    const backend = server({ workspace: workspace({ role: "member" }) });
    show(<Governance />);
    expect(await screen.findByText("Your role cannot see this")).toBeVisible();
    expect(backend.to("GET /api/backend/audit")).toEqual([]);
  });

  it("shows a refusal by the backend as one, whatever the role seemed to allow", async () => {
    goTo("/governance?tab=audit");
    server({ routes: { "GET /api/backend/audit": problem(403, "the member role does not allow audit:read") } });
    show(<Governance />);
    expect(await screen.findByRole("alert")).toHaveTextContent("The member role does not allow audit:read.");
  });
});
