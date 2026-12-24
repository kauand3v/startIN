"use client";

import { AgentGlyph } from "@/components/agents/glyph";
import { Status } from "@/components/ui/status";
import { useNow } from "@/hooks/use-now";
import { expiryText } from "@/lib/activity";
import { useTools } from "@/lib/api/queries";
import type { Approval } from "@/lib/api/schemas";
import { approvalStatus, isWaiting } from "@/lib/execution";
import { agentLabel, formatAgo, formatFull, formatJson, humanize } from "@/lib/format";

export const RISK_SHORT: Record<string, string> = {
  low_risk_read: "Low risk",
  sensitive_read: "Sensitive",
  write: "High risk",
  unclassified: "Not classified",
};

/** One request in a list. It opens the full request, where the decision is made. */
export function ApprovalRow({ approval, onOpen }: { approval: Approval; onOpen: (approval: Approval) => void }) {
  const now = useNow(30_000);
  const risk = useTools().data?.find((t) => t.name === approval.tool)?.risk;
  const waiting = isWaiting(approval, now || undefined);
  return (
    <li className="border-b border-line">
      <button type="button" onClick={() => onOpen(approval)} className="flex w-full gap-4 py-4 text-left hover:bg-ivory/[0.03]">
        <AgentGlyph name={approval.agent ?? "system"} className="mt-0.5 size-6" />
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-baseline gap-x-3">
            <span className="text-base font-medium">{approval.tool}</span>
            <span className="text-sm text-ivory-soft">asked by {agentLabel(approval.agent ?? "an agent")}</span>
          </span>
          <span className="mt-0.5 block truncate font-mono text-xs text-ivory-mute">
            {formatJson(approval.arguments ?? {}).replace(/\s+/g, " ")}
          </span>
        </span>
        <span className="flex shrink-0 flex-col items-end gap-0.5 text-sm">
          <Status kind="approval" value={approvalStatus(approval, now || undefined)} />
          <span className="text-xs text-ivory-mute" title={formatFull(approval.created_at)}>
            {waiting ? expiryText(approval, now) : formatAgo(approval.decided_at ?? approval.created_at, now)}
          </span>
          <span className="text-xs text-ivory-mute">{risk ? (RISK_SHORT[risk] ?? humanize(risk)) : humanize(approval.access ?? "")}</span>
        </span>
      </button>
    </li>
  );
}
