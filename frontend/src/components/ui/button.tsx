import { Slot } from "radix-ui";
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

const VARIANTS = {
  ivory: "bg-ivory text-ink hover:bg-ivory-bright disabled:bg-ivory/40",
  lime: "bg-lime text-ink hover:brightness-110 disabled:bg-lime/40",
  outline: "border border-line-strong text-ivory hover:border-ivory/40 hover:bg-ivory/5 disabled:text-ivory-mute",
  ghost: "text-ivory-soft hover:bg-ivory/[0.07] hover:text-ivory disabled:text-ivory-mute",
  danger: "border border-danger/50 text-danger hover:bg-danger/10 disabled:opacity-50",
};
const SIZES = {
  sm: "h-8 gap-1.5 px-3 text-sm",
  md: "h-10 gap-2 px-4 text-base",
  icon: "size-9 justify-center",
};

export type ButtonProps = ComponentProps<"button"> & {
  variant?: keyof typeof VARIANTS;
  size?: keyof typeof SIZES;
  /** Gives the look to the child, such as a link. */
  asChild?: boolean;
  /** An answer is awaited: the button stays, cannot be pressed again and says so. */
  busy?: boolean;
};

export function Button({
  variant = "outline",
  size = "md",
  asChild,
  busy,
  className,
  disabled,
  children,
  ...props
}: ButtonProps) {
  const classes = cn(
    "inline-flex shrink-0 select-none items-center justify-center whitespace-nowrap rounded-lg font-medium transition-colors",
    VARIANTS[variant],
    SIZES[size],
    className,
  );
  if (asChild) {
    return (
      <Slot.Root className={classes} {...props}>
        {children}
      </Slot.Root>
    );
  }
  return (
    <button type="button" className={classes} disabled={disabled || busy} aria-busy={busy || undefined} {...props}>
      {busy && <Spinner className="size-3.5" />}
      {children}
    </button>
  );
}

export function Spinner({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" className={cn("size-4 animate-spin", className)} aria-hidden="true">
      <circle cx="8" cy="8" r="6.5" fill="none" stroke="currentColor" strokeWidth="2" opacity="0.25" />
      <path d="M8 1.5A6.5 6.5 0 0 1 14.5 8" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
    </svg>
  );
}
