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

/** What is happening to the draft. The field that shows it can go and come back meanwhile. */
type Progress = {
  sending: boolean;
  /** Images on their way to the server. */
  uploading: number;
  error: string | null;
  /** No answer came, so nobody knows whether an execution started. */
  unsure: boolean;
  /** Until when a second press belongs to the first one (performance.now). */
  quietUntil: number;
};

type ComposerState = Draft &
  Progress & {
    /**
     * The same for every attempt to send this draft, so that a backend that reads
     * it can tell a repeated request from a new one. Not every version does.
     */
    key: string;
    /** Whose draft it is. What ends after a sign-out must not touch the next person's. */
    owner: number;
    set: (draft: Partial<Draft>) => void;
    note: (progress: Partial<Progress>) => void;
    /** An execution took this. What was added since stays for the next one, and so does the conversation. */
    sent: (taken: Draft) => void;
    /** Starts over, for somebody else. */
    reset: (keep?: Partial<Draft>) => void;
  };

const empty: Draft = { objective: "", agent: null, conversation: null, images: [] };
const still: Progress = { sending: false, uploading: 0, error: null, unsure: false, quietUntil: 0 };

/** randomUUID exists only over HTTPS and on localhost. */
export function newKey(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  return [...crypto.getRandomValues(new Uint8Array(16))].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export const useComposer = create<ComposerState>((set) => ({
  ...empty,
  ...still,
  key: newKey(),
  owner: 0,
  set: (draft) => set({ ...draft, key: newKey() }),
  note: (progress) => set(progress),
  sent: (taken) =>
    set((now) => ({
      objective: now.objective === taken.objective ? "" : now.objective,
      agent: now.agent === taken.agent ? null : now.agent,
      images: now.images.filter((image) => !taken.images.some(({ id }) => id === image.id)),
      key: newKey(),
    })),
  reset: (keep) => set((now) => ({ ...empty, ...still, ...keep, key: newKey(), owner: now.owner + 1 })),
}));
