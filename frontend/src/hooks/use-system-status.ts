"use client";

import { useReadiness, useWorkspace } from "@/lib/api/queries";
import { humanize, modelName } from "@/lib/format";
import type { Tone } from "@/lib/status";

export type SystemStatus = { tone: Tone; label: string; detail: string | null };

/** One line about the whole system, from the backend's readiness and its model providers. */
export function useSystemStatus(): SystemStatus {
  const ready = useReadiness();
  const workspace = useWorkspace();

  if (ready.isPending) return { tone: "quiet", label: "Checking systems", detail: null };
  if (ready.isError) {
    return { tone: "bad", label: "Backend not answering", detail: ready.error.message };
  }
  const { status, checks } = ready.data;
  const broken = Object.entries(checks)
    .filter(([, value]) => value !== "ok")
    .map(([name]) => humanize(name));
  if (status === "draining") return { tone: "wait", label: "Shutting down", detail: "New work is not accepted." };
  if (status === "starting") return { tone: "wait", label: "Starting", detail: null };
  if (status !== "ready" && status !== "degraded") {
    return { tone: "bad", label: "System not ready", detail: broken.join(", ") || null };
  }
  if (broken.length > 0 || status === "degraded") {
    return { tone: "wait", label: "Some systems degraded", detail: broken.join(", ") || null };
  }
  const paused = (workspace.data?.providers ?? [])
    .flatMap((provider) => provider.models)
    .filter((model) => model.circuit === "open");
  if (paused.length > 0) {
    return {
      tone: "wait",
      label: "A model is failing",
      detail: `${paused.map((m) => modelName(m.ref)).join(", ")} is being skipped after repeated failures.`,
    };
  }
  return { tone: "good", label: "All systems operational", detail: null };
}
