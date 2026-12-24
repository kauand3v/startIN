"use client";

import { Tooltip as Radix } from "radix-ui";
import type { ReactNode } from "react";

export const TooltipProvider = Radix.Provider;

export function Tooltip({
  text,
  children,
  side = "top",
  disabled,
}: {
  text: ReactNode;
  children: ReactNode;
  side?: "top" | "right" | "bottom" | "left";
  disabled?: boolean;
}) {
  if (disabled) return children;
  return (
    <Radix.Root>
      <Radix.Trigger asChild>{children}</Radix.Trigger>
      <Radix.Portal>
        <Radix.Content
          side={side}
          sideOffset={8}
          collisionPadding={8}
          className="z-[70] max-w-64 rounded-md bg-ivory px-2.5 py-1.5 text-xs text-ink shadow-lift"
        >
          {text}
          <Radix.Arrow className="fill-ivory" />
        </Radix.Content>
      </Radix.Portal>
    </Radix.Root>
  );
}
