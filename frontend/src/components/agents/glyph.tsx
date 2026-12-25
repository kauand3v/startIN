import type { ReactElement } from "react";
import { HUE_VAR, identityOf, type Shape } from "@/design/identity";
import { cn } from "@/lib/utils";

/**
 * An agent as a small flat drawing of its 3D shape. Used wherever the scene
 * is not: lists, the graph, the activity, and instead of the scene where
 * there is no WebGL.
 */
const SHAPES: Record<Shape, ReactElement> = {
  crystal: (
    <>
      <path d="M12 2 4.5 13 10 21.5 19 17.5 20 9z" opacity=".5" />
      <path d="M12 2 9.5 12 20 9z" />
      <path d="M12 2 4.5 13 9.5 12z" opacity=".75" />
      <path d="M9.5 12 20 9 19 17.5z" opacity=".35" />
      <path d="M9.5 12 19 17.5 10 21.5z" opacity=".85" />
    </>
  ),
  sphere: (
    <>
      <circle cx="12" cy="12" r="9.5" opacity=".28" />
      <path d="M4 6.8C9 4.5 11 11 15.5 10.6c3-.3 4-3 4.6-3.8A9.5 9.5 0 0 1 21.4 13c-4.5 3.3-7.9-.5-11 .7-3 1.1-3.6 4.3-3.7 6.200A9.5 9.5 0 0 1 4 6.800z" />
    </>
  ),
  cubes: (
    <>
      <path d="m8 3 4.5 2.300v4.700L8 12.3 3.5 10V5.300z" />
      <path d="m16.5 5.5 4 2v4.500l-4 2-4-2V7.500z" opacity=".4" />
      <path d="m8.5 13 4 2v4.500l-4 2-4-2V15z" opacity=".55" />
      <path d="m17 13.5 4 2V20l-4 2-4-2v-4.500z" />
    </>
  ),
  rings: (
    <g fill="none" strokeWidth="2.2">
      <ellipse cx="12" cy="12" rx="10" ry="4.6" transform="rotate(38 12 12)" />
      <ellipse cx="12" cy="12" rx="10" ry="4.6" transform="rotate(-38 12 12)" opacity=".6" />
      <ellipse cx="12" cy="12" rx="10" ry="4.6" transform="rotate(90 12 12)" opacity=".35" />
    </g>
  ),
  star: (
    <>
      <path d="m12 1.5 2.3 6.7 6.9-2.5-3.2 6 4.5 4.8-6.8-.3L12 22.500l-3.5-6.3-6.8.3 4.3-4.8-3-6 6.7 2.500z" />
      <path d="M12 1.500V12L21.2 5.700zM12 12l10.5 4.5-6.8-.3zM12 12 8.5 16.2 12 22.500zM12 12 2.8 5.7 6 11.700z" fill="rgb(var(--ink))" opacity=".28" />
    </>
  ),
  discs: (
    <>
      <ellipse cx="12" cy="18" rx="9.5" ry="3.4" opacity=".4" />
      <ellipse cx="12" cy="12.5" rx="9.5" ry="3.4" opacity=".7" />
      <ellipse cx="12" cy="7" rx="9.5" ry="3.4" />
    </>
  ),
  shield: (
    <>
      <path d="M12 2 20 5v7c0 5-3.5 8.3-8 10.200C7.5 20.3 4 17 4 12V5z" opacity=".5" />
      <path d="M12 2v20.200C7.5 20.3 4 17 4 12V5z" opacity=".7" />
      <path d="M12 6.5 16.5 8v4.200c0 2.8-1.9 4.9-4.5 6.100z" />
    </>
  ),
  frame: (
    <>
      <path d="M12 2.5 20.5 7v10L12 21.5 3.5 17V7z" opacity=".3" />
      <path d="M12 2.5 20.5 7 12 11.5 3.5 7z" />
      <path d="M12 11.500V21.500L3.5 17V7z" opacity=".6" />
    </>
  ),
};

export function AgentGlyph({ name, className }: { name: string; className?: string }) {
  const { hue, shape } = identityOf(name);
  return (
    <svg
      viewBox="0 0 24 24"
      className={cn("size-5 shrink-0", className)}
      fill={HUE_VAR[hue]}
      stroke={shape === "rings" ? HUE_VAR[hue] : "none"}
      aria-hidden="true"
    >
      {SHAPES[shape]}
    </svg>
  );
}
