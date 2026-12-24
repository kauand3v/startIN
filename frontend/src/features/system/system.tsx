"use client";

import Link from "next/link";
import { RunList } from "@/components/execution/run-list";
import { Page } from "@/components/shell/page";
import { ErrorNote, Loaded, SkeletonRows } from "@/components/ui/feedback";
import { Status, StatusMark, TONE_TEXT } from "@/components/ui/status";
import { Facts, Section } from "@/components/ui/surface";
import { useNow } from "@/hooks/use-now";
import { useSystemStatus } from "@/hooks/use-system-status";
import { useApprovals, useHealth, useReadiness, useRuns, useWorkspace } from "@/lib/api/queries";
import type { Workspace } from "@/lib/api/schemas";
import { isTerminal } from "@/lib/execution";
import { formatBytes, formatDuration, formatNumber, humanize, modelName, plural } from "@/lib/format";
import { cn } from "@/lib/utils";
import { UsageSection } from "./usage";

/** What the names of the readiness checks stand for. */
const CHECKS: Record<string, string> = {
  database: "Database",
  cache: "Answer cache",
  vector_store: "Document index",
  media_storage: "Image storage",
};

export function System() {
  const status = useSystemStatus();
  const ready = useReadiness();
  const workspace = useWorkspace();
  const { data: health, error: healthError } = useHealth();
  const checks = Object.entries(ready.data?.checks ?? {});
  return (
    <Page
      title="System"
      lead={
        <span className={cn("inline-flex items-center gap-2", TONE_TEXT[status.tone])} role="status">
          <StatusMark icon={status.tone === "good" ? "check" : status.tone === "bad" ? "cross" : status.tone === "wait" ? "warning" : "clock"} />
          {status.label}
          {status.detail && <span className="text-ivory-soft">{status.detail}</span>}
        </span>
      }
    >
      <div className="grid gap-x-14 gap-y-12 lg:grid-cols-2">
        <Section title="Services">
          {ready.isPending ? (
            <SkeletonRows rows={3} />
          ) : ready.error && !ready.data ? (
            <ErrorNote error={ready.error} retry={() => void ready.refetch()} />
          ) : (
            <ul>
              <Service name="Backend" value={healthError || health?.healthy === false ? "error" : health ? "ok" : "checking"}>
                {health?.reachable
                  ? `Answered in ${formatDuration(health.latencyMs)}${workspace.data ? `. Version ${workspace.data.version}, ${workspace.data.environment}` : ""}`
                  : (health?.error ?? healthError?.message)}
              </Service>
              {checks.map(([name, value]) => (
                <Service key={name} name={CHECKS[name] ?? humanize(name)} value={value} />
              ))}
              {checks.length === 0 && ready.data && <Service name="Checks" value={ready.data.status} />}
            </ul>
          )}
        </Section>
        <Models />
        <Capacity />
        <Section title="Resource use">
          <p className="flex gap-3 text-ivory-soft">
            <StatusMark icon="dash" className="mt-0.5 text-ivory-mute" />
            <span>
              Unavailable here. Processor, memory and disk use are not part of the backend&rsquo;s API. Operators can read its Prometheus metrics when they turn
              them on.
            </span>
          </p>
        </Section>
      </div>
      <div className="mt-12 space-y-12">
        <UsageSection />
        <RecentFailures />
      </div>
    </Page>
  );
}

function Service({ name, value, children }: { name: string; value: string; children?: React.ReactNode }) {
  return (
    <li className="flex items-start justify-between gap-4 border-b border-line py-3">
      <span>
        {name}
        {children && <span className="block text-sm text-ivory-mute">{children}</span>}
      </span>
      <Status kind="check" value={value} className="mt-0.5" />
    </li>
  );
}

function Models() {
  const workspace = useWorkspace();
  return (
    <Section
      title="Models"
      action={
        <Link href="/integrations" className="text-sm text-lime underline underline-offset-2">
          All providers
        </Link>
      }
    >
      <Loaded query={workspace} rows={3}>
        {({ providers }) => {
          const models = providers.flatMap((p) => p.models);
          if (models.length === 0) return <p className="text-ivory-soft">No model is in use.</p>;
          return (
            <ul>
              {models.map((model) => {
                const bad = model.circuit === "open" || model.last_call === "failed";
                const known = model.last_call !== null;
                return (
                  <li key={model.ref} className="flex items-start justify-between gap-4 border-b border-line py-3">
                    <span className="min-w-0 break-words">{modelName(model.ref)}</span>
                    <span className={cn("inline-flex shrink-0 items-center gap-1.5 text-sm", bad ? "text-danger" : known ? "text-lime" : "text-ivory-mute")}>
                      <StatusMark icon={bad ? "cross" : known ? "check" : "dash"} />
                      {model.circuit === "open" ? "Paused after failures" : bad ? "Last call failed" : known ? "Last call answered" : "No call seen"}
                    </span>
                  </li>
                );
              })}
            </ul>
          );
        }}
      </Loaded>
    </Section>
  );
}

function limitFacts(limits: Workspace["limits"]): [string, string][] {
  const time = (seconds: number) => formatDuration(seconds * 1000);
  return [
    ["Tasks in a plan", `Up to ${limits.max_plan_tasks}`],
    ["Agents at once", `Up to ${limits.max_parallel_agents}`],
    ["Time for a task", time(limits.task_timeout_seconds)],
    ["Time for an execution", time(limits.run_timeout_seconds)],
    ["Tokens for an execution", limits.run_max_tokens === null ? "No limit" : formatNumber(limits.run_max_tokens)],
    ["Tries of a failed task", String(limits.task_retries + 1)],
    ...(limits.document_max_bytes !== null ? [["Size of a document", formatBytes(limits.document_max_bytes)] as [string, string]] : []),
  ];
}

function Capacity() {
  const workspace = useWorkspace();
  const runs = useRuns();
  const approvals = useApprovals();
  const active = runs.data?.filter((run) => !isTerminal(run.status)).length;
  return (
    <Section title="Load and limits" description="Your workspace against what the server allows.">
      <Loaded query={workspace} rows={4}>
        {({ limits, features }) => {
          const most = limits.max_active_runs_per_tenant ?? limits.max_active_runs;
          const waiting = approvals.data?.filter((a) => a.status === "pending").length;
          return (
            <>
              <div className="mb-6">
                <p className="flex items-baseline justify-between gap-4">
                  <span>Executions in progress</span>
                  <span className="tabular">
                    {active ?? "–"} of {most}
                  </span>
                </p>
                <div
                  role="meter"
                  aria-label="Executions in progress"
                  aria-valuemin={0}
                  aria-valuemax={most}
                  aria-valuenow={active ?? 0}
                  className="mt-2 h-1.5 overflow-hidden rounded-full bg-lime/15"
                >
                  <div className="h-full rounded-full bg-lime transition-[width] duration-500" style={{ width: `${Math.min(100, ((active ?? 0) / most) * 100)}%` }} />
                </div>
                <p className="mt-2 text-sm text-ivory-mute">
                  {features.tools && waiting !== undefined ? `${plural(waiting, "tool call")} ${waiting === 1 ? "waits" : "wait"} for a decision. ` : ""}
                  There is no queue: an execution over the limit is refused.
                </p>
              </div>
              <Facts items={limitFacts(limits)} />
            </>
          );
        }}
      </Loaded>
    </Section>
  );
}

function RecentFailures() {
  const runs = useRuns();
  const now = useNow(30_000);
  return (
    <Section title="Recent failures" description="Executions that failed, among the latest the backend lists.">
      <Loaded
        query={runs}
        rows={3}
        isEmpty={(all) => !all.some((run) => run.status === "failed")}
        empty={<p className="text-ivory-soft">None failed.</p>}
      >
        {(all) => <RunList runs={all.filter((run) => run.status === "failed").slice(0, 8)} now={now} />}
      </Loaded>
    </Section>
  );
}
