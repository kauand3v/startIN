import { CircleAlert, CircleCheck, CircleDashed, CircleX, Clock3, CirclePause } from "lucide-react";
import { statusInfo, type StatusIcon, type StatusKind, type Tone } from "@/lib/status";
import { cn } from "@/lib/utils";

export const TONE_TEXT: Record<Tone, string> = {
  good: "text-lime",
  bad: "text-danger",
  wait: "text-amber",
  live: "text-ivory",
  quiet: "text-ivory-mute",
};

const ICONS: Record<Exclude<StatusIcon, "pulse" | "dot">, typeof CircleCheck> = {
  check: CircleCheck,
  cross: CircleX,
  pause: CirclePause,
  dash: CircleDashed,
  clock: Clock3,
  warning: CircleAlert,
};

export function StatusMark({ icon, className }: { icon: StatusIcon; className?: string }) {
  if (icon === "pulse" || icon === "dot") {
    return (
      <span className={cn("grid size-4 shrink-0 place-items-center", className)} aria-hidden="true">
        <span className={cn("size-2 rounded-full bg-current", icon === "pulse" && "animate-breathe text-lime")} />
      </span>
    );
  }
  const Icon = ICONS[icon];
  return <Icon className={cn("size-4 shrink-0", className)} aria-hidden="true" />;
}

/** A status in words, with its sign. */
export function Status({ kind, value, className }: { kind: StatusKind; value: string; className?: string }) {
  const { label, tone, icon } = statusInfo(kind, value);
  return (
    <span className={cn("inline-flex items-center gap-1.5 whitespace-nowrap text-sm", TONE_TEXT[tone], className)}>
      <StatusMark icon={icon} />
      {label}
    </span>
  );
}
