import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { Approval, Run, RunSummary, Workspace } from "@/lib/api/schemas";
import * as fixtures from "./fixtures";

type Reply = unknown | Response | ((request: { path: string; init: RequestInit; body: unknown }) => unknown);
export type Call = { method: string; path: string; search: URLSearchParams; body: unknown; headers: Headers };

export const problem = (status: number, detail: string, code?: string) => Response.json({ detail, code }, { status });

/**
 * Stands in for the Control Center's own server, one answer per route. A route
 * the test did not name answers 404, as the real one would.
 */
export function server(
  { workspace = fixtures.workspace(), runs = [], details = [], approvals = [], routes = {} }: {
    workspace?: Workspace;
    runs?: RunSummary[];
    details?: Run[];
    approvals?: Approval[];
    routes?: Record<string, Reply>;
  } = {},
) {
  const calls: Call[] = [];
  const all: Record<string, Reply> = {
    "GET /api/health": { reachable: true, healthy: true, latencyMs: 12, checkedAt: fixtures.T0 },
    "GET /api/ready": { status: "ready", checks: { database: "ok" } },
    "GET /api/backend/workspace": workspace,
    "GET /api/backend/runs": runs,
    "GET /api/backend/approvals": approvals,
    "GET /api/backend/tools": [fixtures.tool()],
    "GET /api/backend/operations": [],
    "GET /api/backend/agents": [],
    "GET /api/backend/conversations": [],
    "GET /api/backend/knowledge/documents": [],
    "GET /api/backend/attachments": [],
    ...Object.fromEntries(
      details.flatMap((run) => [
        [`GET /api/backend/runs/${run.id}`, run],
        [`GET /api/backend/runs/${run.id}/trace`, { run_id: run.id, spans: [] }],
      ]),
    ),
    ...routes,
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string, init: RequestInit = {}) => {
      const url = new URL(input, "http://localhost:3000");
      const method = init.method ?? "GET";
      const body = typeof init.body === "string" ? JSON.parse(init.body) : (init.body ?? null);
      calls.push({ method, path: url.pathname, search: url.searchParams, body, headers: new Headers(init.headers) });
      const known = all[`${method} ${url.pathname}`];
      const reply = typeof known === "function" ? await known({ path: url.pathname, init, body }) : known;
      if (reply === undefined) return problem(404, "not found");
      if (reply instanceof Response) return reply.clone();
      return Response.json(reply);
    }),
  );
  return {
    calls,
    /** Changes what a route answers from now on. */
    set: (route: string, reply: Reply) => void (all[route] = reply),
    to: (route: string) => calls.filter((call) => `${call.method} ${call.path}` === route),
  };
}

export function show(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  const user = userEvent.setup();
  const view = render(
    <QueryClientProvider client={client}>
      <TooltipProvider>{ui}</TooltipProvider>
    </QueryClientProvider>,
  );
  return { ...view, client, user };
}
