import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";

/**
 * What the interface remembers. Server data is never kept here: it stays in
 * TanStack Query. Only preferences are saved in the browser.
 */
export type Mode = "command" | "immersive" | "focus";
export type MotionPreference = "system" | "reduce" | "full";

type UiState = {
  mode: Mode;
  sidebarCollapsed: boolean;
  motion: MotionPreference;
  /** Width of the activity panel, in pixels. */
  panelWidth: number;
  /** The execution on stage. undefined: follow the one in progress. null: none. */
  currentRun: string | null | undefined;
  paletteOpen: boolean;
  shortcutsOpen: boolean;
  setMode: (mode: Mode) => void;
  toggleSidebar: () => void;
  setMotion: (motion: MotionPreference) => void;
  setPanelWidth: (width: number) => void;
  setCurrentRun: (id: string | null | undefined) => void;
  setPaletteOpen: (open: boolean) => void;
  setShortcutsOpen: (open: boolean) => void;
};

export const PANEL = { min: 280, max: 520, initial: 324 };

export const useUi = create<UiState>()(
  persist(
    (set) => ({
      mode: "command",
      sidebarCollapsed: false,
      motion: "system",
      panelWidth: PANEL.initial,
      currentRun: undefined,
      paletteOpen: false,
      shortcutsOpen: false,
      setMode: (mode) => set({ mode }),
      toggleSidebar: () => set((s) => ({ sidebarCollapsed: !s.sidebarCollapsed })),
      setMotion: (motion) => set({ motion }),
      setPanelWidth: (width) =>
        set({ panelWidth: Math.round(Math.min(PANEL.max, Math.max(PANEL.min, width))) }),
      setCurrentRun: (currentRun) => set({ currentRun }),
      setPaletteOpen: (paletteOpen) => set({ paletteOpen }),
      setShortcutsOpen: (shortcutsOpen) => set({ shortcutsOpen }),
    }),
    {
      name: "startin-preferences",
      version: 1,
      storage: createJSONStorage(() => localStorage),
      partialize: ({ sidebarCollapsed, motion, panelWidth, mode }) => ({
        sidebarCollapsed,
        motion,
        panelWidth,
        // Immersive hides the navigation: a new visit always starts with it.
        mode: mode === "immersive" ? ("command" as const) : mode,
      }),
      // Read after the first render, which must match the server's.
      skipHydration: true,
    },
  ),
);
