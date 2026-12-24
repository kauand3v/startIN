// @vitest-environment node
import { describe, expect, it } from "vitest";
import { isSameOrigin } from "./same-origin";

const ask = (headers: Record<string, string>) => isSameOrigin(new Request("http://app.test/x", { method: "POST", headers }));
const mark = { "x-startin-request": "1" };

describe("isSameOrigin", () => {
  it("needs the header no other site can add", () => {
    expect(ask({ "sec-fetch-site": "same-origin" })).toBe(false);
    expect(ask({ ...mark, "sec-fetch-site": "same-origin" })).toBe(true);
  });

  it.each(["cross-site", "same-site", "none"])("refuses a request the browser calls %s", (site) => {
    expect(ask({ ...mark, "sec-fetch-site": site })).toBe(false);
  });

  it("compares the origin with the host in browsers that do not say", () => {
    expect(ask({ ...mark, host: "app.test", origin: "https://app.test" })).toBe(true);
    expect(ask({ ...mark, host: "app.test", origin: "https://evil.test" })).toBe(false);
    expect(ask({ ...mark, host: "inner:3000", "x-forwarded-host": "app.test", origin: "https://app.test" })).toBe(true);
    expect(ask({ ...mark, host: "app.test", origin: "null" })).toBe(false);
  });

  it("accepts a client that is not a browser", () => {
    expect(ask(mark)).toBe(true);
  });
});
