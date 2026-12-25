import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { summary, workspace } from "@/test/fixtures";
import { problem, server, show } from "@/test/render";
import { System } from "./system";
import { everyDay } from "./usage";

const total = { key: "total", calls: 3, prompt_tokens: 100, completion_tokens: 50, cost: 0.2, unpriced_calls: 1 };
const today = new Date().toISOString().slice(0, 10);
const USAGE = "GET /api/backend/usage";
const usage = { since: `${today}T00:00:00Z`, until: null, group_by: "day", currency: "USD", groups: [{ ...total, key: today }], total };

describe("usage by day", () => {
  it("keeps the days without calls, so that a gap looks like one", () => {
    const now = Date.parse("2026-05-04T10:00:00Z");
    const days = everyDay([{ ...total, key: "2026-05-02" }], "2026-05-01T00:00:00Z", now);
    expect(days.map(({ day, group }) => [day, group?.calls ?? null])).toEqual([["2026-05-01", null], ["2026-05-02", 3], ["2026-05-03", null], ["2026-05-04", null]]);
  });
});

describe("the system page", () => {
  it("shows the services as the backend checks them, and says what is not known", async () => {
    server({ routes: { "GET /api/ready": { status: "ready", checks: { database: "ok", vector_store: "ok" } }, [USAGE]: usage } });
    show(<System />);
    expect(await screen.findByText("Document index")).toBeVisible();
    expect(screen.getByText("All systems operational")).toBeVisible();
    expect(await screen.findByText(/Answered in 12 ms\. Version 0\.1\.0, test/)).toBeVisible();
    expect(screen.getByText(/Processor, memory and disk use are not part of the backend/)).toBeVisible();
    expect(await screen.findByText(/150 tokens in 3 calls/)).toBeVisible();
    expect(screen.getByText(/1 call went to models without a price on this server, and is not in the cost/)).toBeVisible();
  });

  it("names the service that is failing", async () => {
    server({ routes: { "GET /api/ready": { status: "degraded", checks: { database: "ok", vector_store: "error" } }, [USAGE]: usage } });
    show(<System />);
    expect(await screen.findByText("Some systems degraded")).toBeVisible();
    expect(screen.getByText("Document index").closest("li")).toHaveTextContent("Not working");
  });

  it("does not show numbers it could not get when the backend is down", async () => {
    server({
      routes: {
        "GET /api/ready": problem(502, "The startIN backend cannot be reached."),
        "GET /api/health": { reachable: false, healthy: false, latencyMs: null, checkedAt: "2026-05-04T10:00:00Z", error: "It refused the connection." },
        "GET /api/backend/workspace": problem(502, "The startIN backend cannot be reached."),
        "GET /api/backend/runs": problem(502, "The startIN backend cannot be reached."),
      },
    });
    show(<System />);
    expect(await screen.findByText("Backend not answering")).toBeVisible();
    expect((await screen.findAllByRole("alert")).length).toBeGreaterThan(0);
    expect(screen.queryByRole("meter")).toBeNull();
    expect(screen.queryByText("None failed.")).toBeNull();
  });

  it("measures the executions in progress against the limit", async () => {
    server({
      workspace: workspace({ limits: { max_active_runs_per_tenant: 4 } }),
      runs: [summary({ id: "a", status: "running" }), summary({ id: "b", status: "failed", objective: "Broken one" }), summary({ id: "c" })],
      routes: { [USAGE]: usage },
    });
    show(<System />);
    await waitFor(() => expect(screen.getByRole("meter", { name: "Executions in progress" })).toHaveAttribute("aria-valuenow", "1"));
    expect(screen.getByRole("meter")).toHaveAttribute("aria-valuemax", "4");
    expect(screen.getByRole("link", { name: /Broken one/ })).toHaveAttribute("href", "/executions/b");
  });

  it("leaves use and cost to admins, without asking the backend", async () => {
    const backend = server({ workspace: workspace({ role: "member" }) });
    show(<System />);
    expect(await screen.findByText("Only an admin of this workspace sees its use and cost.")).toBeVisible();
    expect(backend.to(USAGE)).toEqual([]);
    expect(within(document.body).queryByRole("radio", { name: "7 days" })).toBeNull();
  });
});
