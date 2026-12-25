"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect } from "react";
import { useRuns } from "@/lib/api/queries";
import { isTerminal } from "@/lib/execution";
import { useUi } from "@/stores/ui";

/**
 * The execution on stage, shared by the Command Center in its three modes and
 * by Orchestration. The address says which (`?run=`), so it can be shared and
 * survives a reload. Without it: the one last looked at, or else the newest
 * still in progress.
 */
export function useCurrentRun() {
  const params = useSearchParams();
  const pathname = usePathname();
  const router = useRouter();
  const runs = useRuns();
  const current = useUi((s) => s.currentRun);
  const setCurrent = useUi((s) => s.setCurrentRun);

  const fromUrl = params.get("run");
  useEffect(() => {
    if (fromUrl) setCurrent(fromUrl);
  }, [fromUrl, setCurrent]);

  const newest = runs.data?.find((run) => !isTerminal(run.status))?.id ?? null;
  const id = fromUrl ?? (current === undefined ? newest : current);

  const select = useCallback(
    (run: string | null) => {
      setCurrent(run);
      const next = new URLSearchParams(window.location.search);
      if (run) next.set("run", run);
      else next.delete("run");
      const query = next.toString();
      router.replace(query ? `${pathname}?${query}` : pathname, { scroll: false });
    },
    [pathname, router, setCurrent],
  );
  return { id, select };
}
