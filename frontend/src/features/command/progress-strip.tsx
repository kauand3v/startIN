"use client";

import { ArrowUpRight } from "lucide-react";
import { FlowLine } from "@/components/execution/progress";
import { Button } from "@/components/ui/button";
import { isTerminal } from "@/lib/execution";
import { plural } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { StageData } from "./use-stage";

/** How the execution flows and how much of it is done. Shown only when there is one. */
export function ProgressStrip({
  stage,
  onResult,
  className,
}: {
  stage: StageData;
  onResult: () => void;
  className?: string;
}) {
  const { run, trace, progress } = stage;
  if (!run || !progress) return null;
  const over = isTerminal(run.status);
  const finished = progress.succeeded + progress.failed + progress.skipped;
  return (
    <div className={cn("flex items-stretch gap-4 rounded-panel border border-line bg-ink-panel/90 p-4", className)}>
      <div className="hidden w-32 flex-col sm:flex">
        <p className="mb-2 text-xs text-ivory-soft">Execution flow</p>
        <FlowLine trace={trace} live={!over} className="h-11 w-full" />
      </div>
      <div className="flex min-w-32 flex-col justify-center sm:border-l sm:border-line-strong sm:pl-4" aria-live="polite">
        {progress.percent === null ? (
          <p className="text-base">{over ? "It has no plan" : "Planning the work"}</p>
        ) : (
          <>
            <p className="tabular text-3xl">{progress.percent}%</p>
            <p className="text-xs text-ivory-soft">
              {finished} of {plural(progress.total, "task")} finished
            </p>
          </>
        )}
      </div>
      {over && (
        <Button variant="ivory" size="sm" onClick={onResult} className="self-center">
          {run.output ? "Read the result" : "See what happened"}
          <ArrowUpRight className="size-3.5" aria-hidden="true" />
        </Button>
      )}
    </div>
  );
}
