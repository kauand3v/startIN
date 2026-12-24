import { create } from "zustand";

export type Toast = { id: number; tone: "good" | "bad" | "neutral"; title: string; detail?: string; href?: string };

type ToastState = {
  toasts: Toast[];
  push: (toast: Omit<Toast, "id">) => void;
  dismiss: (id: number) => void;
};

let next = 1;

export const useToasts = create<ToastState>((set) => ({
  toasts: [],
  push: (toast) => set((s) => ({ toasts: [...s.toasts.slice(-3), { ...toast, id: next++ }] })),
  dismiss: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
}));

export const toast = {
  good: (title: string, detail?: string, href?: string) =>
    useToasts.getState().push({ tone: "good", title, detail, href }),
  bad: (title: string, error?: unknown, href?: string) =>
    useToasts.getState().push({ tone: "bad", title, detail: error instanceof Error ? error.message : undefined, href }),
  info: (title: string, detail?: string) => useToasts.getState().push({ tone: "neutral", title, detail }),
};
