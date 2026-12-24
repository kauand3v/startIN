"use client";

import dynamic from "next/dynamic";
import { ContextMenu } from "radix-ui";
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { AgentGlyph } from "@/components/agents/glyph";
import { StatusMark, TONE_TEXT } from "@/components/ui/status";
import { Boundary } from "@/components/ui/boundary";
import { HUE_VAR, identityOf } from "@/design/identity";
import { useReducedMotion } from "@/hooks/use-reduced-motion";
import type { AgentPhase, AgentState, Handoff } from "@/lib/execution";
import { agentLabel } from "@/lib/format";
import { statusInfo } from "@/lib/status";
import { cn } from "@/lib/utils";
import { curve, stageLayout, type StageLayout, type StageMode } from "./layout";

// three.js is large: it is loaded after the page, and never on the server.
const AgentCanvas = dynamic(() => import("./agent-canvas"), { ssr: false });

export type AgentAction = { label: string; run: (name: string) => void };

type Props = {
  states: Map<string, AgentState>;
  handoffs: Handoff[];
  progress: number | null;
  mode: StageMode;
  selected: string | null;
  onSelect: (name: string) => void;
  /** Offered on a right click. */
  actions: AgentAction[];
  className?: string;
};

let webgl: boolean | undefined;
function hasWebGL(): boolean {
  if (webgl === undefined) {
    try {
      const context = document.createElement("canvas").getContext("webgl2");
      webgl = context !== null;
      context?.getExtension("WEBGL_lose_context")?.loseContext();
    } catch {
      webgl = false;
    }
  }
  return webgl;
}
const never = () => () => {};

/** The agents, where they stand, who hands work to whom, and what each one is doing. */
export function Stage({ states, handoffs, progress, mode, selected, onSelect, actions, className }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState<{ width: number; height: number } | null>(null);
  const [hovered, setHovered] = useState<string | null>(null);
  const [broken, setBroken] = useState(false);
  const still = useReducedMotion();
  const canDraw = useSyncExternalStore(never, hasWebGL, () => false) && !broken;

  useEffect(() => {
    const element = box.current!;
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry!.contentRect;
      if (width > 0 && height > 0) setSize({ width, height });
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  // The states are new objects at every answer. The scene only needs to know when a name or a
  // phase changed, so both are carried as text.
  const nameKey = [...states.keys()].join();
  const phaseKey = [...states.values()].map((state) => state.phase).join();
  const names = useMemo(() => nameKey.split(",").filter(Boolean), [nameKey]);
  const phases = useMemo(() => {
    const all = phaseKey.split(",") as AgentPhase[];
    return Object.fromEntries(names.map((name, i) => [name, all[i]!]));
  }, [names, phaseKey]);
  const layout = useMemo(() => (size ? stageLayout(names, size.width, size.height, mode) : null), [names, size, mode]);

  return (
    <div ref={box} className={cn("relative isolate", className)}>
      {layout && size && (
        <>
          <Orbits layout={layout} width={size.width} height={size.height} handoffs={handoffs} still={still} />
          {canDraw && (
            <Boundary fallback={null} onError={() => setBroken(true)}>
              <div className="pointer-events-none absolute inset-0">
                <AgentCanvas
                  layout={layout}
                  phases={phases}
                  highlighted={hovered ?? selected}
                  progress={progress}
                  still={still}
                />
              </div>
            </Boundary>
          )}
          <ul aria-label="Agents" className="absolute inset-0">
            {layout.agents.map((place) => {
              const state = states.get(place.name)!;
              const status = statusInfo("agent", state.phase);
              const quiet = state.phase === "idle";
              const label = agentLabel(place.name);
              return (
                <li
                  key={place.name}
                  className="absolute"
                  style={{
                    left: place.x - place.size / 2,
                    top: place.y - place.size / 2,
                    width: place.size,
                    height: place.size,
                  }}
                >
                  <ContextMenu.Root modal={false}>
                    <ContextMenu.Trigger asChild>
                      <button
                        type="button"
                        aria-pressed={selected === place.name}
                        data-agent={place.name}
                        data-phase={state.phase}
                        onClick={() => onSelect(place.name)}
                        onPointerEnter={() => setHovered(place.name)}
                        onPointerLeave={() => setHovered(null)}
                        onFocus={() => setHovered(place.name)}
                        onBlur={() => setHovered(null)}
                        className="group absolute inset-0 rounded-full focus-visible:outline-offset-8"
                      >
                        {!canDraw && (
                          <AgentGlyph
                            name={place.name}
                            className={cn("size-full transition-transform group-hover:scale-105", quiet && "opacity-70")}
                          />
                        )}
                        <span
                          className={cn(
                            "absolute z-10 w-max max-w-44 rounded-tile border bg-ink-panel/95 px-3 py-2 text-left shadow-lift transition-colors",
                            selected === place.name
                              ? "border-lime"
                              : state.phase === "held"
                                ? "border-amber/60"
                                : "border-line-strong group-hover:border-ivory/40",
                            place.label === "above" && "bottom-[calc(100%+0.6rem)] left-1/2 -translate-x-1/2",
                            place.label === "below" && "left-1/2 top-[calc(100%+0.4rem)] -translate-x-1/2",
                            place.label === "left" && "right-[calc(100%+0.4rem)] top-1/2 -translate-y-1/2",
                            place.label === "right" && "left-[calc(100%+0.4rem)] top-1/2 -translate-y-1/2",
                          )}
                        >
                          <span className="flex items-center gap-2 text-sm font-medium">
                            <span
                              className={cn("size-2 rounded-full", state.phase === "working" && "animate-breathe")}
                              style={{ background: HUE_VAR[identityOf(place.name).hue] }}
                            />
                            {label}
                            <span className="sr-only">. </span>
                            {(state.phase === "held" || state.phase === "failed" || state.phase === "done") && (
                              <StatusMark icon={status.icon} className={cn("size-3.5", TONE_TEXT[status.tone])} />
                            )}
                          </span>
                          <span
                            className={cn(
                              "mt-0.5 line-clamp-2 text-xs",
                              state.phase === "working" ? "text-ivory" : "text-ivory-soft",
                            )}
                          >
                            {state.line}
                            {status.label !== state.line && <span className="sr-only">. {status.label}</span>}
                          </span>
                        </span>
                      </button>
                    </ContextMenu.Trigger>
                    <ContextMenu.Portal>
                      <ContextMenu.Content className="z-50 min-w-56 rounded-panel border border-line bg-ink-raised p-1.5 shadow-lift">
                        <ContextMenu.Label className="px-2.5 pb-1 pt-1.5 text-xs text-ivory-mute">{label}</ContextMenu.Label>
                        {actions.map((action) => (
                          <ContextMenu.Item
                            key={action.label}
                            onSelect={() => action.run(place.name)}
                            className="cursor-pointer select-none rounded-lg px-2.5 py-2 text-sm outline-none data-[highlighted]:bg-ivory/[0.08]"
                          >
                            {action.label}
                          </ContextMenu.Item>
                        ))}
                      </ContextMenu.Content>
                    </ContextMenu.Portal>
                  </ContextMenu.Root>
                </li>
              );
            })}
          </ul>
        </>
      )}
    </div>
  );
}

/**
 * The fine lines. The faint ones are the room the agents share. A bright one
 * is a handoff of this execution, and light moves along it only while the
 * agent it leads to is working on what it received.
 */
function Orbits({
  layout,
  width,
  height,
  handoffs,
  still,
}: {
  layout: StageLayout;
  width: number;
  height: number;
  handoffs: Handoff[];
  still: boolean;
}) {
  const { hub, agents } = layout;
  const at = new Map(agents.map((agent) => [agent.name, agent]));
  const round = [...agents].sort(
    (a, b) => Math.atan2(a.y - hub.y, a.x - hub.x) - Math.atan2(b.y - hub.y, b.x - hub.x),
  );
  return (
    <svg width={width} height={height} aria-hidden="true" className="absolute inset-0">
      <g fill="none" stroke="rgb(var(--ivory))">
        <g strokeWidth="1">
          {[1.55, 2.25, 3.05].map((k, i) => (
            <ellipse
              key={k}
              cx={hub.x}
              cy={hub.y}
              rx={(hub.size / 2) * k}
              ry={(hub.size / 2) * k * 0.62}
              transform={`rotate(${-14 + i * 9} ${hub.x} ${hub.y})`}
              opacity={0.16 - i * 0.03}
            />
          ))}
          {round.map((agent, i) => (
            <path key={agent.name} d={curve(agent, round[(i + 1) % round.length]!, hub)} opacity="0.4" />
          ))}
        </g>
        {handoffs.map(({ from, to, active }) => {
          const a = at.get(from);
          const b = at.get(to);
          if (!a || !b) return null;
          const d = curve(a, b, hub, -0.18);
          return (
            <g key={`${from}>${to}`} data-handoff={`${from}>${to}`} data-active={active}>
              <path d={d} strokeWidth="1.5" opacity={active ? 0.9 : 0.62} />
              {active && (
                <path
                  d={d}
                  pathLength="100"
                  stroke="rgb(var(--lime))"
                  strokeWidth="3"
                  strokeLinecap="round"
                  strokeDasharray="5 95"
                  className={still ? undefined : "animate-travel"}
                />
              )}
            </g>
          );
        })}
      </g>
    </svg>
  );
}
