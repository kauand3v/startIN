"use client";

import Link from "next/link";
import { useState } from "react";
import { AgentGlyph } from "@/components/agents/glyph";
import { Button } from "@/components/ui/button";
import { Field, Textarea } from "@/components/ui/field";
import { Dialog } from "@/components/ui/overlay";
import { Data, Facts } from "@/components/ui/surface";
import { useNow } from "@/hooks/use-now";
import { ApiError } from "@/lib/api/client";
import { useCan, useResolveOperation, useRun } from "@/lib/api/queries";
import type { Operation } from "@/lib/api/schemas";
import { agentLabel, formatAgo, formatFull } from "@/lib/format";
import { toast } from "@/stores/toasts";

/**
 * An action in doubt: it was sent, and no answer says whether it happened.
 * startIN does not send it again. A person looks in the tool and says what
 * became of it, and an execution that waits for that goes on.
 */
export function DoubtCard({ doubt }: { doubt: Operation }) {
  const now = useNow(30_000);
  const canDecide = useCan("approvals:decide");
  const [open, setOpen] = useState(false);
  return (
    <article aria-label={`${doubt.tool}, needs checking`} className="rounded-tile border border-line bg-ink-raised p-3">
      <div className="flex gap-3">
        <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-ink">
          <AgentGlyph name={doubt.agent ?? "system"} />
        </span>
        <div className="min-w-0 flex-1">
          <h3 className="truncate text-sm font-medium">{doubt.tool}</h3>
          <p className="text-xs text-ivory-mute">
            By {agentLabel(doubt.agent ?? "an agent")}, {formatAgo(doubt.started_at ?? doubt.created_at, now)}
          </p>
          <p className="mt-1 text-xs text-ivory-soft">Nobody knows whether it happened.</p>
        </div>
      </div>
      <div className="mt-2.5 flex justify-end">
        <Button size="sm" variant="ivory" onClick={() => setOpen(true)}>
          {canDecide ? "Say what happened" : "See the action"}
        </Button>
      </div>
      <Dialog open={open} onOpenChange={setOpen} title={`Did ${doubt.tool} happen?`} className="max-w-2xl">
        <DoubtBody doubt={doubt} onDone={() => setOpen(false)} />
      </Dialog>
    </article>
  );
}

function DoubtBody({ doubt, onDone }: { doubt: Operation; onDone: () => void }) {
  const run = useRun(doubt.run_id).data;
  return (
    <div className="mt-4 space-y-5">
      <Facts
        items={[
          ["Asked by", agentLabel(doubt.agent ?? "An agent")],
          ["Sent", formatFull(doubt.started_at)],
          ...(doubt.run_id
            ? [
                [
                  "Execution",
                  <Link key="r" href={`/executions/${doubt.run_id}`} onClick={onDone} className="text-lime underline underline-offset-2">
                    {run?.objective ?? doubt.run_id}
                  </Link>,
                ] as [string, React.ReactNode],
              ]
            : []),
        ]}
      />
      <div>
        <h3 className="mb-1.5 text-sm font-medium text-ivory-soft">What the tool received</h3>
        <Data value={doubt.arguments ?? {}} />
      </div>
      {doubt.record?.error && <p className="break-words text-sm text-danger">{doubt.record.error}</p>}
      <DoubtForm operationId={doubt.id} tool={doubt.tool} onDone={onDone} />
    </div>
  );
}

/** Records what a person found out. Also part of the dialog of an approved request whose outcome is not known. */
export function DoubtForm({ operationId, tool, onDone }: { operationId: string; tool: string; onDone: () => void }) {
  const canDecide = useCan("approvals:decide");
  const resolve = useResolveOperation();
  const [note, setNote] = useState("");
  if (!canDecide) {
    return (
      <p className="border-t border-line pt-4 text-sm text-ivory-soft">
        Your role cannot settle this. It takes an approver or an admin of this workspace.
      </p>
    );
  }
  // Awaited, and not given to the mutation: once it is settled the list drops the action, and this form with it.
  const settle = async (outcome: "done" | "not_done") => {
    try {
      await resolve.mutateAsync({ id: operationId, outcome, note: note.trim() || undefined });
      toast.good(outcome === "done" ? `Recorded that ${tool} happened` : `Recorded that ${tool} did not happen`);
      onDone();
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) toast.bad("Somebody may have settled it first", error);
    }
  };
  return (
    <div className="space-y-5">
      <p className="border-t border-line pt-4 text-sm text-ivory-soft">
        Look in the tool itself, and then say what you found. Nothing is sent again. An execution that waits for this goes on with your answer.
      </p>
      <Field id="doubt-note" label="How you know, for the record (optional)">
        {(field) => <Textarea {...field} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />}
      </Field>
      {resolve.error && (
        <p role="alert" className="text-sm text-danger">
          {resolve.error.message}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <Button busy={resolve.isPending && resolve.variables.outcome === "not_done"} disabled={resolve.isPending} onClick={() => void settle("not_done")}>
          It did not happen
        </Button>
        <Button
          variant="ivory"
          busy={resolve.isPending && resolve.variables.outcome === "done"}
          disabled={resolve.isPending}
          onClick={() => void settle("done")}
        >
          It happened
        </Button>
      </div>
    </div>
  );
}
