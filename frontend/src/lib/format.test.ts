import { describe, expect, it } from "vitest";
import {
  actorLabel, formatAgo, formatBytes, formatCost, formatDuration, formatRelative, humanize, modelName, plainText, plural, shortId,
} from "./format";
import { statusInfo } from "./status";

const now = Date.parse("2026-05-04T10:00:00Z");

describe("text for people", () => {
  it.each([[null, "–"], [0, "0 ms"], [999, "999 ms"], [1500, "1.5 s"], [12_400, "12 s"], [61_000, "1 min 1 s"], [3_660_000, "1 h 1 min"], [200_000_000, "2 days"]])(
    "%s ms is %s",
    (ms, text) => expect(formatDuration(ms)).toBe(text),
  );

  it("says when, both ways", () => {
    expect(formatRelative("2026-05-04T10:12:00Z", now)).toBe("in 12 min");
    expect(formatRelative("2026-05-04T07:00:00Z", now)).toBe("3 h ago");
    expect(formatRelative("nonsense", now)).toBe("–");
  });

  it("never puts what has happened in the future, when the clocks differ", () => {
    expect(formatAgo("2026-05-04T10:00:30Z", now)).toBe("just now");
    expect(formatAgo("2026-05-04T12:00:00Z", now)).toBe("just now");
  });

  it("says a cost is not known instead of zero", () => {
    expect(formatCost(null)).toBe("Not priced");
    expect(formatCost(0)).toBe("$0.00");
    expect(formatCost(0.0042)).toBe("$0.0042");
    expect(formatCost(12.5, "BRL")).toBe("R$12.50");
    expect(formatCost(1, "not a currency")).toBe("1 not a currency");
  });

  it("reads names, sizes and counts", () => {
    expect(humanize("tool_call.denied")).toBe("Tool call denied");
    expect(modelName("openai/gpt/x")).toBe("gpt/x");
    expect(formatBytes(20 * 1024 * 1024)).toBe("20.0 MB");
    expect(plural(1, "task")).toBe("1 task");
    expect(plural(1200, "task")).toBe("1,200 tasks");
    expect(plainText("## Plan\n\n- **Start** with [clinics](http://x)\n- `test`")).toBe("Plan Start with clinics test");
  });

  it.each([
    ["key:self", "you"], ["key:747121d9dce6aa", "Key 747121d9"], ["agent:analyst", "Analyst"], ["slack:U1", "Slack user U1"],
    ["system", "startIN"], ["cli", "The operator"], [null, "Not recorded"], ["someone", "someone"],
  ])("calls %s %s", (actor, label) => expect(actorLabel(actor, "key:self")).toMatch(new RegExp(`^${label}`)));

  it("shortens an identifier, and never a name", () => {
    expect(shortId("9f2c4b7a1d3e4f5a8b6c7d8e9f0a1b2c")).toBe("9f2c4b7a");
    expect(shortId("5b0c5f8e-6f0e-4c4f-9a43-0e7c7f1d2a61")).toBe("5b0c5f8e");
    expect(shortId("backoffice.publish_announcement")).toBe("backoffice.publish_announcement");
  });

  it("shows a status it does not know as it is", () => {
    expect(statusInfo("run", "hibernating")).toMatchObject({ label: "Hibernating" });
    expect(statusInfo("approval", "unknown").label).toBe("Needs checking");
  });
});
