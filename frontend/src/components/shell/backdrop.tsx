import { cn } from "@/lib/utils";

/**
 * The architecture around the stage: cast shapes at the edges, dark in the
 * middle. Decoration only (see tools/render_backdrops.py).
 */
export function Backdrop({ className, left = true }: { className?: string; left?: boolean }) {
  const shape = "pointer-events-none absolute select-none bg-contain bg-no-repeat";
  return (
    <div
      aria-hidden="true"
      className={cn("pointer-events-none absolute inset-0 -z-10 overflow-hidden", className)}
    >
      <div
        className="absolute inset-0 opacity-60"
        style={{
          backgroundImage:
            "linear-gradient(to right, rgb(var(--ivory) / 0.035) 1px, transparent 1px), linear-gradient(to bottom, rgb(var(--ivory) / 0.03) 1px, transparent 1px)",
          backgroundSize: "11.1% 100%, 100% 25%",
          maskImage: "radial-gradient(75% 85% at 58% 45%, black, transparent)",
        }}
      />
      <div
        className={cn(shape, "right-0 top-0 aspect-square w-[min(38rem,46%)] bg-right-top max-md:opacity-35")}
        style={{ backgroundImage: "url(/scene/disc.webp)" }}
      />
      {left && <div
        className={cn(shape, "bottom-0 left-0 aspect-[420/620] w-[min(22rem,26%)] bg-left-bottom max-md:opacity-30")}
        style={{ backgroundImage: "url(/scene/arches.webp)" }}
      />}
      <div
        className={cn(shape, "bottom-0 right-0 aspect-[560/460] w-[min(31rem,38%)] bg-right-bottom")}
        style={{ backgroundImage: "url(/scene/wedge.webp)" }}
      />
    </div>
  );
}
