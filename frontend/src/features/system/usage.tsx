"use client";

import { useState } from "react";
import { Loaded } from "@/components/ui/feedback";
import { Segmented } from "@/components/ui/field";
import { Section } from "@/components/ui/surface";
import { Tooltip } from "@/components/ui/tooltip";
import { useNow } from "@/hooks/use-now";
import { useCan, useUsage, useWorkspace } from "@/lib/api/queries";
import type { UsageReport } from "@/lib/api/schemas";
import { formatCompact, formatCost, formatNumber, modelName, plural } from "@/lib/format";

const DAYS = { week: 7, month: 30 };
type Period = keyof typeof DAYS;
type Group = UsageReport["groups"][number];

const tokens = (group: Pick<Group, "prompt_tokens" | "completion_tokens">) => group.prompt_tokens + group.completion_tokens;

/** Every day of the period, those without calls too: a gap must look like one. */
export function everyDay(groups: Group[], since: string, now: number): { day: string; group: Group | null }[] {
  const byDay = new Map(groups.map((g) => [g.key.slice(0, 10), g]));
  const days: { day: string; group: Group | null }[] = [];
  for (let at = new Date(since).getTime(); ; at += 86_400_000) {
    const day = new Date(Math.min(at, now)).toISOString().slice(0, 10);
    if (days.at(-1)?.day !== day) days.push({ day, group: byDay.get(day) ?? null });
    if (at >= now) return days;
  }
}

const start = (period: Period) => new Date(Date.now() - (DAYS[period] - 1) * 86_400_000).toISOString().slice(0, 10) + "T00:00:00Z";
const dayLabel = (day: string) =>
  new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone: "UTC" }).format(new Date(`${day}T00:00:00Z`));

export function UsageSection() {
  const workspace = useWorkspace();
  const allowed = useCan("usage:read");
  const [{ period, since }, setPeriod] = useState<{ period: Period; since: string }>(() => ({ period: "week", since: start("week") }));
  const now = useNow(60_000);
  const byDay = useUsage({ since, group_by: "day" }, allowed);
  const byModel = useUsage({ since, group_by: "model" }, allowed);

  return (
    <Section
      title="Model use and cost"
      description="Counted by the backend for this workspace, in UTC days. It includes document uploads and searches."
      action={
        allowed && (
          <Segmented
            label="Period"
            value={period}
            onChange={(next) => setPeriod({ period: next, since: start(next) })}
            options={[
              { value: "week", label: "7 days" },
              { value: "month", label: "30 days" },
            ]}
          />
        )
      }
    >
      {!allowed ? (
        workspace.data && <p className="text-ivory-soft">Only an admin of this workspace sees its use and cost.</p>
      ) : (
        <div className="grid gap-x-14 gap-y-10 lg:grid-cols-[1.4fr_1fr]">
          <Loaded query={byDay} rows={4}>
            {(report) => (
              <div>
                <p className="mb-6 text-lg">
                  <span className="text-3xl">{formatCost(report.total.cost, report.currency)}</span>
                  <span className="ml-3 text-ivory-mute">
                    {formatNumber(tokens(report.total))} tokens in {plural(report.total.calls, "call")}
                  </span>
                </p>
                <Days report={report} days={everyDay(report.groups, since, now)} />
                {report.total.unpriced_calls > 0 && (
                  <p className="mt-4 text-sm text-ivory-mute">
                    {plural(report.total.unpriced_calls, "call")} went to models without a price on this server, and {report.total.unpriced_calls === 1 ? "is" : "are"} not in the cost.
                  </p>
                )}
              </div>
            )}
          </Loaded>
          <Loaded query={byModel} rows={3} isEmpty={(r) => r.groups.length === 0} empty={<p className="text-ivory-soft">No model was called in this period.</p>}>
            {(report) => <ByModel report={report} />}
          </Loaded>
        </div>
      )}
    </Section>
  );
}

/** Tokens per day. One series, so its heading names it and there is no legend. */
function Days({ days, report }: { days: ReturnType<typeof everyDay>; report: UsageReport }) {
  const top = Math.max(1, ...days.map((d) => (d.group ? tokens(d.group) : 0)));
  const describe = ({ day, group }: (typeof days)[number]) =>
    group
      ? `${dayLabel(day)}: ${formatNumber(tokens(group))} tokens, ${plural(group.calls, "call")}, ${formatCost(group.cost, report.currency)}`
      : `${dayLabel(day)}: no calls`;
  return (
    <figure>
      <figcaption className="mb-3 flex justify-between text-sm text-ivory-mute">
        <span>Tokens per day</span>
        <span className="tabular">Highest {formatCompact(top)}</span>
      </figcaption>
      <ul className="flex h-36 items-end gap-0.5 border-b border-line-strong">
        {days.map((entry) => {
          const value = entry.group ? tokens(entry.group) : 0;
          return (
            <li key={entry.day} className="flex h-full flex-1 items-end">
              <Tooltip text={describe(entry)}>
                {/* The whole column answers to the pointer, not only the bar. */}
                <button type="button" aria-label={describe(entry)} className="group flex h-full w-full items-end justify-center">
                  <span
                    className="block w-full max-w-9 rounded-t bg-lime/80 transition-[height] duration-500 group-hover:bg-lime group-focus-visible:bg-lime"
                    style={{ height: value ? `max(3px, ${(value / top) * 100}%)` : 0 }}
                  />
                </button>
              </Tooltip>
            </li>
          );
        })}
      </ul>
      <div className="mt-2 flex justify-between text-xs text-ivory-mute">
        <span>{dayLabel(days[0]!.day)}</span>
        <span>{dayLabel(days.at(-1)!.day)}</span>
      </div>
    </figure>
  );
}

function ByModel({ report }: { report: UsageReport }) {
  const sorted = [...report.groups].sort((a, b) => tokens(b) - tokens(a));
  const top = Math.max(1, ...sorted.map(tokens));
  return (
    <table className="w-full self-start text-sm">
      <thead className="text-left text-xs text-ivory-mute">
        <tr className="border-b border-line">
          <th className="pb-2 font-normal">Model</th>
          <th className="pb-2 text-right font-normal">Calls</th>
          <th className="pb-2 text-right font-normal">Tokens</th>
          <th className="pb-2 text-right font-normal">Cost</th>
        </tr>
      </thead>
      <tbody className="tabular">
        {sorted.map((group) => (
          <tr key={group.key} className="border-b border-line align-top">
            <td className="w-1/2 py-3 pr-4">
              <span className="break-words">{modelName(group.key)}</span>
              <span aria-hidden="true" className="mt-1.5 block h-1 rounded-full bg-lime/80" style={{ width: `${Math.max(2, (tokens(group) / top) * 100)}%` }} />
            </td>
            <td className="py-3 text-right">{formatNumber(group.calls)}</td>
            <td className="py-3 pl-3 text-right">{formatCompact(tokens(group))}</td>
            <td className="py-3 pl-3 text-right">{formatCost(group.cost, report.currency)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
