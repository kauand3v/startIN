"use client";

import { CircleStop, Download, RotateCw } from "lucide-react";
import { useState } from "react";
import { api, ApiError } from "@/lib/api/client";
import { useApprovals, useCan, useCancelRun, useResumeRun } from "@/lib/api/queries";
import type { Run } from "@/lib/api/schemas";
import { canResume, isTerminal, repeatableCalls } from "@/lib/execution";
import { agentLabel, plural } from "@/lib/format";
import { toast } from "@/stores/toasts";
import { Button, type ButtonProps } from "../ui/button";
import { ConfirmDialog, Menu, MenuItem } from "../ui/overlay";

/** What can be done with an execution in its present state, by this role. Nothing else is offered. */
export function RunActions({
  run,
  onResumed,
  size = "sm",
}: {
  run: Run;
  onResumed: (id: string) => void;
  size?: ButtonProps["size"];
}) {
  const canWrite = useCan("runs:write");
  const cancel = useCancelRun();
  const resume = useResumeRun();
  const [asking, setAsking] = useState<"cancel" | "resume" | null>(null);
  const over = isTerminal(run.status);
  const repeats = repeatableCalls(run, useApprovals().data);

  return (
    <div className="flex flex-wrap gap-2">
      {canWrite && !over && (
        <Button size={size} onClick={() => setAsking("cancel")}>
          <CircleStop className="size-3.5" aria-hidden="true" />
          Cancel
        </Button>
      )}
      {canWrite && canResume(run) && (
        <Button size={size} variant="ivory" onClick={() => setAsking("resume")}>
          <RotateCw className="size-3.5" aria-hidden="true" />
          Resume
        </Button>
      )}
      {over && <DownloadMenu run={run} size={size} />}

      <ConfirmDialog
        open={asking === "cancel"}
        onOpenChange={(open) => {
          setAsking(open ? "cancel" : null);
          cancel.reset();
        }}
        title="Cancel this execution?"
        description="Tasks in progress stop where they are. What finished is kept, and you can resume it later. A tool that already ran is not undone."
        confirm="Cancel execution"
        busy={cancel.isPending}
        error={cancel.error?.message}
        onConfirm={() =>
          cancel.mutate(run.id, {
            onSuccess: () => {
              setAsking(null);
              toast.good("Execution cancelled");
            },
          })
        }
      />

      <ConfirmDialog
        open={asking === "resume"}
        onOpenChange={(open) => {
          setAsking(open ? "resume" : null);
          resume.reset();
        }}
        title="Resume this execution?"
        description={`A new execution starts with the same plan. ${plural(
          run.tasks.filter((t) => t.status === "succeeded").length,
          "finished task",
        )} ${run.tasks.filter((t) => t.status === "succeeded").length === 1 ? "is" : "are"} kept, and the others start over.`}
        confirm={repeats.length > 0 ? "Resume anyway" : "Resume"}
        variant={repeats.length > 0 ? "danger" : "ivory"}
        busy={resume.isPending}
        error={
          resume.error &&
          `${resume.error.message}${
            resume.error instanceof ApiError && resume.error.unanswered
              ? " The new execution may have started anyway. Look at the executions before you try again."
              : ""
          }`
        }
        onConfirm={() =>
          resume.mutate(run.id, {
            onSuccess: (next) => {
              setAsking(null);
              onResumed(next.id);
            },
          })
        }
      >
        {repeats.length > 0 && (
          <div role="alert" className="mt-4 rounded-tile border border-amber/50 bg-amber/10 p-3.5 text-sm">
            <p className="font-medium">Some actions may happen twice</p>
            <p className="mt-1 text-ivory-soft">Tasks that will start over have used these tools:</p>
            <ul className="mt-2 list-disc space-y-1 pl-5">
              {repeats.map(({ task, call, why }, i) => (
                <li key={call.id ?? i}>
                  {call.tool}, by {agentLabel(task.agent)}: {why}
                </li>
              ))}
            </ul>
          </div>
        )}
      </ConfirmDialog>
    </div>
  );
}

function save(name: string, type: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1_000);
}

/** The backend makes no files. These are the run's own text and record. */
function DownloadMenu({ run, size }: { run: Run; size: ButtonProps["size"] }) {
  const name = `startin-${run.id.slice(0, 8)}`;
  return (
    <Menu
      trigger={
        <Button size={size}>
          <Download className="size-3.5" aria-hidden="true" />
          Download
        </Button>
      }
    >
      <MenuItem
        disabled={!run.output}
        onSelect={() => save(`${name}.md`, "text/markdown", `# ${run.objective}\n\n${run.output}\n`)}
      >
        Result as Markdown
      </MenuItem>
      <MenuItem onSelect={() => save(`${name}.json`, "application/json", JSON.stringify(run, null, 2))}>
        Full record as JSON
      </MenuItem>
      <MenuItem
        onSelect={async () => {
          try {
            save(`${name}-trace.json`, "application/json", JSON.stringify(await api.trace(run.id), null, 2));
          } catch (error) {
            toast.bad("The trace could not be loaded", error);
          }
        }}
      >
        Trace as JSON
      </MenuItem>
    </Menu>
  );
}
