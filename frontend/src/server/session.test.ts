// @vitest-environment node
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { clearSession, cookieName, encryptionKey, isSecure, open, readSession, seal, sessionCookie, type Session } from "./session";

const env = (values: Record<string, string>) => values as unknown as NodeJS.ProcessEnv;
const key = encryptionKey(env({ SESSION_SECRET: "a".repeat(32) }));
const session: Session = { v: 1, key: "kai_secret", exp: 2_000 };

describe("the sealed session", () => {
  it("opens to what was sealed, and hides the key", () => {
    const value = seal(session, key);
    expect(open(value, { key, now: 1_000 })).toEqual(session);
    expect(value).not.toContain("kai_secret");
    expect(Buffer.from(value, "base64url").toString("latin1")).not.toContain("kai_secret");
  });

  it("differs each time, even for the same key", () => {
    expect(seal(session, key)).not.toBe(seal(session, key));
  });

  it("is refused when it is over", () => {
    expect(open(seal(session, key), { key, now: 2_000 })).toBeNull();
  });

  it("is refused when any byte was changed", () => {
    const raw = Buffer.from(seal(session, key), "base64url");
    for (const index of [0, 12, 28, raw.length - 1]) {
      const changed = Buffer.from(raw);
      changed[index] = changed[index]! ^ 1;
      expect(open(changed.toString("base64url"), { key, now: 0 })).toBeNull();
    }
  });

  it("is refused with another secret, and for garbage", () => {
    const other = encryptionKey(env({ SESSION_SECRET: "b".repeat(32) }));
    expect(open(seal(session, key), { key: other, now: 0 })).toBeNull();
    for (const value of [undefined, "", "x", "not a session at all, but long enough to be one"]) {
      expect(open(value, { key, now: 0 })).toBeNull();
    }
  });
});

describe("the secret", () => {
  it("refuses a short one", () => {
    expect(() => encryptionKey(env({ SESSION_SECRET: "short" }))).toThrow(/32 characters/);
  });

  it("can come from a file", () => {
    const file = join(mkdtempSync(join(tmpdir(), "startin-")), "secret");
    writeFileSync(file, `${"a".repeat(32)}\n`);
    expect(encryptionKey(env({ SESSION_SECRET_FILE: file }))).toEqual(key);
  });

  it("without one, is random and lasts as long as the process", () => {
    const made = encryptionKey(env({}));
    expect(made).toHaveLength(32);
    expect(encryptionKey(env({}))).toBe(made);
  });
});

describe("the cookie", () => {
  it("cannot be read by scripts or sent from another site", () => {
    expect(sessionCookie("v", { secure: true, maxAge: 60 })).toEqual({
      name: "__Host-startin_session", value: "v", httpOnly: true, secure: true, sameSite: "strict", path: "/", maxAge: 60,
    });
    expect(cookieName(false)).toBe("startin_session");
  });

  it("is Secure when the browser came over HTTPS, or when the operator says so", () => {
    const from = (url: string, headers: Record<string, string> = {}) => new Request(url, { headers });
    expect(isSecure(from("https://a.test/"), env({}))).toBe(true);
    expect(isSecure(from("http://a.test/"), env({}))).toBe(false);
    expect(isSecure(from("http://a.test/", { "x-forwarded-proto": "https, http" }), env({}))).toBe(true);
    expect(isSecure(from("http://a.test/"), env({ SESSION_COOKIE_SECURE: "true" }))).toBe(true);
    expect(isSecure(from("https://a.test/"), env({ SESSION_COOKIE_SECURE: "false" }))).toBe(false);
  });

  it("is read under either name, and signing out expires the one that is there", () => {
    const value = seal({ ...session, exp: Date.now() + 60_000 });
    const jar = new Map([["startin_session", { value }]]);
    expect(readSession({ get: (name) => jar.get(name) })?.key).toBe("kai_secret");
    const set: unknown[] = [];
    clearSession({ get: (n) => jar.get(n), has: (n) => jar.has(n), set: (cookie) => set.push(cookie) });
    expect(set).toEqual([expect.objectContaining({ name: "startin_session", value: "", maxAge: 0 })]);
  });
});
