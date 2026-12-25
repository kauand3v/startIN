// @vitest-environment node
import { NextRequest } from "next/server";
import { describe, expect, it, vi } from "vitest";
import { config, proxy } from "./proxy";

const policy = () => proxy(new NextRequest("http://app/")).headers.get("content-security-policy")!;

describe("the content security policy", () => {
  it("allows only scripts with this answer's nonce", () => {
    vi.stubEnv("NODE_ENV", "production");
    const [first, second] = [policy(), policy()];
    expect(first).toMatch(/script-src 'self' 'nonce-[^']+' 'strict-dynamic';/);
    expect(first).not.toContain("unsafe-eval");
    expect(first).toContain("frame-ancestors 'none'");
    expect(first).toContain("object-src 'none'");
    expect(first).not.toBe(second);
  });

  it("is put on pages and not on the API or files", () => {
    const covered = (path: string) => new RegExp(`^${config.matcher[0]}$`).test(path);
    expect(covered("/")).toBe(true);
    expect(covered("/executions/abc")).toBe(true);
    expect(covered("/api/backend/runs")).toBe(false);
    expect(covered("/_next/static/x.js")).toBe(false);
  });
});
