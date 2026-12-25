"use client";

import { Button } from "@/components/ui/button";
import { AgentGlyph } from "@/components/agents/glyph";
import { useNow } from "@/hooks/use-now";
import { useCan } from "@/lib/api/queries";
import type { Approval } from "@/lib/api/schemas";
import { agentLabel, formatJson, formatAgo } from "@/lib/format";

/** A request that waits, small. It leads to the full request: nothing is decided unseen. */
export function ApprovalCard({ approval, onReview }: { approval: Approval; onReview: (approval: Approval) => void }) {
  const now = useNow(30_000);
  const canDecide = useCan("approvals:decide");
  const values = formatJson(approval.arguments ?? {}).replace(/\s+/g, " ");
  return (
    <article aria-label={`${approval.tool}, waiting for a decision`} className="rounded-tile border border-line bg-ink-raised p-3">
      <div className="flex gap-3">
        <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-ink">
          <AgentGlyph name={approval.agent ?? "system"} />
        </span>
        <div className="min-w-0 flex-1">
          <h3 className="truncate text-sm font-medium">{approval.tool}</h3>
          <p className="text-xs text-ivory-mute">
            By {agentLabel(approval.agent ?? "an agent")}, {formatAgo(approval.created_at, now)}
          </p>
          <p className="mt-1 truncate font-mono text-2xs text-ivory-soft">{values}</p>
        </div>
      </div>
      <div className="mt-2.5 flex justify-end">
        <Button size="sm" variant="ivory" onClick={() => onReview(approval)}>
          {canDecide ? "Review and decide" : "See the request"}
        </Button>
      </div>
    </article>
  );
}
