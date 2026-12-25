import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { Approval, Run } from "@/lib/api/schemas";
import { approval, doubt, heldTask, run, waitingRun, workspace } from "@/test/fixtures";
import { problem, server, show } from "@/test/render";
import { useToasts } from "@/stores/toasts";
import { ApprovalDialog } from "./approval-dialog";

const APPROVE = "POST /api/backend/approvals/ap-1/approve";
const REJECT = "POST /api/backend/approvals/ap-1/reject";

function open(request: Approval = approval(), options: Parameters<typeof server>[0] & { of?: Run } = {}) {
  const { of = run({ tasks: [heldTask()] }), ...rest } = options;
  const backend = server({ approvals: [request], details: [of], ...rest });
  const onOpenChange = vi.fn();
  return { backend, onOpenChange, ...show(<ApprovalDialog approval={request} open onOpenChange={onOpenChange} />) };
}

describe("a request for approval", () => {
  it("shows the agent, the tool, the risk, the execution and everything the tool would receive", async () => {
    open();
    const dialog = await screen.findByRole("dialog", { name: "Analyst asks to use crm.add_note" });
    await within(dialog).findByText("High: changes something outside startIN");
    expect(dialog).toHaveTextContent("Call back on Monday");
    expect(dialog).toHaveTextContent("c42");
    expect(await within(dialog).findByRole("link", { name: "Prepare the launch" })).toHaveAttribute("href", "/executions/run-1");
    expect(dialog).toHaveTextContent("Record the follow-up");
    expect(dialog).toHaveTextContent(/Expires in/);
  });

  it("shows as approved only what the backend answers", async () => {
    let finish = (_: unknown) => {};
    const { backend, user, onOpenChange } = open(approval(), { routes: { [APPROVE]: () => new Promise((resolve) => (finish = resolve)) } });
    await user.click(await screen.findByRole("button", { name: "Approve and run" }));
    expect(screen.getByRole("button", { name: /Approve and run/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Deny" })).toBeDisabled();
    expect(onOpenChange).not.toHaveBeenCalled();
    expect(useToasts.getState().toasts).toEqual([]);
    finish(approval({ status: "executed" }));
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(useToasts.getState().toasts).toEqual([expect.objectContaining({ tone: "good", title: "Approved crm.add_note", detail: "It has run." })]);
    expect(backend.to(APPROVE)).toHaveLength(1);
  });

  it("says that the tool failed after the approval", async () => {
    const { user } = open(approval(), { routes: { [APPROVE]: approval({ status: "failed", error: "the CRM answered 500" }) } });
    await user.click(await screen.findByRole("button", { name: "Approve and run" }));
    await waitFor(() => expect(useToasts.getState().toasts[0]).toMatchObject({ tone: "bad", detail: "the CRM answered 500" }));
  });

  it("denies with a reason, in two steps", async () => {
    const { backend, user, onOpenChange } = open(approval(), { routes: { [REJECT]: approval({ status: "rejected" }) } });
    await user.click(await screen.findByRole("button", { name: "Deny" }));
    expect(backend.to(REJECT)).toEqual([]);
    await user.type(screen.getByLabelText(/Reason/), "Wrong contact");
    await user.click(screen.getByRole("button", { name: "Deny" }));
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(backend.to(REJECT)[0]!.body).toEqual({ reason: "Wrong contact" });
  });

  it("stays open, and says so, when somebody decided first", async () => {
    const { user, onOpenChange, backend } = open(approval(), { routes: { [APPROVE]: problem(409, "approval is already rejected") } });
    await user.click(await screen.findByRole("button", { name: "Approve and run" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Approval is already rejected. Somebody may have decided it first.");
    expect(onOpenChange).not.toHaveBeenCalled();
    expect(useToasts.getState().toasts).toEqual([]);
    expect(backend.to(APPROVE)).toHaveLength(1); // Never retried on its own.
  });

  it("says so when the server wants a second person to decide", async () => {
    const reason = "someone other than who started the run must approve it (TOOL_APPROVAL_SECOND_PERSON)";
    const { user, onOpenChange } = open(approval(), { routes: { [APPROVE]: problem(403, reason) } });
    await user.click(await screen.findByRole("button", { name: "Approve and run" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Someone other than who started the run must approve it");
    expect(onOpenChange).not.toHaveBeenCalled();
    expect(useToasts.getState().toasts).toEqual([]);
  });

  it("does not pretend when the backend does not answer", async () => {
    const { user, backend } = open(approval(), { routes: { [APPROVE]: problem(502, "The startIN backend cannot be reached.", "backend_unreachable") } });
    await user.click(await screen.findByRole("button", { name: "Approve and run" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("cannot be reached");
    expect(useToasts.getState().toasts).toEqual([]);
    expect(backend.to(APPROVE)).toHaveLength(1);
  });

  it("offers no decision to a role that cannot make it", async () => {
    open(approval(), { workspace: workspace({ role: "viewer" }) });
    await screen.findByText(/It takes an approver or an admin/);
    expect(screen.queryByRole("button", { name: "Approve and run" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Deny" })).toBeNull();
  });

  it.each([
    ["expired", approval({ expires_at: new Date(Date.now() - 1000).toISOString() }), "Expired"],
    ["decided", approval({ status: "rejected", decided_at: "2026-05-04T10:00:00Z", decided_by: "key:self", reason: "Wrong contact" }), "Denied"],
  ])("offers no decision on a request that is %s", async (_name, request, label) => {
    open(request);
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByText(/High/);
    expect(dialog).toHaveTextContent(label);
    expect(screen.queryByRole("button", { name: "Approve and run" })).toBeNull();
  });

  it("asks a person to check when nobody knows whether the tool acted", async () => {
    open(approval({ status: "failed", outcome_unknown: true, decided_at: "2026-05-04T10:00:00Z" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("nobody can tell whether it acted");
    expect(screen.getByText("Needs checking")).toBeVisible();
  });

  it("stays open to be settled when the answer of an approved action was lost, and does not call it a failure", async () => {
    const lost = approval({ status: "failed", outcome_unknown: true, operation_id: "op-1", error: "the CRM closed the connection" });
    const { user, onOpenChange, backend } = open(approval(), { of: waitingRun(), routes: { [APPROVE]: lost, "POST /api/backend/operations/op-1/resolve": doubt({ status: "succeeded" }) } });
    await user.click(await screen.findByRole("button", { name: "Approve and run" }));
    await waitFor(() => expect(backend.to(APPROVE)).toHaveLength(1));
    expect(useToasts.getState().toasts).toEqual([]);
    expect(onOpenChange).not.toHaveBeenCalled();
  });

  it("records what a person found out about an approved action in doubt", async () => {
    const RESOLVE = "POST /api/backend/operations/op-1/resolve";
    const { user, onOpenChange, backend } = open(approval({ status: "failed", outcome_unknown: true, operation_id: "op-1" }), { routes: { [RESOLVE]: doubt({ status: "succeeded" }) } });
    await user.type(await screen.findByLabelText(/How you know/), "It is on the contact");
    await user.click(screen.getByRole("button", { name: "It happened" }));
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(backend.to(RESOLVE).map((c) => c.body)).toEqual([{ outcome: "done", note: "It is on the contact" }]);
  });

  it("warns when the values may come from an image", async () => {
    open(approval({ run_has_images: true }));
    expect(await screen.findByText(/may come from what an image says/)).toBeVisible();
  });

  it("says whether the execution waits for the decision", async () => {
    const first = open();
    expect(await screen.findByText("The tool runs as soon as you approve.")).toBeVisible();
    first.unmount();
    open(approval(), { of: waitingRun() });
    expect(await screen.findByText(/goes on after your decision/)).toBeVisible();
  });
});
