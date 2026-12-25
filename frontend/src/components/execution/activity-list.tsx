"use client";

import { AnimatePresence, motion } from "motion/react";
import { Cpu, UserRound } from "lucide-react";
import type { Activity, ActivityTone } from "@/lib/activity";
import { agentLabel, formatFull, formatTimeSeconds } from "@/lib/format";
import { cn } from "@/lib/utils";
import { AgentGlyph } from "../agents/glyph";

const DOT: Record<ActivityTone, string> = {
  neutral: "border-ivory-mute bg-ink",
  good: "border-lime bg-lime",
  bad: "border-danger bg-danger",
  wait: "border-amber bg-amber",
};

const WHO: Record<string, string> = { system: "startIN", person: "A person" };
export const whoLabel = (who: string) => WHO[who] ?? agentLabel(who);

function WhoIcon({ who }: { who: string }) {
  if (who === "system") return <Cpu className="size-4 text-ivory-soft" aria-hidden="true" />;
  if (who === "person") return <UserRound className="size-4 text-ivory-soft" aria-hidden="true" />;
  return <AgentGlyph name={who} className="size-[1.15rem]" />;
}

/** What happened, newest first. A new entry comes in from above as the backend reports it. */
export function ActivityList({
  items,
  onPick,
  label = "Activity",
}: {
  items: Activity[];
  /** Given: entries about an agent or an approval can be opened. */
  onPick?: (item: Activity) => void;
  label?: string;
}) {
  return (
    <ol aria-label={label} className="relative">
      <span aria-hidden="true" className="absolute bottom-4 left-[5px] top-3 w-px bg-line-strong" />
      <AnimatePresence initial={false}>
        {items.map((item) => {
          const open = onPick && (item.approvalId || !WHO[item.who]);
          const body = (
            <>
              <span
                aria-hidden="true"
                className={cn("mt-2.5 size-[11px] shrink-0 rounded-full border-2", DOT[item.tone], item.live && "animate-breathe border-lime")}
              />
              <span className="grid size-8 shrink-0 place-items-center rounded-full bg-ink-tile">
                <WhoIcon who={item.who} />
              </span>
              <span className="min-w-0 flex-1 text-left">
                <span className="flex items-baseline gap-2 text-xs">
                  <time dateTime={item.at} title={formatFull(item.at)} className="tabular shrink-0 text-ivory-mute">
                    {formatTimeSeconds(item.at)}
                  </time>
                  <span className="truncate text-sm font-medium text-ivory">{whoLabel(item.who)}</span>
                </span>
                <span className={cn("block text-sm", item.tone === "bad" ? "text-danger" : item.tone === "wait" ? "text-amber" : "text-ivory-soft")}>
                  {item.title}
                </span>
                {item.detail && <span className="line-clamp-2 break-words text-xs text-ivory-mute">{item.detail}</span>}
              </span>
            </>
          );
          return (
            <motion.li
              key={item.id}
              layout="position"
              initial={{ opacity: 0, y: -10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.35, ease: [0.22, 1, 0.36, 1] }}
              data-activity={item.id}
            >
              {open ? (
                <button
                  type="button"
                  onClick={() => onPick(item)}
                  className="flex w-full gap-3 rounded-lg py-2 pr-2 hover:bg-ivory/[0.04]"
                >
                  {body}
                </button>
              ) : (
                <div className="flex gap-3 py-2 pr-2">{body}</div>
              )}
            </motion.li>
          );
        })}
      </AnimatePresence>
    </ol>
  );
}
