"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { DESTINATIONS } from "@/components/shell/navigation";
import { useUi, type Mode } from "@/stores/ui";

export const COMPOSER_ID = "objective";

/** "m" and then a letter: the three ways to see the Command Center. */
export const MODE_KEYS: { key: string; mode: Mode; label: string; about: string }[] = [
  { key: "c", mode: "command", label: "Command", about: "Agents, activity, approvals and the composer" },
  { key: "i", mode: "immersive", label: "Immersive", about: "The agents over the whole screen" },
  { key: "f", mode: "focus", label: "Focus", about: "One execution, step by step" },
];

const SEQUENCE_MS = 1_200;

const isTyping = (target: EventTarget | null) =>
  target instanceof HTMLElement &&
  (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName));

/** Moves the cursor to the composer, wherever the person is. */
export function focusComposer(): boolean {
  const field = document.getElementById(COMPOSER_ID);
  field?.focus();
  return field !== null;
}

export function useShortcuts() {
  const router = useRouter();
  useEffect(() => {
    let prefix: "g" | "m" | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const start = (key: "g" | "m") => {
      prefix = key;
      clearTimeout(timer);
      timer = setTimeout(() => (prefix = null), SEQUENCE_MS);
    };

    const onKeyDown = (event: KeyboardEvent) => {
      // Somebody had a use for this key, such as Escape in a dialog that is closed by now.
      if (event.defaultPrevented) return;
      const ui = useUi.getState();
      const key = event.key.toLowerCase();
      if ((event.metaKey || event.ctrlKey) && key === "k") {
        event.preventDefault();
        ui.setPaletteOpen(!ui.paletteOpen);
        return;
      }
      if (event.metaKey || event.ctrlKey || event.altKey || isTyping(event.target)) return;
      // A dialog has the keyboard while it is open.
      if (document.querySelector('[role="dialog"], [role="alertdialog"], [role="menu"]')) return;

      if (prefix) {
        const sequence = prefix;
        prefix = null;
        clearTimeout(timer);
        if (sequence === "g") {
          const to = DESTINATIONS.find((d) => d.key === key);
          if (to) {
            event.preventDefault();
            router.push(to.href);
          }
        } else {
          const to = MODE_KEYS.find((m) => m.key === key);
          if (to) {
            event.preventDefault();
            ui.setMode(to.mode);
            router.push(`/${window.location.pathname === "/" ? window.location.search : ""}`);
          }
        }
        return;
      }
      if (key === "g" || key === "m") start(key);
      else if (key === "/" || key === "n") {
        event.preventDefault();
        if (!focusComposer()) {
          router.push("/");
          setTimeout(focusComposer, 400);
        }
      } else if (key === "[") ui.toggleSidebar();
      else if (event.key === "?") ui.setShortcutsOpen(true);
      else if (key === "escape" && ui.mode !== "command" && window.location.pathname === "/") ui.setMode("command");
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      clearTimeout(timer);
    };
  }, [router]);
}
