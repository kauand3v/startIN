import { backend, composer, control, execution, expect, ORIGIN, signIn, submit, test } from "./support";

test.describe("when something is wrong", () => {
  test("an empty or too long objective is not sent", async ({ page }) => {
    await signIn(page, "member");
    const { limits } = (await backend("member", "/workspace")).body;
    await page.goto("/");
    let sent = 0;
    page.on("request", (request) => request.method() === "POST" && (sent += 1));
    await composer(page).fill("   ");
    await page.getByRole("button", { name: "Execute" }).click();
    await expect(page.getByRole("alert").filter({ hasText: "Write what you would like to accomplish." })).toBeVisible();
    await composer(page).fill("x".repeat(limits.objective_max_chars + 1));
    await page.getByRole("button", { name: "Execute" }).click();
    await expect(page.getByRole("alert").filter({ hasText: "The objective is too long" })).toBeVisible();
    expect(sent).toBe(0);
  });

  test("a failed execution says what failed, and what was kept", async ({ page }) => {
    await signIn(page, "admin");
    await page.goto("/");
    const id = await submit(page, "Handle the outage of the service");
    await page.getByRole("button", { name: /See what happened|Read the result/ }).click({ timeout: 30_000 });
    await expect(page.getByRole("dialog", { name: "Result" }).getByRole("alert")).toBeVisible();
    await page.goto(`/executions/${id}`);
    await expect(page.getByText("Failed").first()).toBeVisible();
    await expect(page.getByText("Skipped").first()).toBeVisible();
    await expect(page.getByText("Done").first()).toBeVisible();
    await expect(page.getByRole("button", { name: "Resume" })).toBeVisible();
    await page.goto("/system");
    await expect(page.getByRole("link", { name: /Handle the outage of the service/ })).toBeVisible();
  });

  test("a provider that does not answer is not shown as connected, and no other is either", async ({ page }) => {
    await signIn(page, "admin");
    await control("/model/down");
    try {
      const run = await execution("admin", "One step without a model");
      expect(run.status).toBe("failed");
      await page.goto(`/executions/${run.id}`);
      await expect(page.getByRole("alert").first()).toBeVisible();
      await page.goto("/integrations");
      const providers = page.getByRole("region", { name: "Model providers" });
      await expect(providers.getByRole("listitem").filter({ hasText: "Ollama" }).first()).toContainText("Disconnected");
      await expect(providers.getByText("Not configured")).toHaveCount(3);
      await expect(providers.getByText("Connected", { exact: true })).toHaveCount(0);
    } finally {
      await control("/model/up");
    }
  });

  test.describe("an answer that is lost on the way", () => {
    test.use({ expected: [/ERR_FAILED.*\/api\/backend\/runs/] });

    test("is said, and sending it again opens the execution that did start", async ({ page }) => {
      await signIn(page, "member");
      await page.goto("/");
      // The backend gets the objective, and the browser never hears of it.
      await page.route("**/api/backend/runs", async (route) => {
        if (route.request().method() !== "POST") return route.continue();
        await route.fetch();
        await route.abort("failed");
      });
      await composer(page).fill("One step with a lost answer");
      await page.getByRole("button", { name: "Execute" }).click();
      const unsure = page.getByRole("alert").filter({ hasText: "The execution may have started anyway." });
      await expect(unsure).toBeVisible();
      await expect(composer(page)).toHaveValue("One step with a lost answer");
      const started = async () =>
        ((await backend("member", "/runs?limit=100")).body as { id: string; objective: string }[]).filter((r) => r.objective === "One step with a lost answer");
      const [first] = await started();
      await page.unroute("**/api/backend/runs");
      await page.getByRole("button", { name: "Execute" }).click();
      await page.waitForURL(/\?run=/);
      expect(new URL(page.url()).searchParams.get("run")).toBe(first!.id);
      expect(await started()).toHaveLength(1);
    });
  });

  test.describe("the backend", () => {
    test.use({ expected: [/status of 50[234]/] });

    test("that stops is said on every page, and the interface goes on by itself when it is back", async ({ page }) => {
      await signIn(page, "admin");
      await execution("admin", "One step before the stop");
      await page.goto("/executions");
      await expect(page.getByRole("link", { name: /One step before the stop/ })).toBeVisible();
      await control("/backend/stop");
      try {
        await page.goto("/");
        await expect(page.getByRole("alert").filter({ hasText: "may be out of date" })).toBeVisible({ timeout: 20_000 });
        await expect(page.getByRole("link", { name: /Backend not answering/ })).toBeVisible({ timeout: 20_000 });
        await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Agents" }).click();
        await expect(page.getByRole("main").getByRole("alert")).toBeVisible({ timeout: 20_000 });
      } finally {
        await control("/backend/start");
      }
      await expect(page.getByRole("link", { name: /All systems operational/ })).toBeVisible({ timeout: 40_000 });
      await expect(page.getByRole("main").getByRole("link", { name: /Researcher/ })).toBeVisible({ timeout: 40_000 });
      await expect(page.getByText("may be out of date")).toHaveCount(0, { timeout: 40_000 });
      // What was done before is still there.
      await page.goto("/executions");
      await expect(page.getByRole("link", { name: /One step before the stop/ })).toBeVisible();
    });
  });

  test("a viewer follows, and cannot start, change or decide anything", async ({ page }) => {
    await signIn(page, "viewer");
    await page.goto("/");
    await expect(composer(page)).toBeDisabled();
    await expect(page.getByRole("button", { name: "Execute" })).toBeDisabled();
    await page.goto("/knowledge");
    await expect(page.getByRole("heading", { level: 1, name: "Knowledge" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Add documents" })).toHaveCount(0);
    await page.goto("/governance?tab=audit");
    await expect(page.getByText("Your role cannot see this")).toBeVisible();
    const refused = await page.request.post("/api/backend/runs", {
      data: { objective: "past the interface" },
      headers: { "X-StartIN-Request": "1", Origin: ORIGIN },
    });
    expect(refused.status()).toBe(403);
  });

  test("an address that leads nowhere offers a way back", async ({ page }) => {
    await signIn(page, "admin");
    await page.goto("/executions/does-not-exist");
    await expect(page.getByRole("alert").or(page.getByText(/not found|no such/i)).first()).toBeVisible();
  });
  test.use({ expected: [/status of (403|404)/] });
});

test("an empty workspace says how to begin, and shows nothing of another one", async ({ page }) => {
  await signIn(page, "empty");
  await page.goto("/");
  await expect(page.getByText("Nothing was executed yet")).toBeVisible();
  for (const [path, text] of [
    ["/executions", "Nothing was run yet"],
    ["/orchestration", "Nothing was orchestrated yet"],
    ["/governance", "Nothing waits for a decision"],
    ["/knowledge", "There are no documents"],
    ["/workspace", /No conversation yet/],
  ] as const) {
    await page.goto(path);
    await expect(page.getByText(text).first(), path).toBeVisible();
    await expect(page.getByText(/outage|follow-up/i), path).toHaveCount(0);
  }
});
