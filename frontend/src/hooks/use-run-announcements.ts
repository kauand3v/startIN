"use client";

import { usePathname } from "next/navigation";
import { useEffect, useRef } from "react";
import { useRuns } from "@/lib/api/queries";
import { isTerminal } from "@/lib/execution";
import { toast } from "@/stores/toasts";
import { useUi } from "@/stores/ui";

/** Says that an execution ended to somebody who is looking at something else. */
export function useRunAnnouncements() {
  const { data } = useRuns();
  const pathname = usePathname();
  const known = useRef<Map<string, string> | null>(null);
  useEffect(() => {
    if (!data) return;
    const before = known.current;
    known.current = new Map(data.map((run) => [run.id, run.status]));
    if (!before) return; // What was already there is not news.
    const stage = new URLSearchParams(window.location.search).get("run") ?? useUi.getState().currentRun;
    for (const run of data) {
      const was = before.get(run.id);
      if (!was || isTerminal(was) || !isTerminal(run.status)) continue;
      if (pathname === `/executions/${run.id}` || (["/", "/orchestration"].includes(pathname) && stage === run.id)) continue;
      const href = `/executions/${run.id}`;
      if (run.status === "completed") toast.good("An execution is complete", run.objective, href);
      else if (run.status === "failed") toast.bad("An execution failed", new Error(run.objective), href);
    }
  }, [data, pathname]);
}
