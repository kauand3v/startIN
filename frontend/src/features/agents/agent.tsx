"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { AgentGlyph } from "@/components/agents/glyph";
import { TaskDetail } from "@/components/execution/task-detail";
import { Page } from "@/components/shell/page";
import { Button } from "@/components/ui/button";
import { Empty, Loaded, SkeletonRows } from "@/components/ui/feedback";
import { Field, Textarea } from "@/components/ui/field";
import { Dialog, Sheet, useDialogFor } from "@/components/ui/overlay";
import { Status } from "@/components/ui/status";
import { Facts, Section } from "@/components/ui/surface";
import { RISK_SHORT } from "@/features/approvals/approval-row";
import { HISTORY, recordOf, useAgentWork, type AgentRecord } from "@/hooks/use-agent-work";
import { useNow } from "@/hooks/use-now";
import { useAgentSuspension, useCan, useRegistry, useSelf, useTools, useWorkspace } from "@/lib/api/queries";
import type { RegistryAgent, WorkspaceAgent } from "@/lib/api/schemas";
import { actorLabel, agentLabel, formatAgo, formatDateTime, formatDuration, formatNumber, humanize, modelName, plural } from "@/lib/format";
import { toast } from "@/stores/toasts";

export function Agent({ name }: { name: string }) {
  const workspace = useWorkspace();
  const agent = workspace.data?.agents.find((a) => a.name === name);
  const back = (
    <Button asChild size="sm" variant="ghost">
      <Link href="/agents">
        <ArrowLeft className="size-3.5" aria-hidden="true" />
        All agents
      </Link>
    </Button>
  );
  if (agent) return <Profile agent={agent} back={back} />;
  return (
    <Page title={agentLabel(name)} actions={back}>
      <Loaded query={workspace} rows={5}>
        {() => <Empty title="This workspace has no such agent">Its executions may still show work it did before.</Empty>}
      </Loaded>
    </Page>
  );
}

function Profile({ agent, back }: { agent: WorkspaceAgent; back: React.ReactNode }) {
  const work = useAgentWork();
  const now = work.now.get(agent.name);
  const registry = useRegistry().data;
  const entry = registry?.find((r) => r.name === agent.name);
  const record = useMemo(() => recordOf(agent.name, work.runs), [agent.name, work.runs]);

  return (
    <Page
      title={
        <span className="flex items-center gap-5">
          <AgentGlyph name={agent.name} className="size-20" />
          {agentLabel(agent.name)}
        </span>
      }
      lead={<p className="mt-3">{agent.description}</p>}
      actions={back}
    >
      <div className="grid gap-x-14 gap-y-10 lg:grid-cols-[1fr_20rem]">
        <div className="min-w-0 space-y-10">
          <Section title="Right now">
            <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
              <Status kind="agent" value={now?.phase ?? "idle"} className="text-base" />
              {now?.runId ? (
                <>
                  <span className="min-w-0 text-ivory-soft">{now.line}</span>
                  <Link href={`/?run=${now.runId}`} className="text-lime underline underline-offset-2">
                    See the execution
                  </Link>
                </>
              ) : (
                <span className="text-ivory-soft">
                  {agent.available ? "No execution in progress needs it." : "It gets no work now."}
                </span>
              )}
            </div>
          </Section>
          {agent.system ? <SystemHistory agent={agent.name} work={work} /> : <History record={record} pending={work.isPending} />}
        </div>
        <aside className="space-y-10">
          <Section title="Models">
            {agent.models.length === 0 ? (
              <p className="text-ivory-soft">It follows fixed rules and calls no model.</p>
            ) : (
              <>
                <ol className="space-y-2">
                  {agent.models.map((ref, i) => (
                    <li key={ref} className="flex items-baseline justify-between gap-3">
                      <span className="min-w-0 break-words">{modelName(ref)}</span>
                      <span className="shrink-0 text-sm text-ivory-mute">{i === 0 ? "First choice" : "If it fails"}</span>
                    </li>
                  ))}
                </ol>
                <p className="mt-3 text-sm text-ivory-mute">
                  {agent.sees_images ? "It can look at images. " : ""}The operator chooses the models. They cannot be changed here.
                </p>
              </>
            )}
          </Section>
          {!agent.system && <Tools agent={agent.name} />}
          {entry && <Registry entry={entry} />}
        </aside>
      </div>
    </Page>
  );
}

function Tools({ agent }: { agent: string }) {
  const on = useWorkspace().data?.features.tools ?? false;
  const tools = useTools();
  return (
    <Section title="Tools it may use">
      {!on ? (
        <p className="text-ivory-soft">Tools are turned off on this server.</p>
      ) : (
        <Loaded query={tools} rows={2}>
          {(all) => {
            const own = all.filter((tool) => tool.agents.includes(agent));
            if (own.length === 0) return <p className="text-ivory-soft">None.</p>;
            return (
              <ul className="space-y-3">
                {own.map((tool) => (
                  <li key={tool.name}>
                    <p>{tool.name}</p>
                    <p className="text-sm text-ivory-mute">
                      {tool.requires_approval ? "A person approves each use" : "Used without asking"}
                      {tool.risk && `, ${(RISK_SHORT[tool.risk] ?? humanize(tool.risk)).toLowerCase()}`}
                    </p>
                  </li>
                ))}
              </ul>
            );
          }}
        </Loaded>
      )}
    </Section>
  );
}

function History({ record, pending }: { record: AgentRecord; pending: boolean }) {
  const now = useNow(30_000);
  const detail = useDialogFor<AgentRecord["tasks"][number]>();
  const over = record.done + record.failed;
  return (
    <Section title="Recent work" description={`From the latest ${HISTORY} executions. The backend keeps no totals per agent.`}>
      {pending ? (
        <SkeletonRows rows={4} />
      ) : record.tasks.length === 0 ? (
        <p className="text-ivory-soft">It had no task in them.</p>
      ) : (
        <>
          <dl className="mb-6 flex flex-wrap gap-x-12 gap-y-4">
            {[
              ["Tasks", String(record.tasks.length)],
              ["Finished well", over ? `${record.done} of ${over}` : "None finished"],
              ["Typical time", formatDuration(record.medianMs)],
              ["Tokens", formatNumber(record.tokens)],
            ].map(([label, value]) => (
              <div key={label}>
                <dt className="text-sm text-ivory-mute">{label}</dt>
                <dd className="mt-0.5 text-2xl">{value}</dd>
              </div>
            ))}
          </dl>
          <ul>
            {record.tasks.map(({ run, task }) => (
              <li key={`${run.id}/${task.id}`} className="border-t border-line">
                <button type="button" onClick={() => detail.show({ run, task })} className="flex w-full items-start gap-4 py-3.5 text-left hover:bg-ivory/[0.03]">
                  <span className="min-w-0 flex-1">
                    <span className="line-clamp-2">{task.instruction}</span>
                    <span className="mt-0.5 line-clamp-1 text-sm text-ivory-mute">For: {run.objective}</span>
                  </span>
                  <span className="flex shrink-0 flex-col items-end text-sm">
                    <Status kind="task" value={task.status} />
                    <span className="text-xs text-ivory-mute">{formatAgo(task.finished_at ?? run.created_at, now)}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
      <Sheet
        open={detail.open}
        onOpenChange={detail.setOpen}
        title="Task"
        description={
          detail.subject && (
            <Link href={`/executions/${detail.subject.run.id}?task=${detail.subject.task.id}`} className="text-lime underline underline-offset-2">
              {detail.subject.run.objective}
            </Link>
          )
        }
      >
        {detail.subject && <TaskDetail task={detail.subject.task} tasks={detail.subject.run.tasks} />}
      </Sheet>
    </Section>
  );
}

/** The Planner, Reviewer and Guardian have no tasks: what they leave is on the execution itself. */
function SystemHistory({ agent, work }: { agent: string; work: ReturnType<typeof useAgentWork> }) {
  const now = useNow(30_000);
  const items = work.runs.flatMap((run) => {
    if (agent === "planner" && run.plan) return [{ run, text: `Planned ${plural(run.plan.tasks.length, "task")}`, bad: false }];
    if (agent === "reviewer" && run.review) {
      const { approved, issues } = run.review.verdict;
      return [{ run, text: approved ? "Accepted the result" : `Raised ${plural(issues.length || 1, "issue")}`, bad: !approved }];
    }
    if (agent === "guardian" && run.guardian_findings.length > 0) {
      return [{ run, text: `Blocked: ${run.guardian_findings.map((f) => humanize(f.rule)).join(", ")}`, bad: true }];
    }
    return [];
  });
  return (
    <Section title="Recent work" description={`From the latest ${HISTORY} executions.`}>
      {work.isPending ? (
        <SkeletonRows rows={4} />
      ) : items.length === 0 ? (
        <p className="text-ivory-soft">{agent === "guardian" ? "It blocked nothing in them." : "Nothing yet."}</p>
      ) : (
        <ul>
          {items.map(({ run, text, bad }) => (
            <li key={run.id} className="border-t border-line first:border-t-0">
              <Link href={`/executions/${run.id}`} className="flex items-start gap-4 py-3.5 hover:bg-ivory/[0.03]">
                <span className="min-w-0 flex-1">
                  <span className={bad ? "text-amber" : undefined}>{text}</span>
                  <span className="mt-0.5 line-clamp-1 text-sm text-ivory-mute">{run.objective}</span>
                </span>
                <span className="shrink-0 text-xs text-ivory-mute">{formatAgo(run.finished_at ?? run.created_at, now)}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

/** Its registration, where the operator registered it, and what stops it. The backend decides who may suspend. */
function Registry({ entry }: { entry: RegistryAgent }) {
  const canChange = useCan("agents:manage");
  const change = useAgentSuspension();
  const self = useSelf();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  // One by the operator covers every workspace, and is only lifted on the server.
  const suspended = entry.suspensions.some((s) => !s.by_operator);
  const close = (value: boolean) => {
    setOpen(value);
    change.reset();
  };
  return (
    <Section title="Registration">
      <Facts
        items={[
          ["Status", <Status key="s" kind="registry" value={entry.status} />],
          ...(entry.owner ? [["Owner", entry.owner] as [string, string]] : []),
          ...(entry.purpose ? [["Purpose", entry.purpose] as [string, string]] : []),
          ...(entry.version ? [["Version", entry.version] as [string, string]] : []),
          ...(entry.max_risk ? [["Highest risk", RISK_SHORT[entry.max_risk] ?? humanize(entry.max_risk)] as [string, string]] : []),
          ...(entry.expires_at ? [["Valid until", formatDateTime(entry.expires_at)] as [string, string]] : []),
        ]}
      />
      {entry.suspensions.map((s, i) => (
        <p key={i} className="mt-3 text-sm text-ivory-soft">
          {s.by_operator ? "Suspended by the operator" : `Suspended${s.suspended_by ? ` by ${actorLabel(s.suspended_by, self)}` : ""}`}
          {s.reason && `: ${s.reason}`}
        </p>
      ))}
      {canChange && (
        <Button size="sm" variant={suspended ? "outline" : "danger"} className="mt-4" onClick={() => setOpen(true)}>
          {suspended ? "Reinstate" : "Suspend"}
        </Button>
      )}
      <Dialog
        open={open}
        onOpenChange={(value) => !change.isPending && close(value)}
        title={suspended ? `Reinstate ${agentLabel(entry.name)}?` : `Suspend ${agentLabel(entry.name)}?`}
        description={
          suspended
            ? "New executions of this workspace can use it again."
            : "Executions of this workspace stop using it. It stays suspended until somebody reinstates it."
        }
      >
        {!suspended && (
          <div className="mt-4">
            <Field id="suspend-reason" label="Reason">
              {(field) => <Textarea {...field} value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />}
            </Field>
          </div>
        )}
        {change.error && (
          <p role="alert" className="mt-3 text-sm text-danger">
            {change.error.message}
          </p>
        )}
        <div className="mt-6 flex justify-end gap-2">
          <Button onClick={() => close(false)} disabled={change.isPending}>
            Keep it as it is
          </Button>
          <Button
            variant={suspended ? "ivory" : "danger"}
            busy={change.isPending}
            disabled={!suspended && !reason.trim()}
            onClick={() =>
              change.mutate(
                { name: entry.name, reason: suspended ? null : reason.trim() },
                {
                  onSuccess: (updated) => {
                    close(false);
                    setReason("");
                    toast.good(`${agentLabel(updated.name)} was ${suspended ? "reinstated" : "suspended"}`);
                  },
                },
              )
            }
          >
            {suspended ? "Reinstate" : "Suspend"}
          </Button>
        </div>
      </Dialog>
    </Section>
  );
}
