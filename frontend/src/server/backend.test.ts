// @vitest-environment node
import { describe, expect, it, vi } from "vitest";
import { forward, isAllowed } from "./backend";
import type { Session } from "./session";

const session: Session = { v: 1, key: "kai_secret", exp: Date.now() + 60_000 };

describe("isAllowed", () => {
  it.each([
    ["GET", "workspace"], ["GET", "runs"], ["POST", "runs"], ["GET", "runs/abc-1"], ["GET", "runs/abc-1/trace"],
    ["POST", "runs/abc-1/cancel"], ["POST", "approvals/a1/approve"], ["POST", "approvals/a1/reject"],
    ["GET", "operations"], ["POST", "operations/o1/resolve"], ["GET", "agents"], ["POST", "agents/analyst/suspend"],
    ["DELETE", "knowledge/documents/d1"], ["GET", "attachments/i1/content"],
  ])("offers %s %s", (method, path) => expect(isAllowed(method, path)).toBe(true));

  it.each([
    ["GET", "metrics"], ["GET", "admin/keys"], ["DELETE", "runs/abc"], ["PUT", "runs"], ["POST", "workspace"],
    ["GET", "../metrics"], ["GET", "runs/../../metrics"], ["GET", "runs/.."], ["GET", "runs/a/b/c"], ["GET", "runs/a?b"],
    ["GET", "runs/a%2Ftrace"], ["GET", "workspace\n"], ["GET", ""], ["POST", "approvals/a1/revoke"], ["POST", "operations"], ["DELETE", "operations/o1"],
  ])("does not offer %s %s", (method, path) => expect(isAllowed(method, path)).toBe(false));
});

describe("forward", () => {
  const go = async (request: Request, path: string, answer: Response | Error, as: Session = session) => {
    const fetchImpl = vi.fn(async (..._args: Parameters<typeof fetch>) => {
      if (answer instanceof Error) throw answer;
      return answer;
    });
    const response = await forward(request, path, as, { fetchImpl: fetchImpl as unknown as typeof fetch, apiUrl: "http://api" });
    const [url, init] = fetchImpl.mock.calls[0]!;
    return { response, url: String(url), init: init as RequestInit, headers: new Headers(init!.headers) };
  };

  it("adds the key and passes on only the headers it knows", async () => {
    const request = new Request("http://app/api/backend/runs?limit=5", {
      headers: { cookie: "startin_session=x", authorization: "Bearer theirs", "x-tenant-id": "other", accept: "application/json", "x-forwarded-for": "1.1.1.1" },
    });
    const { url, headers } = await go(request, "runs", Response.json([]));
    expect(url).toBe("http://api/api/v1/runs?limit=5");
    expect(Object.fromEntries(headers)).toEqual({ accept: "application/json", authorization: "Bearer kai_secret" });
  });

  it("names the workspace of a shared key", async () => {
    const { headers } = await go(new Request("http://app/x"), "runs", Response.json([]), { ...session, tenant: "acme" });
    expect(headers.get("x-tenant-id")).toBe("acme");
  });

  it("sends the body and the idempotency key", async () => {
    const request = new Request("http://app/x", {
      method: "POST", body: '{"objective":"a"}', headers: { "content-type": "application/json", "idempotency-key": "k1" },
    });
    const { init, headers } = await go(request, "runs", Response.json({}, { status: 202 }));
    expect(headers.get("idempotency-key")).toBe("k1");
    expect(await new Response(init.body).text()).toBe('{"objective":"a"}');
  });

  it("keeps the status and the answer, and drops headers that say too much", async () => {
    const answer = Response.json({ detail: "too many" }, { status: 429, headers: { "retry-after": "7", server: "uvicorn", "set-cookie": "a=b" } });
    const { response } = await go(new Request("http://app/x"), "runs", answer);
    expect(response.status).toBe(429);
    expect(await response.json()).toEqual({ detail: "too many" });
    expect(Object.fromEntries(response.headers)).toEqual({ "cache-control": "no-store", "content-type": "application/json", "retry-after": "7" });
  });

  it("does not follow a redirect with the key", async () => {
    const { init } = await go(new Request("http://app/x"), "runs", Response.json([]));
    expect(init.redirect).toBe("manual");
  });

  it("never lets an uploaded file act as a page", async () => {
    const { response } = await go(new Request("http://app/x"), "attachments/i1/content", new Response("<svg/>"));
    expect(response.headers.get("content-security-policy")).toBe("default-src 'none'; sandbox");
  });

  it("says the backend cannot be reached, without its address", async () => {
    const { response } = await go(new Request("http://app/x"), "runs", new TypeError("connect ECONNREFUSED 10.0.0.8:8000"));
    expect(response.status).toBe(502);
    expect(await response.json()).toEqual({ detail: "The startIN backend cannot be reached.", code: "backend_unreachable" });
  });

  it("tells a slow backend from a stopped one", async () => {
    const { response } = await go(new Request("http://app/x"), "runs", new DOMException("late", "TimeoutError"));
    expect(response.status).toBe(504);
    expect(await response.json()).toMatchObject({ code: "backend_timeout" });
  });
});
