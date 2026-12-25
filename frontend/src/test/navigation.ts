import { useSyncExternalStore } from "react";
import { vi } from "vitest";

/** The address, kept in jsdom's own history, for components that read or change it. */
const listeners = new Set<() => void>();
const changed = () => listeners.forEach((listener) => listener());
const go = (href: string) => {
  window.history.replaceState(null, "", href);
  changed();
};

export const router = { push: vi.fn(go), replace: vi.fn(go), refresh: vi.fn(), back: vi.fn(), prefetch: vi.fn() };
export const goTo = go;

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => void listeners.delete(listener);
};

export const useRouter = () => router;
export const usePathname = () => useSyncExternalStore(subscribe, () => window.location.pathname);
export const useSearchParams = () => new URLSearchParams(useSyncExternalStore(subscribe, () => window.location.search));
export const notFound = () => {
  throw new Error("NEXT_NOT_FOUND");
};
