"use client";

import { useMemo } from "react";
import { useCurrentRun } from "@/hooks/use-current-run";
import { activityOf } from "@/lib/activity";
import { useApprovals, useRun, useTrace, useWorkspace } from "@/lib/api/queries";
import type { Approval } from "@/lib/api/schemas";
import { agentStates, progressOf } from "@/lib/execution";

const NONE: Approval[] = [];

/** Everything the Command Center shows about the execution on stage, in any of its modes. */
export function useStage() {
  const { id, select } = useCurrentRun();
  const workspace = useWorkspace();
  const runQuery = useRun(id);
  const run = id === null ? undefined : runQuery.data;
  const trace = useTrace(run).data;
  const all = useApprovals().data ?? NONE;
  const approvals = useMemo(() => all.filter((a) => a.run_id === id), [all, id]);
  const agents = workspace.data?.agents;

  return {
    id,
    select,
    run,
    runQuery,
    trace,
    approvals,
    agents,
    states: useMemo(() => agentStates(agents ?? [], run, approvals), [agents, run, approvals]),
    activity: useMemo(() => (run ? activityOf(run, trace, approvals) : []), [run, trace, approvals]),
    progress: useMemo(() => (run ? progressOf(run) : null), [run]),
  };
}

export type StageData = ReturnType<typeof useStage>;
