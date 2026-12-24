/**
 * Where everything stands on the stage, in pixels from its top left corner.
 * The 3D scene, the connecting curves and the labels all read these numbers,
 * so they cannot drift apart.
 */
export type Placement = {
  name: string;
  x: number;
  y: number;
  /** Diameter of the object. */
  size: number;
  /** Where its label hangs. */
  label: "above" | "below" | "left" | "right";
};

export type StageLayout = { hub: { x: number; y: number; size: number }; agents: Placement[] };
export type StageMode = "command" | "immersive";

type Slot = { x: number; y: number; size: number; label: Placement["label"] };

/** The composition of the Command Center: open on the left, where the headline is. */
const COMMAND: Record<string, Slot> = {
  planner: { x: 0.555, y: 0.255, size: 118, label: "above" },
  researcher: { x: 0.365, y: 0.42, size: 94, label: "above" },
  analyst: { x: 0.79, y: 0.36, size: 126, label: "above" },
  developer: { x: 0.21, y: 0.63, size: 132, label: "above" },
  creative: { x: 0.8, y: 0.64, size: 136, label: "below" },
  reviewer: { x: 0.44, y: 0.71, size: 116, label: "left" },
  guardian: { x: 0.635, y: 0.765, size: 104, label: "below" },
};
/** The same composition on a laptop, where the headline and the progress leave less height. */
const COMPACT: Record<string, Slot> = {
  planner: { x: 0.53, y: 0.31, size: 80, label: "above" },
  researcher: { x: 0.3, y: 0.54, size: 64, label: "above" },
  analyst: { x: 0.86, y: 0.345, size: 86, label: "above" },
  developer: { x: 0.115, y: 0.68, size: 88, label: "above" },
  creative: { x: 0.89, y: 0.665, size: 92, label: "below" },
  reviewer: { x: 0.41, y: 0.725, size: 78, label: "left" },
  guardian: { x: 0.69, y: 0.755, size: 72, label: "below" },
};
const COMMAND_EXTRA: Slot[] = [
  { x: 0.94, y: 0.5, size: 78, label: "below" },
  { x: 0.31, y: 0.87, size: 74, label: "right" },
  { x: 0.93, y: 0.84, size: 74, label: "above" },
  { x: 0.07, y: 0.46, size: 70, label: "below" },
];

/** Immersive has no headline: the agents stand around the middle. */
const ORDER = ["planner", "analyst", "creative", "guardian", "reviewer", "developer", "researcher"];

const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value));

export function stageLayout(names: string[], width: number, height: number, mode: StageMode): StageLayout {
  if (width < 620 || height > width * 1.25) {
    // Immersive draws over the stage: the controls above, the progress and the composer below.
    const top = width < 620 ? 120 : 200;
    return mode === "immersive" ? columns(names, width, height - top - (width < 620 ? 262 : 240), top) : columns(names, width, height);
  }

  if (mode === "immersive") {
    const ordered = [...ORDER.filter((n) => names.includes(n)), ...names.filter((n) => !ORDER.includes(n))];
    const scale = clamp(Math.min(width / 1500, height / 900), 0.55, 1.3);
    // The composer and the activity take the lower part of the screen.
    const hub = { x: width / 2, y: height * 0.41, size: 260 * scale };
    return {
      hub,
      agents: ordered.map((name, i) => {
        const angle = (i / ordered.length) * Math.PI * 2 - Math.PI / 2;
        const across = Math.cos(angle);
        const down = Math.sin(angle);
        return {
          name,
          x: hub.x + across * width * 0.335,
          y: hub.y + down * height * 0.27,
          size: (COMMAND[name]?.size ?? 84) * 1.08 * scale,
          label: immersiveLabel(across, down, width),
        } satisfies Placement;
      }),
    };
  }

  const short = height < 660;
  const slots = short ? COMPACT : COMMAND;
  const scale = short
    ? clamp(Math.min(width / 822, height / 596), 0.75, 1.15)
    : clamp(Math.min(width / 1064, height / 777), 0.55, 1.35);
  let spare = 0;
  return {
    hub: { x: width * 0.585, y: height * (short ? 0.54 : 0.5), size: (short ? 170 : 250) * scale },
    agents: names.map((name) => {
      const slot = slots[name] ?? COMMAND_EXTRA[spare++ % COMMAND_EXTRA.length]!;
      return { name, x: slot.x * width, y: slot.y * height, size: slot.size * scale, label: slot.label };
    }),
  };
}

/** Where a label is not covered: the controls are at the top right, the progress and the activity at the bottom. */
function immersiveLabel(across: number, down: number, width: number): Placement["label"] {
  if (down < -0.95) return width < 1100 ? "below" : "right";
  if (across > 0.9 && down > 0) return "left";
  if (down < 0.6) return "below";
  if (across >= 0) return "left";
  return width < 1200 ? "above" : "right";
}

/** Narrow screens: two columns around the hub, first agents first. */
function columns(names: string[], width: number, height: number, top = 0): StageLayout {
  const rows = Math.ceil(names.length / 2);
  const step = height / rows;
  const size = clamp(Math.min(step * 0.42, width * 0.2), 40, 104);
  return {
    hub: { x: width / 2, y: top + height / 2, size: Math.min(width * 0.3, 150) },
    agents: names.map((name, i) => ({
      name,
      x: width * (i % 2 === 0 ? 0.24 : 0.76),
      y: top + step * (Math.floor(i / 2) + 0.5) - 20,
      size: ((COMMAND[name]?.size ?? 84) / 118) * size,
      label: "below" as const,
    })),
  };
}

type Point = { x: number; y: number };

/** A curve between two points that bends around the hub, like an orbit. */
export function curve(from: Point, to: Point, hub: Point, bend = 0.32): string {
  const mx = (from.x + to.x) / 2;
  const my = (from.y + to.y) / 2;
  const dx = mx - hub.x;
  const dy = my - hub.y;
  const distance = Math.hypot(dx, dy) || 1;
  const reach = Math.hypot(to.x - from.x, to.y - from.y) * bend;
  const cx = mx + (dx / distance) * reach;
  const cy = my + (dy / distance) * reach;
  const n = (v: number) => v.toFixed(1);
  return `M${n(from.x)} ${n(from.y)}Q${n(cx)} ${n(cy)} ${n(to.x)} ${n(to.y)}`;
}
