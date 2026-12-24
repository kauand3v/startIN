"use client";

import { Focus, LayoutPanelLeft, Orbit } from "lucide-react";
import { MODE_KEYS } from "@/features/palette/use-shortcuts";
import { Segmented } from "@/components/ui/field";
import { useUi, type Mode } from "@/stores/ui";

const ICONS: Record<Mode, React.ReactNode> = {
  command: <LayoutPanelLeft className="size-4" aria-hidden="true" />,
  immersive: <Orbit className="size-4" aria-hidden="true" />,
  focus: <Focus className="size-4" aria-hidden="true" />,
};

/** The three ways to see the same execution. Changing it changes nothing in the execution. */
export function ModeSwitch({ className }: { className?: string }) {
  const mode = useUi((s) => s.mode);
  const setMode = useUi((s) => s.setMode);
  return (
    <Segmented
      label="View"
      value={mode}
      onChange={setMode}
      className={className}
      options={MODE_KEYS.map(({ mode: value, label, about }) => ({
        value,
        // On a phone the three icons stand alone, and their names are still read out.
        label: <span className="max-sm:sr-only">{label}</span>,
        icon: ICONS[value],
        hint: about,
      }))}
    />
  );
}
