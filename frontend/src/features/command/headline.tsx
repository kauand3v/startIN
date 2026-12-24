"use client";

import { X } from "lucide-react";
import { motion } from "motion/react";
import { Status } from "@/components/ui/status";
import { cn } from "@/lib/utils";
import type { StageData } from "./use-stage";

/** The promise of the product while the stage is empty, and the objective once there is one. */
export function Headline({ stage, compact = false }: { stage: StageData; compact?: boolean }) {
  const { run } = stage;
  if (run) {
    return (
      <motion.div
        key={run.id}
        initial={{ opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.5, ease: [0.22, 1, 0.36, 1] }}
        className={cn("pointer-events-auto", compact ? "max-w-[17rem]" : "max-w-[22rem] desk:short:max-w-[17rem]")}
      >
        <h1
          title={run.objective}
          className={compact ? "line-clamp-3 text-xl" : "line-clamp-4 text-2xl font-normal desk:text-3xl desk:short:text-2xl"}
        >
          {run.objective}
        </h1>
        <div className="mt-3 flex items-center gap-3">
          <Status kind="run" value={run.status} />
          <button
            type="button"
            onClick={() => stage.select(null)}
            className="flex items-center gap-1 rounded text-sm text-ivory-mute hover:text-ivory"
          >
            <X className="size-3.5" aria-hidden="true" />
            Clear the stage
          </button>
        </div>
      </motion.div>
    );
  }
  return (
    <div className="max-w-md">
      <h1 className="text-display font-normal desk:short:text-[2.1rem]">
        Your objectives.
        <br />
        Our multi-agent
        <span className="block font-serif text-[1.08em] italic leading-[1.05] text-lime">intelligence.</span>
      </h1>
      {!compact && (
        <p className="mt-6 max-w-[17rem] border-t desk:max-w-[13.5rem] desk:short:hidden border-ivory/40 pt-5 text-base text-ivory-soft [border-image:linear-gradient(to_right,rgb(var(--ivory)/0.5)_2.25rem,transparent_2.25rem)_1]">
          Coordinating specialized agents to turn ideas into real outcomes.
        </p>
      )}
    </div>
  );
}
