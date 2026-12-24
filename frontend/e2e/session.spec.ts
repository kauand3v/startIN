import { expect, expectAccessible, ORIGIN, signIn, stack, test } from "./support";

test.describe("signing in", () => {
  // The browser itself writes a line about every answer that is a refusal.
  test.use({ expected: [/status of 401/] });

  test("asks for a key, refuses a wrong one, and opens the page that was asked for", async ({ page }) => {
    await page.goto("/executions");
    const key = page.getByLabel("API key");
    await expect(key).toBeVisible();
    await expectAccessible(page);
    await key.fill("kai_wrong_key");
    await page.getByRole("button", { name: /Sign in/ }).click();
    await expect(page.getByText(/key/i).filter({ hasText: /not accept|refused|invalid|not recogni/i })).toBeVisible();

    await key.fill(stack().keys.admin);
    await page.getByRole("button", { name: /Sign in/ }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Executions" })).toBeVisible();
    await expect(page).toHaveURL(/\/executions$/);
  });

  test("leaves the key where no script can read it", async ({ page, context }) => {
    await signIn(page, "admin");
    await page.goto("/");
    await expect(page.getByRole("button", { name: /^Account: admin-user/ })).toBeVisible();
    const key = stack().keys.admin;
    const seen = await page.evaluate(() => JSON.stringify([document.cookie, { ...localStorage }, { ...sessionStorage }, document.documentElement.outerHTML]));
    expect(seen).not.toContain(key);
    const cookie = (await context.cookies()).find((c) => c.name.endsWith("startin_session"))!;
    expect(cookie).toMatchObject({ httpOnly: true, sameSite: "Strict" });
    expect(cookie.value).not.toContain(key);
    expect(Buffer.from(cookie.value, "base64url").toString("latin1")).not.toContain(key);
  });

  test("ends with signing out, also for a page left open", async ({ page, context }) => {
    await signIn(page, "member");
    await page.goto("/settings");
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page.getByLabel("API key")).toBeVisible();
    expect((await context.cookies()).filter((c) => c.name.endsWith("startin_session"))).toEqual([]);
    expect((await page.request.get("/api/backend/workspace")).status()).toBe(401);
  });
});

test.describe("the server of the interface", () => {
  test("refuses a change asked for by another site", async ({ page }) => {
    await signIn(page, "admin");
    const data = { objective: "from elsewhere" };
    const send = (headers: Record<string, string>) => page.request.post("/api/backend/runs", { data, headers });
    expect((await send({ Origin: "https://evil.example", "X-StartIN-Request": "1" })).status()).toBe(403);
    expect((await send({ Origin: ORIGIN })).status()).toBe(403);
  });

  test("passes on only the routes the interface uses", async ({ page }) => {
    await signIn(page, "admin");
    for (const path of ["/api/backend/keys", "/api/backend/../metrics", "/api/backend/%2e%2e/metrics", "/api/backend/runs/..%2f..%2fmetrics"]) {
      expect((await page.request.get(path)).status(), path).toBe(404);
    }
  });

  test("sends pages with a policy that allows no script from elsewhere", async ({ page }) => {
    const answer = (await page.goto("/"))!;
    const policy = answer.headers()["content-security-policy"]!;
    expect(policy).toMatch(/script-src [^;]*'nonce-/);
    expect(policy).toContain("frame-ancestors 'none'");
    expect(policy.match(/script-src [^;]*/)![0]).not.toContain("unsafe-eval");
    expect(answer.headers()["x-content-type-options"]).toBe("nosniff");
  });

  test("does not offer the prototype with simulated numbers", async ({ page }) => {
    expect((await page.request.get("/dashboard")).status()).toBe(404);
  });
});
