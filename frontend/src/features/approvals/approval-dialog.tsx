"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Field, Textarea } from "@/components/ui/field";
import { Dialog } from "@/components/ui/overlay";
import { Status } from "@/components/ui/status";
import { Data, Facts } from "@/components/ui/surface";
import { useNow } from "@/hooks/use-now";
import { expiryText } from "@/lib/activity";
import { ApiError } from "@/lib/api/client";
import { useCan, useDecideApproval, useRun, useSelf, useTools } from "@/lib/api/queries";
import type { Approval } from "@/lib/api/schemas";
import { approvalStatus, isWaiting } from "@/lib/execution";
import { actorLabel, agentLabel, formatDateTime, formatFull, humanize } from "@/lib/format";
import { toast } from "@/stores/toasts";
import { DoubtForm } from "./doubt";

export const RISK: Record<string, string> = {
  low_risk_read: "Low: only reads",
  sensitive_read: "Sensitive: reads protected data",
  write: "High: changes something outside startIN",
  unclassified: "Not classified: treat it as high",
};

/**
 * One request to use a tool, in full, and the decision about it. Everything
 * the tool will receive is on screen before anybody can approve it.
 */
export function ApprovalDialog({
  approval,
  open,
  onOpenChange,
}: {
  approval: Approval | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  if (!approval) return null;
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={`${agentLabel(approval.agent ?? "An agent")} asks to use ${approval.tool}`}
      className="max-w-2xl"
    >
      <ApprovalBody key={approval.id} approval={approval} onDone={() => onOpenChange(false)} />
    </Dialog>
  );
}

function ApprovalBody({ approval, onDone }: { approval: Approval; onDone: () => void }) {
  const now = useNow(1_000);
  const tool = useTools().data?.find((t) => t.name === approval.tool);
  const run = useRun(approval.run_id).data;
  const canDecide = useCan("approvals:decide");
  const self = useSelf();
  const decide = useDecideApproval();
  const [denying, setDenying] = useState(false);
  const [reason, setReason] = useState("");
  const decision = useRef<HTMLDivElement>(null);
  // A long request fills the dialog: the reason and the button that sends it come into view together.
  useEffect(() => {
    if (denying) decision.current?.scrollIntoView({ block: "end" });
  }, [denying]);
  const waiting = isWaiting(approval, now || undefined);
  const expiry = expiryText(approval, now);
  const task = run?.tasks.find((t) => t.id === approval.task_id);

  const send = (approve: boolean) =>
    decide.mutate(
      { id: approval.id, approve, reason: reason.trim() || undefined },
      {
        onSuccess: (decided) => {
          // It stays open: this is where somebody says what became of it.
          if (decided.outcome_unknown) return;
          if (!approve) toast.good(`Denied ${decided.tool}`);
          else if (decided.status === "failed") toast.bad(`${decided.tool} was approved, but failed`, new Error(decided.error ?? ""));
          else toast.good(`Approved ${decided.tool}`, decided.status === "executed" ? "It has run." : undefined);
          onDone();
        },
      },
    );

  return (
    <div className="mt-4 space-y-5">
      {tool?.description && <p className="text-base text-ivory-soft">{tool.description}</p>}
      <Facts
        items={[
          ["Status", <Status key="s" kind="approval" value={approvalStatus(approval, now || undefined)} />],
          ["Risk", tool?.risk ? (RISK[tool.risk] ?? humanize(tool.risk)) : `${humanize(approval.access ?? "unknown")} access`],
          ["Requested", formatFull(approval.created_at)],
          ...(waiting && expiry ? [["Time left", expiry] as [string, string]] : []),
          ...(approval.run_id
            ? [
                [
                  "Execution",
                  <Link key="r" href={`/executions/${approval.run_id}`} onClick={onDone} className="text-lime underline underline-offset-2">
                    {run?.objective ?? approval.run_id}
                  </Link>,
                ] as [string, React.ReactNode],
              ]
            : []),
          ...(task ? [["Task", task.instruction] as [string, string]] : []),
          ...(approval.decided_at
            ? [["Decided", `${formatDateTime(approval.decided_at)}${approval.decided_by ? ` by ${actorLabel(approval.decided_by, self)}` : ""}`] as [string, string]]
            : []),
          ...(approval.reason ? [["Reason", approval.reason] as [string, string]] : []),
        ]}
      />
      <div>
        <h3 className="mb-1.5 text-sm font-medium text-ivory-soft">What the tool will receive</h3>
        <Data value={approval.arguments ?? {}} />
      </div>
      {approval.image_labels.length > 0 || approval.run_has_images || approval.conversation_has_image_history ? (
        <p className="text-sm text-amber">
          Images were given to this execution or its conversation. These values may come from what an image says.
        </p>
      ) : null}
      {approval.result !== null && (
        <div>
          <h3 className="mb-1.5 text-sm font-medium text-ivory-soft">What it answered</h3>
          <Data value={approval.result} />
        </div>
      )}
      {approval.outcome_unknown && (
        <p role="alert" className="rounded-tile border border-danger/50 bg-danger/10 p-3 text-sm">
          The tool was called, but nobody can tell whether it acted. startIN does not send it a second time.
        </p>
      )}
      {approval.error && <p className="text-sm text-danger">{approval.error}</p>}
      {approval.outcome_unknown && approval.operation_id && (
        <DoubtForm operationId={approval.operation_id} tool={approval.tool} onDone={onDone} />
      )}
      {/* Also when the request was decided meanwhile: the person must know that their decision did not count. */}
      {decide.error && (
        <p role="alert" className="text-sm text-danger">
          {decide.error instanceof ApiError && decide.error.status === 409
            ? `${decide.error.message} Somebody may have decided it first.`
            : decide.error.message}
        </p>
      )}

      {waiting && canDecide && (
        <div ref={decision} className="scroll-mb-6 space-y-5">
          <p className="border-t border-line pt-4 text-sm text-ivory-soft">
            {run?.status === "waiting"
              ? "The execution is waiting and goes on after your decision."
              : "The tool runs as soon as you approve."}
          </p>
          {denying && (
            <Field id="reason" label="Reason, for the audit log (optional)">
              {(field) => (
                <Textarea {...field} autoFocus maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} />
              )}
            </Field>
          )}
          <div className="flex justify-end gap-2">
            {denying ? (
              <>
                <Button onClick={() => setDenying(false)} disabled={decide.isPending}>
                  Back
                </Button>
                <Button variant="danger" busy={decide.isPending} onClick={() => send(false)}>
                  Deny
                </Button>
              </>
            ) : (
              <>
                <Button onClick={() => setDenying(true)} disabled={decide.isPending}>
                  Deny
                </Button>
                <Button variant="ivory" busy={decide.isPending} onClick={() => send(true)}>
                  Approve and run
                </Button>
              </>
            )}
          </div>
        </div>
      )}
      {waiting && !canDecide && (
        <p className="border-t border-line pt-4 text-sm text-ivory-soft">
          Your role cannot decide this. It takes an approver or an admin of this workspace.
        </p>
      )}
    </div>
  );
}
