import { afterEach, expect, it, vi } from "vitest";

vi.mock("./prototype", () => ({ PrototypeDashboard: () => null }));
afterEach(() => vi.unstubAllEnvs());

/** Its numbers are simulated, so nobody may meet it in production. */
it("the prototype with simulated numbers opens in development only", async () => {
  const { default: Page } = await import("./page");
  vi.stubEnv("NODE_ENV", "production");
  expect(() => Page()).toThrow(/NEXT_(NOT_FOUND|HTTP_ERROR_FALLBACK;404)/);
  vi.stubEnv("NODE_ENV", "development");
  expect(Page()).toBeTruthy();
});
