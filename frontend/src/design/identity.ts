/**
 * How each agent looks. The hue and the shape belong to the agent and never
 * to its status, which is always written out as well.
 */
export type Hue = "lime" | "violet" | "coral" | "ivory";
export type Shape = "crystal" | "sphere" | "cubes" | "rings" | "star" | "discs" | "shield" | "frame";

export type Identity = { hue: Hue; shape: Shape };

const KNOWN: Record<string, Identity> = {
  planner: { hue: "lime", shape: "crystal" },
  researcher: { hue: "violet", shape: "sphere" },
  analyst: { hue: "coral", shape: "cubes" },
  developer: { hue: "violet", shape: "rings" },
  creative: { hue: "ivory", shape: "star" },
  reviewer: { hue: "coral", shape: "discs" },
  guardian: { hue: "lime", shape: "shield" },
  browser: { hue: "ivory", shape: "frame" },
};

/** For agents added later: always the same hue for the same name. */
const HUES: Hue[] = ["ivory", "violet", "coral", "lime"];

export function identityOf(name: string): Identity {
  const known = KNOWN[name];
  if (known) return known;
  const hash = [...name].reduce((sum, char) => (sum * 31 + char.charCodeAt(0)) >>> 0, 7);
  return { hue: HUES[hash % HUES.length]!, shape: "frame" };
}

export const HUE_VAR: Record<Hue, string> = {
  lime: "rgb(var(--lime))",
  violet: "rgb(var(--violet))",
  coral: "rgb(var(--coral))",
  ivory: "rgb(var(--ivory))",
};

/** The same colours for the 3D scene, which cannot read CSS variables. */
export const HUE_HEX: Record<Hue, string> = {
  lime: "#c8f250",
  violet: "#9788db",
  coral: "#f0633c",
  ivory: "#efe6da",
};
