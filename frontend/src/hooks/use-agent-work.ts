"use client";

import { useMemo } from "react";
import { useRunDetails, useRuns, useWorkspace } from "@/lib/api/queries";
import type { Run, Task } from "@/lib/api/schemas";
import { agentStates, isTerminal, type AgentPhase } from "@/lib/execution";

/** Executions read for the agents' history. The backend keeps no statistics per agent. */
export const HISTORY = 20;

export type AgentNow = { phase: AgentPhase; line: string; runId: string | null };
export type AgentRecord = {
  /** Its tasks in the executions read, newest execution first. */
  tasks: { run: Run; task: Task }[];
  done: number;
  failed: number;
  /** Half of its finished tasks took less than this. Null: none finished. */
  medianMs: number | null;
  tokens: number;
};

const WEIGHT: Record<AgentPhase, number> = { held: 5, working: 4, queued: 3, failed: 0, done: 0, idle: 0 };

/** What each agent is doing across the executions in progress. */
export function currentWork(agents: { name: string }[], runs: Run[]): Map<string, AgentNow> {
  const result = new Map<string, AgentNow>(agents.map(({ name }) => [name, { phase: "idle", line: "Idle", runId: null }]));
  for (const run of runs) {
    if (isTerminal(run.status)) continue;
    for (const [name, state] of agentStates(agents, run)) {
      const known = result.get(name);
      if (known && WEIGHT[state.phase] > WEIGHT[known.phase]) {
        result.set(name, { phase: state.phase, line: state.line, runId: run.id });
      }
    }
  }
  return result;
}

export function recordOf(name: string, runs: Run[]): AgentRecord {
  const tasks = runs.flatMap((run) => run.tasks.filter((t) => t.agent === name && !t.reused).map((task) => ({ run, task })));
  const times = tasks.flatMap(({ task }) => (task.latency_ms !== null ? [task.latency_ms] : [])).sort((a, b) => a - b);
  const middle = times.length / 2;
  return {
    tasks,
    done: tasks.filter(({ task }) => task.status === "succeeded").length,
    failed: tasks.filter(({ task }) => task.status === "failed").length,
    medianMs:
      times.length === 0 ? null : times.length % 2 ? times[Math.floor(middle)]! : (times[middle - 1]! + times[middle]!) / 2,
    tokens: tasks.reduce((sum, { task }) => sum + (task.usage ? task.usage.prompt_tokens + task.usage.completion_tokens : 0), 0),
  };
}

export function useAgentWork() {
  const agents = useWorkspace().data?.agents;
  const runs = useRuns();
  const ids = useMemo(() => {
    const all = runs.data ?? [];
    const active = all.filter((run) => !isTerminal(run.status));
    return [...new Set([...active, ...all.slice(0, HISTORY)].map((run) => run.id))];
  }, [runs.data]);
  const details = useRunDetails(ids);
  const now = useMemo(() => currentWork(agents ?? [], details.runs), [agents, details.runs]);
  return { agents, now, runs: details.runs, isPending: runs.isPending || details.isPending, error: runs.error };
}
