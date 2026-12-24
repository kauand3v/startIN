"use client";

import { Dialog } from "@/components/ui/overlay";
import { Kbd } from "@/components/ui/surface";
import { DESTINATIONS } from "@/components/shell/navigation";
import { useUi } from "@/stores/ui";
import { MODE_KEYS } from "./use-shortcuts";

const GENERAL: [keys: string[], what: string][] = [
  [["Ctrl", "K"], "Search and commands (⌘ K on a Mac)"],
  [["/"], "Write an objective"],
  [["Ctrl", "Enter"], "Execute the objective you are writing"],
  [["["], "Collapse or expand the navigation"],
  [["Esc"], "Leave Immersive or Focus"],
  [["?"], "This list"],
];

export function ShortcutsDialog() {
  const open = useUi((s) => s.shortcutsOpen);
  const setOpen = useUi((s) => s.setShortcutsOpen);
  return (
    <Dialog open={open} onOpenChange={setOpen} title="Keyboard shortcuts" className="max-w-2xl">
      <div className="mt-5 grid gap-x-10 gap-y-6 sm:grid-cols-2">
        <div className="space-y-6">
          <Group title="Anywhere" rows={GENERAL} />
          <Group title="Ways to see the Command Center" rows={MODE_KEYS.map((m) => [["m", m.key], m.label])} />
        </div>
        <Group title="Go to" rows={DESTINATIONS.map((d) => [["g", d.key], d.label])} />
      </div>
    </Dialog>
  );
}

function Group({ title, rows }: { title: string; rows: [keys: string[], what: string][] }) {
  return (
    <div>
      <h3 className="mb-2 text-sm text-ivory-mute">{title}</h3>
      <ul className="space-y-2">
        {rows.map(([keys, what]) => (
          <li key={what} className="flex items-center justify-between gap-4 text-sm">
            <span>{what}</span>
            <span className="flex shrink-0 gap-1">
              {keys.map((key) => (
                <Kbd key={key}>{key}</Kbd>
              ))}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
