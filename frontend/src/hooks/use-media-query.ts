"use client";

import { useCallback, useSyncExternalStore } from "react";

/** Whether the screen matches. `initial` is what the server assumes. */
export function useMediaQuery(query: string, initial = false): boolean {
  const subscribe = useCallback(
    (listener: () => void) => {
      const media = window.matchMedia(query);
      media.addEventListener("change", listener);
      return () => media.removeEventListener("change", listener);
    },
    [query],
  );
  return useSyncExternalStore(
    subscribe,
    () => window.matchMedia(query).matches,
    () => initial,
  );
}
