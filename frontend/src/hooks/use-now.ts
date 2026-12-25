"use client";

import { useSyncExternalStore } from "react";

/** The time, moving on by itself once per `interval`. One clock is shared by everything that asks for the same one. */
type Clock = { now: number; subscribe: (listener: () => void) => () => void };
const clocks = new Map<number, Clock>();

function clock(interval: number): Clock {
  const known = clocks.get(interval);
  if (known) return known;
  const listeners = new Set<() => void>();
  let timer: ReturnType<typeof setInterval> | undefined;
  const created: Clock = {
    now: Date.now(),
    subscribe(listener) {
      listeners.add(listener);
      timer ??= setInterval(() => {
        created.now = Date.now();
        listeners.forEach((l) => l());
      }, interval);
      return () => {
        listeners.delete(listener);
        if (listeners.size === 0) {
          clearInterval(timer);
          timer = undefined;
        }
      };
    },
  };
  clocks.set(interval, created);
  return created;
}

export function useNow(interval = 1_000): number {
  const source = clock(interval);
  return useSyncExternalStore(
    source.subscribe,
    () => source.now,
    () => 0,
  );
}
