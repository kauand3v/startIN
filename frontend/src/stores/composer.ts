import { create } from "zustand";
import type { Attachment } from "@/lib/api/schemas";

/** The objective being written. Kept here so that it survives changing page or mode. */
type Draft = {
  objective: string;
  /** Skips the planning and gives everything to this agent. Null: the Planner decides. */
  agent: string | null;
  /** The conversation the run continues. "new" starts one. Null: none. */
  conversation: string | null;
  images: Attachment[];
};

type ComposerState = Draft & {
  /** The same for every attempt to send this draft, so that a repeated request can be told apart from a new one. */
  key: string;
  set: (draft: Partial<Draft>) => void;
  reset: (keep?: Partial<Draft>) => void;
};

const empty: Draft = { objective: "", agent: null, conversation: null, images: [] };

/** randomUUID exists only over HTTPS and on localhost. */
export function newKey(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  return [...crypto.getRandomValues(new Uint8Array(16))].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export const useComposer = create<ComposerState>((set) => ({
  ...empty,
  key: newKey(),
  set: (draft) => set({ ...draft, key: newKey() }),
  reset: (keep) => set({ ...empty, ...keep, key: newKey() }),
}));
