import { devices } from "@playwright/test";
import { backend, composer, execution, expect, expectAccessible, ORIGIN, signIn, submit, test } from "./support";

const PAGES = [
  ["/", null], ["/workspace", "Workspace"], ["/orchestration", "Orchestration"], ["/agents", "Agents"], ["/agents/analyst", "Analyst"],
  ["/executions", "Executions"], ["/governance", "Governance"], ["/governance?tab=permissions", "Governance"], ["/governance?tab=audit", "Governance"],
  ["/knowledge", "Knowledge"], ["/knowledge?tab=search", "Knowledge"], ["/knowledge?tab=memory", "Knowledge"], ["/integrations", "Integrations"],
  ["/system", "System"], ["/settings", "Settings"],
] as const;
const overflow = () => document.documentElement.scrollWidth - document.documentElement.clientWidth;

test("every page opens with real data, without faults, and can be used by everybody", async ({ page }) => {
  test.setTimeout(180_000);
  const run = await execution("admin", "Prepare the launch of the booking product");
  await signIn(page, "admin");
  for (const [path, title] of [...PAGES, [`/?run=${run.id}`, null], [`/executions/${run.id}`, null], [`/orchestration?run=${run.id}`, "Orchestration"]] as const) {
    await test.step(path, async () => {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1, ...(title ? { name: title } : {}) }).first()).toBeVisible();
      await page.waitForLoadState("networkidle").catch(() => {});
      await expectAccessible(page);
      expect(await page.evaluate(overflow), "sideways scrolling").toBe(0);
    });
  }
});

for (const [name, viewport] of [["phone", devices["iPhone 13"].viewport], ["tablet", { width: 820, height: 1180 }], ["laptop", { width: 1280, height: 720 }]] as const) {
  test(`fits a ${name}`, async ({ page }) => {
    test.setTimeout(120_000);
    await page.setViewportSize(viewport);
    await signIn(page, "admin");
    for (const [path] of PAGES) {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
      expect(await page.evaluate(overflow), path).toBe(0);
    }
    if (viewport.width < 768) {
      await page.getByRole("button", { name: "Open the navigation" }).click();
      await page.getByRole("dialog", { name: "Navigation" }).getByRole("link", { name: "Executions" }).click();
      await expect(page).toHaveURL(/\/executions$/);
      await expect(page.getByRole("dialog", { name: "Navigation" })).toHaveCount(0);
      await page.goto("/");
      await expect(composer(page)).toBeInViewport();
      await expectAccessible(page);
    }
  });
}

test("the other views and the dialogs can be used by everybody too", async ({ page }) => {
  test.setTimeout(120_000);
  const run = await execution("member", "Follow-up for the views and dialogs", "completed", "waiting");
  await signIn(page, "admin");
  await page.goto(`/?run=${run.id}`);
  for (const view of ["Immersive", "Focus", "Command"]) {
    await page.getByRole("radio", { name: view }).click();
    await expect(page.getByRole("heading", { level: 1, name: run.objective })).toBeVisible();
    await test.step(view, () => expectAccessible(page));
  }
  const dialogs: [string, () => Promise<void>][] = [
    ["the settings of an execution", () => page.getByRole("button", { name: "Execution settings" }).click()],
    ["an agent", () => page.locator('[data-agent="analyst"]').click()],
    ["a request", () => page.getByRole("button", { name: "Review and decide" }).first().click()],
    ["the palette", () => page.keyboard.press("Control+k")],
    ["the notifications", () => page.getByRole("button", { name: /^Notifications/ }).click()],
  ];
  for (const [name, open] of dialogs) {
    await test.step(name, async () => {
      await open();
      await expect(page.getByRole("dialog").or(page.getByRole("menu")).first()).toBeVisible();
      await expectAccessible(page);
      await page.keyboard.press("Escape");
      await expect(page.getByRole("dialog").or(page.getByRole("menu"))).toHaveCount(0);
    });
  }
});

test("everything can be reached from the keyboard", async ({ page }) => {
  await signIn(page, "admin");
  await page.goto("/");
  await expect(composer(page)).toBeEnabled();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to the content" })).toBeFocused();
  await page.keyboard.press("Control+k");
  await page.getByRole("combobox").or(page.getByRole("dialog").getByRole("textbox")).first().fill("govern");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/governance/);
  await page.keyboard.press("g");
  await page.keyboard.press("e");
  await expect(page).toHaveURL(/\/executions/);
  await page.keyboard.press("?");
  await expect(page.getByRole("dialog", { name: /shortcuts/i })).toBeVisible();
  await expectAccessible(page);
});

test("a person who asked for less motion gets the same information, still", async ({ browser }) => {
  const context = await browser.newContext({ reducedMotion: "reduce", viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  await signIn(page, "admin");
  await page.goto(ORIGIN);
  await submit(page, "One step without motion");
  await expect(page.locator('[data-agent][data-phase="working"], [data-agent][data-phase="done"]').first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Read the result" })).toBeVisible({ timeout: 20_000 });
  const moving = await page.evaluate(() => document.getAnimations().filter((a) => a.playState === "running" && a.effect?.getTiming().iterations === Infinity).length);
  expect(moving).toBe(0);
  await context.close();
});

test("a document is added, searched, cited by an execution and deleted", async ({ page }) => {
  await signIn(page, "admin");
  await page.goto("/knowledge");
  await page.getByLabel("PDF files to add").setInputFiles("e2e/fixtures/service-contract.pdf");
  const row = page.getByRole("list", { name: "Documents" }).getByRole("listitem").filter({ hasText: "service-contract.pdf" }).first();
  await expect(row).toContainText("Ready");
  await page.getByRole("tab", { name: "Search" }).click();
  await page.getByLabel("What to look for").fill("notice before the contract ends");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("list", { name: "Passages" })).toContainText("service-contract.pdf");

  const run = await execution("admin", "What do the documents say about notice periods?");
  await page.goto(`/executions/${run.id}`);
  await expect(page.getByText("service-contract.pdf").first()).toBeVisible();

  await page.goto("/knowledge");
  await row.getByRole("button", { name: "Delete service-contract.pdf" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Delete document" }).click();
  await expect(page.getByText("Document deleted")).toBeVisible();
  expect((await backend("admin", "/knowledge/documents")).body).toEqual([]);
});

test("a conversation is kept, continued and forgotten", async ({ page }) => {
  await signIn(page, "member");
  await page.goto("/");
  await page.getByRole("button", { name: "Execution settings" }).click();
  await page.getByLabel(/conversation|remember/i).selectOption("new");
  await page.keyboard.press("Escape");
  const first = await submit(page, "One step to remember");
  await expect(page.getByRole("list", { name: "With this objective" })).toContainText("Continues conversation");
  await expect(page.getByRole("button", { name: "Read the result" })).toBeVisible({ timeout: 20_000 });
  await submit(page, "One step that builds on it");
  await page.waitForURL((url) => url.searchParams.get("run") !== first);
  await page.goto("/workspace");
  const conversation = page.getByRole("list", { name: "Conversations" }).getByRole("listitem").filter({ hasText: "One step to remember" });
  await expect(conversation).toContainText("2 recent executions");
  await conversation.getByRole("button", { name: "Delete this conversation" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Delete conversation" }).click();
  await expect(page.getByText("Conversation deleted")).toBeVisible();
});
