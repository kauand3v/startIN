"use client";

import { useSyncExternalStore } from "react";
import { useUi } from "@/stores/ui";

const QUERY = "(prefers-reduced-motion: reduce)";

const subscribe = (listener: () => void) => {
  const media = window.matchMedia(QUERY);
  media.addEventListener("change", listener);
  return () => media.removeEventListener("change", listener);
};

/** Whether movement should be kept out: the choice in Settings, or else the operating system's. */
export function useReducedMotion(): boolean {
  const preference = useUi((s) => s.motion);
  const system = useSyncExternalStore(
    subscribe,
    () => window.matchMedia(QUERY).matches,
    () => false,
  );
  return preference === "system" ? system : preference === "reduce";
}
