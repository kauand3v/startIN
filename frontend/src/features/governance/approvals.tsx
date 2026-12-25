"use client";

import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { Empty, FeatureOff, Loaded } from "@/components/ui/feedback";
import { Segmented } from "@/components/ui/field";
import { ApprovalDialog } from "@/features/approvals/approval-dialog";
import { ApprovalRow } from "@/features/approvals/approval-row";
import { DoubtCard } from "@/features/approvals/doubt";
import { useNow } from "@/hooks/use-now";
import { useQueryState } from "@/hooks/use-query-state";
import { api } from "@/lib/api/client";
import { keys, useApprovals, useCan, useDoubts, useWorkspace } from "@/lib/api/queries";
import type { Approval } from "@/lib/api/schemas";
import { isWaiting } from "@/lib/execution";
import { toast } from "@/stores/toasts";

type Filter = "waiting" | "approved" | "denied" | "expired" | "all";

/** Which list a request belongs to. One out of time counts as expired even before the backend marks it. */
export function groupOf(approval: Approval, now: number): Exclude<Filter, "all"> {
  if (approval.status === "rejected" || approval.status === "revoked") return "denied";
  if (approval.status === "expired") return "expired";
  if (approval.status === "pending") return isWaiting(approval, now || undefined) ? "waiting" : "expired";
  return "approved";
}

export function Approvals() {
  const { data: workspace } = useWorkspace();
  const canDecide = useCan("approvals:decide");
  const approvals = useApprovals();
  const doubts = useDoubts();
  const now = useNow(5_000);
  const [filter, setFilter] = useState<Filter>("waiting");
  // The address names the request that is open, so a link to it can be sent.
  const [openId, setOpenId] = useQueryState("approval");
  const listed = approvals.data?.find((a) => a.id === openId);
  const one = useQuery({
    queryKey: [...keys.approvals, openId],
    queryFn: ({ signal }) => api.approval(openId, signal),
    enabled: Boolean(openId) && approvals.data !== undefined && !listed,
  });
  const { error } = one;
  useEffect(() => {
    if (!error) return;
    toast.bad("That approval could not be opened", error);
    setOpenId(null);
  }, [error, setOpenId]);

  const groups = useMemo(() => {
    const count = { waiting: 0, approved: 0, denied: 0, expired: 0 };
    for (const approval of approvals.data ?? []) count[groupOf(approval, now)] += 1;
    return count;
  }, [approvals.data, now]);

  if (workspace && !workspace.features.tools) {
    return (
      <FeatureOff name="Tool use" setting="TOOLS_ENABLED=true">
        Agents cannot act outside startIN, so there is nothing to approve.
      </FeatureOff>
    );
  }
  const options: { value: Filter; label: string }[] = [
    { value: "waiting", label: `Waiting (${groups.waiting})` },
    { value: "approved", label: `Approved (${groups.approved})` },
    { value: "denied", label: `Denied (${groups.denied})` },
    { value: "expired", label: `Expired (${groups.expired})` },
    { value: "all", label: "All" },
  ];
  return (
    <>
      {doubts.length > 0 && (
        <section aria-label="Needs checking" className="mb-6 max-w-2xl space-y-2">
          {doubts.map((doubt) => (
            <DoubtCard key={doubt.id} doubt={doubt} />
          ))}
        </section>
      )}
      <div className="mb-3 max-w-full overflow-x-auto">
        <Segmented label="Show" value={filter} onChange={setFilter} options={options} />
      </div>
      {!canDecide && workspace && (
        <p className="mb-3 text-sm text-ivory-soft">Your role can read requests. An approver or an admin decides them.</p>
      )}
      <Loaded query={approvals}>
        {(all) => {
          const shown = all.filter((a) => filter === "all" || groupOf(a, now) === filter);
          if (shown.length === 0) {
            return filter === "waiting" ? (
              <Empty title="Nothing waits for a decision">
                When an agent wants to use a tool that needs a person, its request appears here with everything the tool would receive.
              </Empty>
            ) : (
              <Empty title="No such request" />
            );
          }
          return (
            <ul aria-label="Requests">
              {shown.map((approval) => (
                <ApprovalRow key={approval.id} approval={approval} onOpen={(a) => setOpenId(a.id)} />
              ))}
            </ul>
          );
        }}
      </Loaded>
      <Opened approval={listed ?? one.data ?? null} open={Boolean(openId)} onClose={() => setOpenId(null)} />
    </>
  );
}

/** Keeps the last request while the dialog closes. */
function Opened({ approval, open, onClose }: { approval: Approval | null; open: boolean; onClose: () => void }) {
  const [last, setLast] = useState(approval);
  if (approval && approval !== last) setLast(approval);
  return <ApprovalDialog approval={approval ?? last} open={open && approval !== null} onOpenChange={(value) => !value && onClose()} />;
}
