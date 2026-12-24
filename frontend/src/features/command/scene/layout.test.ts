import { describe, expect, it } from "vitest";
import { curve, stageLayout, type Placement } from "./layout";

const NAMES = ["planner", "researcher", "analyst", "developer", "creative", "reviewer", "guardian"];
const far = (a: Placement, b: Placement) => Math.hypot(a.x - b.x, a.y - b.y) >= (a.size + b.size) / 2;

describe("the stage", () => {
  it.each([
    ["command", 880, 728], ["command", 822, 596], ["command", 1500, 1000], ["command", 748, 560], ["command", 390, 608],
    ["immersive", 1440, 900], ["immersive", 1366, 768], ["immersive", 820, 1180], ["immersive", 390, 844],
  ] as const)("keeps the agents apart and on screen: %s at %i by %i", (mode, width, height) => {
    const { agents } = stageLayout(NAMES, width, height, mode);
    expect(agents.map((a) => a.name).sort()).toEqual([...NAMES].sort());
    for (const agent of agents) {
      expect(agent.x - agent.size / 2).toBeGreaterThanOrEqual(0);
      expect(agent.x + agent.size / 2).toBeLessThanOrEqual(width);
      expect(agent.y - agent.size / 2).toBeGreaterThanOrEqual(0);
      expect(agent.y + agent.size / 2).toBeLessThanOrEqual(height);
      for (const other of agents) if (other !== agent) expect(far(agent, other)).toBe(true);
    }
  });

  it.each([[1440, 900], [1366, 768], [1180, 720]])("hangs no label over the activity of the immersive view: %i by %i", (width, height) => {
    const { agents } = stageLayout(NAMES, width, height, "immersive");
    const activity = { left: width - 32 - 320, top: height - 380 };
    for (const agent of agents.filter((a) => a.label === "below" && a.x + 88 > activity.left)) {
      expect(agent.y + agent.size / 2 + 60).toBeLessThan(activity.top);
    }
  });

  it("finds a place for agents it does not know", () => {
    const { agents } = stageLayout([...NAMES, "translator", "lawyer"], 1064, 777, "command");
    expect(new Set(agents.map((a) => `${a.x},${a.y}`)).size).toBe(9);
  });

  it("draws a curve between two agents", () => {
    expect(curve({ x: 0, y: 0 }, { x: 100, y: 0 }, { x: 50, y: 50 })).toBe("M0.0 0.0Q50.0 -32.0 100.0 0.0");
  });
});
