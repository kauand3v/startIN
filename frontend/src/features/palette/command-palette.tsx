"use client";

import { Eye, Keyboard, PanelLeft, PenLine, Search, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { Dialog as Radix } from "radix-ui";
import { useId, useMemo, useRef, useState, type ReactNode } from "react";
import { AgentGlyph } from "@/components/agents/glyph";
import { DESTINATIONS } from "@/components/shell/navigation";
import { StatusMark, TONE_TEXT } from "@/components/ui/status";
import { useRuns, useWorkspace } from "@/lib/api/queries";
import { agentLabel, formatAgo } from "@/lib/format";
import { statusInfo } from "@/lib/status";
import { cn } from "@/lib/utils";
import { useUi } from "@/stores/ui";
import { focusComposer, MODE_KEYS } from "./use-shortcuts";

type Command = {
  id: string;
  group: string;
  label: string;
  detail?: string;
  /** More words to find it by. */
  words?: string;
  icon: ReactNode;
  run: () => void;
};

export function CommandPalette() {
  const open = useUi((s) => s.paletteOpen);
  const setOpen = useUi((s) => s.setPaletteOpen);
  return (
    <Radix.Root open={open} onOpenChange={setOpen}>
      <Radix.Portal>
        <Radix.Overlay className="fixed inset-0 z-50 bg-black/60" />
        <Radix.Content
          aria-describedby={undefined}
          className="fixed left-1/2 top-[12dvh] z-50 w-[calc(100vw-2rem)] max-w-xl -translate-x-1/2 overflow-hidden rounded-panel border border-line-strong bg-ink-raised shadow-lift"
        >
          <Radix.Title className="sr-only">Search and commands</Radix.Title>
          <Palette close={() => setOpen(false)} />
        </Radix.Content>
      </Radix.Portal>
    </Radix.Root>
  );
}

const normal = (text: string) => text.toLowerCase().normalize("NFD").replace(/\p{Diacritic}/gu, "");

function Palette({ close }: { close: () => void }) {
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const listId = useId();
  const list = useRef<HTMLUListElement>(null);
  const commands = useCommands();

  const found = useMemo(() => {
    const words = normal(query).split(/\s+/).filter(Boolean);
    const matches = commands.filter((command) => {
      const text = normal(`${command.label} ${command.detail ?? ""} ${command.words ?? ""} ${command.group}`);
      return words.every((word) => text.includes(word));
    });
    // Without a search, only the latest executions are of use.
    let runs = 0;
    return matches.filter((c) => c.group !== "Executions" || ++runs <= (words.length ? 12 : 4));
  }, [commands, query]);

  const index = Math.min(active, Math.max(0, found.length - 1));
  const choose = (command: Command | undefined) => {
    if (!command) return;
    close();
    command.run();
  };
  const move = (to: number) => {
    const next = (to + found.length) % Math.max(1, found.length);
    setActive(next);
    list.current?.querySelector(`[data-index="${next}"]`)?.scrollIntoView({ block: "nearest" });
  };

  return (
    <>
      <div className="flex items-center gap-3 border-b border-line px-4">
        <Search className="size-4 shrink-0 text-ivory-mute" aria-hidden="true" />
        <input
          autoFocus
          role="combobox"
          aria-expanded="true"
          aria-controls={listId}
          aria-activedescendant={found[index] ? `${listId}-${index}` : undefined}
          aria-label="Search and commands"
          placeholder="Search executions, agents, pages and commands"
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setActive(0);
          }}
          onKeyDown={(event) => {
            if (event.key === "ArrowDown") move(index + 1);
            else if (event.key === "ArrowUp") move(index - 1);
            else if (event.key === "Enter") choose(found[index]);
            else return;
            event.preventDefault();
          }}
          className="h-14 flex-1 bg-transparent text-base placeholder:text-ivory-mute focus:outline-none"
        />
      </div>
      <ul ref={list} id={listId} role="listbox" aria-label="Results" className="max-h-[52dvh] overflow-y-auto p-2">
        {found.map((command, i) => (
          <li key={command.id} role="presentation">
            {(i === 0 || found[i - 1]!.group !== command.group) && (
              <p className="px-2.5 pb-1 pt-2.5 text-xs text-ivory-mute">{command.group}</p>
            )}
            <div
              id={`${listId}-${i}`}
              data-index={i}
              role="option"
              aria-selected={i === index}
              onPointerMove={() => setActive(i)}
              onClick={() => choose(command)}
              className={cn(
                "flex cursor-pointer items-center gap-3 rounded-lg px-2.5 py-2 text-base",
                i === index && "bg-ivory/[0.08]",
              )}
            >
              <span className="grid size-5 shrink-0 place-items-center text-ivory-soft">{command.icon}</span>
              <span className="min-w-0 flex-1 truncate">{command.label}</span>
              {command.detail && <span className="shrink-0 text-sm text-ivory-mute">{command.detail}</span>}
            </div>
          </li>
        ))}
        {found.length === 0 && (
          <li role="presentation" className="px-2.5 py-6 text-base text-ivory-soft">
            Nothing matches “{query}”.
          </li>
        )}
      </ul>
    </>
  );
}

function useCommands(): Command[] {
  const router = useRouter();
  const runs = useRuns().data;
  const agents = useWorkspace().data?.agents;
  return useMemo(() => {
    const ui = useUi.getState();
    const overview = () => router.push(`/${window.location.pathname === "/" ? window.location.search : ""}`);
    const icon = "size-4";
    return [
      {
        id: "new",
        group: "Commands",
        label: "Write an objective",
        words: "new run execute start",
        icon: <PenLine className={icon} />,
        run: () => {
          if (ui.mode === "focus") ui.setMode("command");
          router.push("/");
          setTimeout(focusComposer, 250);
        },
      },
      ...MODE_KEYS.map(({ mode, label, about }) => ({
        id: `mode-${mode}`,
        group: "Commands",
        label: `Switch to ${label}`,
        detail: about,
        words: "mode view",
        icon: <Eye className={icon} />,
        run: () => {
          ui.setMode(mode);
          overview();
        },
      })),
      {
        id: "clear",
        group: "Commands",
        label: "Clear the stage",
        detail: "Stop showing an execution",
        words: "deselect close none",
        icon: <X className={icon} />,
        run: () => {
          ui.setCurrentRun(null);
          router.push("/");
        },
      },
      {
        id: "sidebar",
        group: "Commands",
        label: "Collapse or expand the navigation",
        words: "sidebar menu",
        icon: <PanelLeft className={icon} />,
        run: () => useUi.getState().toggleSidebar(),
      },
      {
        id: "shortcuts",
        group: "Commands",
        label: "Keyboard shortcuts",
        words: "help keys",
        icon: <Keyboard className={icon} />,
        run: () => ui.setShortcutsOpen(true),
      },
      ...DESTINATIONS.map(({ href, label, about, icon: Icon }) => ({
        id: href,
        group: "Pages",
        label,
        detail: about,
        icon: <Icon className={icon} />,
        run: () => router.push(href),
      })),
      ...(agents ?? []).map((agent) => ({
        id: `agent-${agent.name}`,
        group: "Agents",
        label: agentLabel(agent.name),
        words: agent.description,
        icon: <AgentGlyph name={agent.name} />,
        run: () => router.push(`/agents/${encodeURIComponent(agent.name)}`),
      })),
      ...(runs ?? []).map((run) => {
        const status = statusInfo("run", run.status);
        return {
          id: run.id,
          group: "Executions",
          label: run.objective,
          detail: formatAgo(run.created_at),
          words: `${run.id} ${status.label}`,
          icon: <StatusMark icon={status.icon} className={TONE_TEXT[status.tone]} />,
          run: () => router.push(`/executions/${run.id}`),
        };
      }),
    ];
  }, [router, runs, agents]);
}
