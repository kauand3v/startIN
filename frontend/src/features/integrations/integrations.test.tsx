import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { tool, workspace } from "@/test/fixtures";
import { server, show } from "@/test/render";
import { byConnector, Integrations, providerState } from "./integrations";

const model = (circuit: string | null, last_call: string | null) => ({ ref: `x/${circuit}-${last_call}`, used_by: ["default"], circuit, last_call });
const provider = (models: ReturnType<typeof model>[], configured = true) =>
  workspace({ providers: [{ name: "openai", configured, models }] }).providers[0]!;

describe("the state of a provider", () => {
  it.each([
    ["no credentials", provider([], false), "Not configured"],
    ["nobody uses it", provider([]), "Not used"],
    ["never called", provider([model("closed", null)]), "Not called yet"],
    ["answered", provider([model("closed", "ok"), model("closed", null)]), "Connected"],
    ["one of two failed", provider([model("closed", "ok"), model("closed", "failed")]), "Partly working"],
    ["all failed", provider([model("open", "failed")]), "Disconnected"],
    ["all failed but one nobody follows", provider([model("closed", "failed"), model(null, null)]), "Disconnected"],
    ["only one nobody follows", provider([model(null, null)]), "Not called yet"],
  ])("with %s is not said to be more than it is", (_, given, label) => {
    expect(providerState(given).label).toBe(label);
  });
});

it("tools are grouped by connector, the built in ones last", () => {
  const groups = byConnector([tool({ name: "clock", connector: null }), tool({ name: "crm.b" }), tool({ name: "billing.a", connector: "billing" }), tool({ name: "crm.a" })]);
  expect(groups.map(([name, own]) => [name, own.length])).toEqual([["billing", 1], ["crm", 2], [null, 1]]);
});

describe("the page", () => {
  it("shows what is configured, and nothing that could be changed here", async () => {
    server();
    show(<Integrations />);
    const ollama = (await screen.findByText("Ollama")).closest("li")!;
    expect(ollama).toHaveTextContent("Connected");
    expect(ollama).toHaveTextContent("Last call answered");
    expect(screen.getByText("OpenAI").closest("li")).toHaveTextContent("Not configured");
    expect((await screen.findByText("crm.add_note")).closest("li")).toHaveTextContent("A person approves each use.");
    expect(screen.getByText("Slack").closest("li")).toHaveTextContent("Not configured");
    expect(within(document.body).queryAllByRole("button")).toEqual([]);
  });

  it("says that tools are off instead of showing an empty list", async () => {
    const backend = server({ workspace: workspace({ features: { tools: false } }) });
    show(<Integrations />);
    expect(await screen.findByText("TOOLS_ENABLED=true")).toBeVisible();
    expect(backend.to("GET /api/backend/tools")).toEqual([]);
  });
});
