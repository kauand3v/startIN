// @vitest-environment node
import { NextRequest } from "next/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { workspace } from "@/test/fixtures";
import { open } from "@/server/session";

const jar = new Map<string, { value: string }>();
const written: { name: string; value: string; httpOnly: boolean; maxAge: number }[] = [];
vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) => jar.get(name),
    has: (name: string) => jar.has(name),
    set: (cookie: (typeof written)[number]) => {
      written.push(cookie);
      if (cookie.maxAge > 0) jar.set(cookie.name, { value: cookie.value });
      else jar.delete(cookie.name);
    },
  }),
}));

const { DELETE, POST } = await import("./session/route");
const { GET: backendGet, POST: backendPost } = await import("./backend/[...path]/route");
const { GET: ready } = await import("./ready/route");

const own = { "x-startin-request": "1", "sec-fetch-site": "same-origin" };
const post = (body: unknown, headers: Record<string, string> = own) =>
  POST(new NextRequest("http://app/api/session", { method: "POST", body: JSON.stringify(body), headers }));
const answers = (...replies: (Response | Error)[]) => {
  const mock = vi.fn(async (..._args: unknown[]) => {
    const reply = replies.shift();
    if (!reply || reply instanceof Error) throw reply ?? new Error("no more answers");
    return reply;
  });
  vi.stubGlobal("fetch", mock);
  return mock;
};
const params = (path: string) => ({ params: Promise.resolve({ path: path.split("/") }) });

beforeEach(() => {
  jar.clear();
  written.length = 0;
  vi.stubEnv("API_URL", "http://api");
});

const signIn = async () => {
  answers(Response.json(workspace()));
  await post({ key: "kai_secret" });
};

describe("signing in", () => {
  it("asks the backend, and keeps the key in a cookie the browser cannot read", async () => {
    const fetched = answers(Response.json(workspace()));
    const response = await post({ key: " kai_secret " });
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ ok: true });
    expect(fetched).toHaveBeenCalledWith("http://api/api/v1/workspace", expect.objectContaining({
      headers: expect.objectContaining({ Authorization: "Bearer kai_secret" }),
    }));
    expect(written).toHaveLength(1);
    expect(written[0]).toMatchObject({ httpOnly: true, maxAge: 12 * 3600 });
    expect(written[0]!.value).not.toContain("kai_secret");
    expect(open(written[0]!.value)?.key).toBe("kai_secret");
  });

  it.each([
    ["a key the backend refuses", Response.json({ detail: "x" }, { status: 401 }), 401, "key_refused"],
    ["a workspace the key cannot open", Response.json({ detail: "x" }, { status: 403 }), 403, "tenant_refused"],
    ["a backend without the runs API", Response.json({ detail: "x" }, { status: 404 }), 409, "runs_api_off"],
    ["an answer that is not understood", Response.json({ hello: 1 }), 502, "bad_answer"],
    ["a shared key without a workspace", Response.json({ ...workspace(), principal: { ...workspace().principal, tenant_id: null } }), 422, "tenant_required"],
    ["a stopped backend", new TypeError("ECONNREFUSED"), 502, "backend_unreachable"],
  ])("explains %s and opens no session", async (_name, answer, status, code) => {
    answers(answer);
    const response = await post({ key: "kai_x" });
    expect(response.status).toBe(status);
    expect(await response.json()).toMatchObject({ code });
    expect(written).toEqual([]);
  });

  it.each([[{}], [{ key: "" }], [{ key: "two words" }], [{ key: "a\r\nX: 1" }], [{ key: "k".repeat(600) }], [{ key: "k", tenant: "a/b" }]])(
    "refuses %j without asking the backend",
    async (body) => {
      const fetched = answers();
      expect((await post(body)).status).toBe(422);
      expect(fetched).not.toHaveBeenCalled();
    },
  );

  it("refuses another site, in and out", async () => {
    const fetched = answers();
    expect((await post({ key: "kai_x" }, { "sec-fetch-site": "cross-site" })).status).toBe(403);
    expect((await DELETE(new NextRequest("http://app/api/session", { method: "DELETE" }))).status).toBe(403);
    expect(fetched).not.toHaveBeenCalled();
  });

  it("signs out", async () => {
    await signIn();
    const response = await DELETE(new NextRequest("http://app/api/session", { method: "DELETE", headers: own }));
    expect(response.status).toBe(204);
    expect(jar.size).toBe(0);
  });
});

describe("the way to the backend", () => {
  const get = (path: string) => backendGet(new NextRequest(`http://app/api/backend/${path}`), params(path));

  it("needs a session", async () => {
    const fetched = answers();
    const response = await get("runs");
    expect(response.status).toBe(401);
    expect(await response.json()).toMatchObject({ code: "signed_out" });
    expect(fetched).not.toHaveBeenCalled();
  });

  it("carries the session's key", async () => {
    await signIn();
    const fetched = answers(Response.json([]));
    expect((await get("runs")).status).toBe(200);
    expect(new Headers((fetched.mock.calls[0]![1] as RequestInit).headers).get("authorization")).toBe("Bearer kai_secret");
  });

  it("does not offer other routes, even signed in", async () => {
    await signIn();
    const fetched = answers();
    expect((await get("metrics")).status).toBe(404);
    expect(fetched).not.toHaveBeenCalled();
  });

  it("refuses a change that comes from another site", async () => {
    await signIn();
    const fetched = answers();
    const request = new NextRequest("http://app/api/backend/approvals/a1/approve", {
      method: "POST", headers: { "x-startin-request": "1", "sec-fetch-site": "same-site" },
    });
    expect((await backendPost(request, params("approvals/a1/approve"))).status).toBe(403);
    expect(fetched).not.toHaveBeenCalled();
  });

  it("passes on what the backend refuses, and keeps the session", async () => {
    await signIn();
    answers(Response.json({ detail: "missing permission" }, { status: 403 }));
    const request = new NextRequest("http://app/api/backend/approvals/a1/approve", { method: "POST", headers: own });
    expect((await backendPost(request, params("approvals/a1/approve"))).status).toBe(403);
    expect(jar.size).toBe(1);
  });

  it("ends the session when the key was revoked", async () => {
    await signIn();
    answers(Response.json({ detail: "invalid" }, { status: 401 }));
    expect((await get("runs")).status).toBe(401);
    expect(jar.size).toBe(0);
  });
});

describe("the readiness report", () => {
  it("is only for signed-in people", async () => {
    expect((await ready()).status).toBe(401);
  });

  it("shows a backend that is not ready as an answer, and one that is down as an error", async () => {
    await signIn();
    answers(Response.json({ status: "not_ready", checks: { database: "error" } }, { status: 503 }));
    const response = await ready();
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ status: "not_ready", checks: { database: "error" } });
    answers(new TypeError("ECONNREFUSED"));
    expect((await ready()).status).toBe(502);
  });
});
