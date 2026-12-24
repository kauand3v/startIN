import { afterEach, describe, expect, it, vi } from "vitest";
import { run, summary, workspace } from "@/test/fixtures";
import { problem, server } from "@/test/render";
import { api, ApiError, setSignedOutHandler } from "./client";
import { shouldRetry } from "./queries";

afterEach(() => setSignedOutHandler(() => {}));
const failure = (promise: Promise<unknown>) => promise.then(() => null, (error) => error as ApiError);

describe("calls", () => {
  it("asks the Control Center's own server and reads the answer", async () => {
    const backend = server({ runs: [summary()] });
    expect(await api.runs(5)).toEqual([summary()]);
    expect(backend.calls[0]).toMatchObject({ method: "GET", path: "/api/backend/runs" });
    expect(backend.calls[0]!.search.get("limit")).toBe("5");
  });

  it("marks every change, so that the server can tell it from another site's", async () => {
    const backend = server({ routes: { "POST /api/backend/runs": run({ status: "planning" }) } });
    await api.startRun({ objective: "Go" }, "key-1");
    const [call] = backend.calls;
    expect(call!.headers.get("x-startin-request")).toBe("1");
    expect(call!.headers.get("idempotency-key")).toBe("key-1");
    expect(call!.body).toEqual({ objective: "Go" });
  });

  it("escapes ids", async () => {
    const backend = server();
    await failure(api.run("../audit"));
    expect(backend.calls[0]!.path).toBe("/api/backend/runs/..%2Faudit");
  });

  it("keeps a status it does not know", async () => {
    server({ runs: [summary({ status: "hibernating" })] });
    expect((await api.runs(1))[0]!.status).toBe("hibernating");
  });

  it("reads an older backend, without the newer fields", async () => {
    server({ routes: { "GET /api/backend/runs/r": { id: "r", objective: "o", status: "planning", created_at: "2026-01-01T00:00:00Z" } } });
    expect(await api.run("r")).toMatchObject({ tasks: [], plan: null, approval_requests: [], cost: null });
  });
});

describe("failures", () => {
  it("says what the backend said, as a sentence", async () => {
    server({ routes: { "GET /api/backend/runs": problem(429, "too many active runs", "run_limit") } });
    const error = await failure(api.runs(1));
    expect(error).toMatchObject({ status: 429, code: "run_limit", message: "Too many active runs." });
  });

  it("names the field of a validation error", async () => {
    server({ routes: { "GET /api/backend/runs": Response.json({ detail: [{ loc: ["body", "objective"], msg: "too short" }] }, { status: 422 }) } });
    expect((await failure(api.runs(1)))!.message).toBe("objective: too short");
  });

  it("never shows a page of HTML as a reason", async () => {
    server({ routes: { "GET /api/backend/runs": new Response("<html>Traceback</html>", { status: 500 }) } });
    expect((await failure(api.runs(1)))!.message).toBe("The server answered with HTTP 500.");
  });

  it("refuses an answer of another shape instead of showing half of it", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    server({ routes: { "GET /api/backend/workspace": { version: 3 } } });
    expect(await failure(api.workspace())).toMatchObject({ code: "bad_answer" });
  });

  it("tells no answer from a refusal", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    const error = await failure(api.runs(1));
    expect(error).toMatchObject({ status: 0, unavailable: true });
    expect(new ApiError(502, "x").unavailable).toBe(true);
    expect(new ApiError(403, "x").unavailable).toBe(false);
  });

  it("does not blame the server for an answer that was cut off", async () => {
    const log = vi.spyOn(console, "error").mockImplementation(() => {});
    const cut = (error: Error) => new Response(new ReadableStream({ start: (c) => c.error(error) }));
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(cut(new TypeError("network error"))));
    expect(await failure(api.runs(1))).toMatchObject({ status: 0, unavailable: true });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(cut(new DOMException("left", "AbortError"))));
    expect(await api.runs(1).catch((error: Error) => error.name)).toBe("AbortError");
    expect(log).not.toHaveBeenCalled();
  });

  it("makes a change once when it is asked for twice, and again after the answer", async () => {
    const RESUME = "POST /api/backend/runs/run-1/resume";
    const backend = server({ routes: { [RESUME]: run({ id: "run-2" }) } });
    const [one, two] = await Promise.all([api.resumeRun("run-1"), api.resumeRun("run-1")]);
    expect(one).toBe(two);
    expect(backend.to(RESUME)).toHaveLength(1);
    backend.set(RESUME, problem(409, "already resumed"));
    expect(await failure(api.resumeRun("run-1"))).toMatchObject({ status: 409 });
    expect(backend.to(RESUME)).toHaveLength(2);
  });

  it("announces the end of the session, but not a wrong key at sign-in", async () => {
    const out = vi.fn();
    setSignedOutHandler(out);
    server({
      workspace: workspace(),
      routes: { "GET /api/backend/runs": problem(401, "x", "signed_out"), "POST /api/session": problem(401, "x", "key_refused") },
    });
    await failure(api.signIn("bad"));
    expect(out).not.toHaveBeenCalled();
    await failure(api.runs(1));
    expect(out).toHaveBeenCalledOnce();
  });

  it("tries again only what was not answered", () => {
    expect(shouldRetry(0, new ApiError(503, "x"))).toBe(true);
    expect(shouldRetry(0, new ApiError(0, "x"))).toBe(true);
    expect(shouldRetry(2, new ApiError(0, "x"))).toBe(false);
    expect(shouldRetry(0, new ApiError(403, "x"))).toBe(false);
    expect(shouldRetry(0, new ApiError(429, "x"))).toBe(false);
  });
});
