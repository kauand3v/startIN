import AxeBuilder from "@axe-core/playwright";
import { expect, test as base, type Page } from "@playwright/test";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

type Role = "admin" | "approver" | "member" | "viewer" | "empty";
type Stack = { backend: string; control: string; keys: Record<Role, string>; data: string; leaked: string };

export const ORIGIN = "http://127.0.0.1:3100";
export const stack = (): Stack => JSON.parse(readFileSync(join(__dirname, ".stack.json"), "utf8"));

/** Breaks or mends something outside startIN, or the backend itself. */
export async function control(path: string): Promise<void> {
  const answer = await fetch(`${stack().control}${path}`, { method: "POST" });
  expect(answer.ok, path).toBe(true);
}

/** What the CRM received: proof of what a tool really did. */
export async function crmNotes(): Promise<{ path: string; body: { text: string } }[]> {
  return (await (await fetch(`${stack().control}/crm`)).json()).crm;
}

/** Every byte the backend has on its disk: the database with what is not merged into it yet, and the log. */
export function stored(): string {
  const { data } = stack();
  return readdirSync(data)
    .filter((name) => name.startsWith("startin.db") || name.endsWith(".log"))
    .map((name) => readFileSync(join(data, name), "latin1"))
    .join("\n");
}

/** Straight to the backend, as another client would. */
export async function backend(role: Role, path: string, init: RequestInit = {}): Promise<{ status: number; body: any }> {
  const answer = await fetch(`${stack().backend}/api/v1${path}`, {
    ...init,
    headers: { "X-API-Key": stack().keys[role], "Content-Type": "application/json", ...init.headers },
  });
  return { status: answer.status, body: await answer.json().catch(() => null) };
}

/** Waits until an execution is in one of these states, and gives its record. */
export async function reaches(id: string, ...until: string[]): Promise<any> {
  let run: any;
  await expect
    .poll(async () => (run = (await backend("admin", `/runs/${id}`)).body).status, { timeout: 40_000 })
    .toMatch(new RegExp(`^(${(until.length ? until : ["completed", "failed", "cancelled"]).join("|")})$`));
  return run;
}

/** Starts an execution without the interface, and waits until it is in one of these states. */
export async function execution(role: Role, objective: string, ...until: string[]): Promise<any> {
  const started = await backend(role, "/runs", { method: "POST", body: JSON.stringify({ objective }) });
  expect(started.status).toBe(202);
  return reaches(started.body.id, ...until);
}

/** Signs in through the interface's own route, as the form does. */
export async function signIn(page: Page, role: Role): Promise<void> {
  const answer = await page.request.post(`${ORIGIN}/api/session`, {
    data: { key: stack().keys[role] },
    headers: { "X-StartIN-Request": "1", Origin: ORIGIN },
  });
  expect(answer.status()).toBe(200);
}

export const composer = (page: Page) => page.getByRole("textbox", { name: "Objective" });

export async function submit(page: Page, objective: string): Promise<string> {
  await composer(page).fill(objective);
  await page.getByRole("button", { name: "Execute" }).click();
  await page.waitForURL(/\?run=[\w-]+/);
  return new URL(page.url()).searchParams.get("run")!;
}

export const agent = (page: Page, name: string) => page.locator(`[data-agent="${name}"]`);

/** WCAG 2.2 A and AA, as far as a machine can tell. */
export async function expectAccessible(page: Page): Promise<void> {
  // Colours are measured, so whatever is coming in has to be there first.
  await page.waitForTimeout(700);
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
  expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => `${n.target.join(" ")} ${n.failureSummary?.split("\n")[1]?.trim()}`).join(" | ")}`)).toEqual([]);
}

/**
 * Every test fails on an error of the page itself, whatever else it checks.
 * `expected` names those that a test causes on purpose.
 */
export const test = base.extend<{ expected: RegExp[]; faults: void }>({
  expected: [[], { option: true }],
  faults: [
    async ({ page, expected }, use) => {
      const faults: string[] = [];
      page.on("pageerror", (error) => faults.push(`page error: ${error.message}`));
      page.on("console", (message) => {
        if (message.type() === "error") faults.push(`console: ${message.text()} ${message.location().url}`);
      });
      await use();
      expect(faults.filter((fault) => !expected.some((e) => e.test(fault)))).toEqual([]);
    },
    { auto: true },
  ],
});
export { expect };
