"use client";

import { Search } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import { Empty, Loaded, NotAllowed } from "@/components/ui/feedback";
import { Input, Select } from "@/components/ui/field";
import { Status } from "@/components/ui/status";
import { Data, Facts } from "@/components/ui/surface";
import { useAudit, useCan, useSelf, useWorkspace } from "@/lib/api/queries";
import type { AuditEvent } from "@/lib/api/schemas";
import { actorLabel, formatDateTime, formatFull, humanize, sentence, shortId } from "@/lib/format";
import { cn } from "@/lib/utils";

/** What the backend records, in words. An action that is not here is shown by its own name. */
const ACTIONS: Record<string, string> = {
  "run.created": "Execution started",
  "run.cancelled": "Execution cancelled",
  "run.resumed": "Execution resumed",
  "run.waiting": "Execution waits for a person",
  "run.continued": "Execution went on",
  "run.limit_exceeded": "Execution limit reached",
  "tool.called": "Tool called",
  "approval.approved": "Tool call approved",
  "approval.rejected": "Tool call denied",
  "approval.revoked": "Approval revoked",
  "approval.expired": "Request for approval expired",
  "approval.refused": "Approval refused",
  "operation.needs_review": "Action needs checking",
  "operation.resolved": "Action checked by a person",
  "access.denied": "Access denied",
  "auth.failed": "Sign-in refused",
  "document.uploaded": "Document uploaded",
  "document.deleted": "Document deleted",
  "conversation.created": "Conversation started",
  "conversation.deleted": "Conversation deleted",
  "attachment.uploaded": "Image uploaded",
  "attachment.rejected": "Image refused",
  "attachment.screened": "Image checked",
  "attachment.used": "Image used",
  "attachment.deleted": "Image deleted",
  "attachment.expired": "Image expired",
  "attachment.reconciled": "Image storage repaired",
  "api_key.created": "Key created",
  "api_key.revoked": "Key revoked",
  "consent.accepted": "Notice accepted",
  "consent.revoked": "Notice withdrawn",
  "audio.transcribed": "Audio transcribed",
  "audio.rejected": "Audio refused",
  "agent.denied": "Agent refused",
  "agent.registered": "Agent registered",
  "agent.suspended": "Agent suspended",
  "agent.reinstated": "Agent reinstated",
};
export const actionLabel = (action: string) => ACTIONS[action] ?? humanize(action);

const DAY = 86_400_000;
const PERIODS = { day: DAY, week: 7 * DAY, month: 30 * DAY };
type Period = keyof typeof PERIODS | "all";
const PAGE = 100;
/** The most the backend gives in one answer. */
const MOST = 500;

export function Audit() {
  const workspace = useWorkspace();
  const allowed = useCan("audit:read");
  const [action, setAction] = useState("");
  const [since, setSince] = useState<{ period: Period; at?: string }>({ period: "all" });
  const [outcome, setOutcome] = useState("");
  const [text, setText] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const query = useAudit({ action: action || undefined, since: since.at, limit }, allowed);

  const shown = useMemo(() => {
    const wanted = text.trim().toLowerCase();
    return (query.data ?? []).filter(
      (event) =>
        (!outcome || event.outcome === outcome) &&
        (!wanted ||
          [event.actor, event.action, event.target_id ?? "", event.request_id ?? "", JSON.stringify(event.details)].some((v) =>
            v.toLowerCase().includes(wanted),
          )),
    );
  }, [query.data, outcome, text]);

  if (workspace.data && !allowed) {
    return <NotAllowed>Only an admin of this workspace reads its audit log.</NotAllowed>;
  }
  const actions = [...new Set([...Object.keys(ACTIONS), ...(query.data ?? []).map((e) => e.action)])];
  return (
    <>
      <div className="mb-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-[14rem_11rem_11rem_1fr]">
        <Select aria-label="What happened" value={action} onChange={(e) => setAction(e.target.value)}>
          <option value="">Everything</option>
          {actions.map((name) => (
            <option key={name} value={name}>
              {actionLabel(name)}
            </option>
          ))}
        </Select>
        <Select
          aria-label="Period"
          value={since.period}
          onChange={(e) => {
            const period = e.target.value as Period;
            setSince({ period, at: period === "all" ? undefined : new Date(Date.now() - PERIODS[period]).toISOString() });
          }}
        >
          <option value="all">Any time</option>
          <option value="day">Last 24 hours</option>
          <option value="week">Last 7 days</option>
          <option value="month">Last 30 days</option>
        </Select>
        <Select aria-label="Outcome" value={outcome} onChange={(e) => setOutcome(e.target.value)}>
          <option value="">Any outcome</option>
          <option value="success">Done</option>
          <option value="denied">Denied</option>
          <option value="failure">Failed</option>
        </Select>
        <label className="relative">
          <span className="sr-only">Search the log</span>
          <Search className="pointer-events-none absolute left-3 top-3 size-4 text-ivory-mute" aria-hidden="true" />
          <Input type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder="Who, target id, request id or detail" className="pl-9" />
        </label>
      </div>
      <Loaded query={query} rows={8}>
        {(all) => (
          <>
            {shown.length === 0 ? (
              <Empty title={all.length === 0 && !action && !since.at ? "Nothing was recorded yet" : "No event matches"} />
            ) : (
              <ul aria-label="Events" className={cn(query.isPlaceholderData && "opacity-60")}>
                {shown.map((event) => (
                  <Event key={event.id} event={event} />
                ))}
              </ul>
            )}
            <div className="mt-5 flex flex-wrap items-center gap-4 text-sm text-ivory-mute">
              <span>
                {shown.length === all.length ? `${all.length} events` : `${shown.length} of the ${all.length} events loaded`}
                {all.length >= MOST && `. The backend gives the latest ${MOST}: choose an action or a period to see others.`}
              </span>
              {all.length >= limit && limit < MOST && (
                <Button size="sm" onClick={() => setLimit(Math.min(MOST, limit * 2))} busy={query.isPlaceholderData}>
                  Load more
                </Button>
              )}
            </div>
          </>
        )}
      </Loaded>
    </>
  );
}

const TARGETS: Record<string, (id: string) => string> = {
  run: (id) => `/executions/${id}`,
  approval: (id) => `/governance?approval=${id}`,
  conversation: (id) => `/workspace?conversation=${id}`,
  agent: (id) => `/agents/${id}`,
};

function Event({ event }: { event: AuditEvent }) {
  const [open, setOpen] = useState(false);
  const self = useSelf();
  const href = event.target_type && event.target_id ? TARGETS[event.target_type]?.(event.target_id) : undefined;
  return (
    <li className="border-b border-line">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="grid w-full grid-cols-[1fr_auto] items-baseline gap-x-6 gap-y-0.5 py-3 text-left text-sm hover:bg-ivory/[0.03] md:grid-cols-[9rem_1fr_12rem_7rem]"
      >
        <time dateTime={event.occurred_at} className="tabular text-ivory-mute max-md:order-3">
          {formatDateTime(event.occurred_at)}
        </time>
        <span className="min-w-0 text-base max-md:order-1">
          {actionLabel(event.action)}
          {event.target_id && (
            <span className="ml-2 text-sm text-ivory-mute">
              {event.target_type ? `${humanize(event.target_type).toLowerCase()} ` : ""}
              {shortId(event.target_id)}
            </span>
          )}
        </span>
        <span className="truncate text-ivory-soft max-md:order-4 max-md:text-right">{sentence(actorLabel(event.actor, self))}</span>
        <Status kind="outcome" value={event.outcome} className="max-md:order-2" />
      </button>
      {open && (
        <div className="grid gap-5 pb-5 md:grid-cols-2 md:pl-[10.5rem]">
          <Facts
            items={[
              ["When", formatFull(event.occurred_at)],
              ["Who", actorLabel(event.actor, self) === event.actor ? event.actor : `${sentence(actorLabel(event.actor, self))} (${event.actor})`],
              ["Action", event.action],
              [
                "Target",
                event.target_id ? (
                  href ? (
                    <Link key="t" href={href} className="break-all text-lime underline underline-offset-2">
                      {event.target_id}
                    </Link>
                  ) : (
                    <span key="t" className="break-all">{event.target_id}</span>
                  )
                ) : (
                  "None"
                ),
              ],
              ["Request", event.request_id ?? "Not recorded"],
            ]}
          />
          {Object.keys(event.details).length > 0 ? <Data value={event.details} /> : <p className="text-sm text-ivory-mute">No further detail was recorded.</p>}
        </div>
      )}
    </li>
  );
}
