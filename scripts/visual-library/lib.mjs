// Shared by capture.mjs and record.mjs: one browser setup and the checks every
// image must pass (no console errors, failed requests, error pages, overlays
// or text shaped like a credential).
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import { cpus, setPriority } from "node:os";
const { chromium } = createRequire(import.meta.url)("playwright");

// A model on the same computer goes first: otherwise the recording slows the
// agents down until the backend's time limits stop them.
setPriority(19);

/**
 * Keep this program and its browsers on some processor cores, such as "3".
 * A model on the CPU waits for its slowest thread, so one shared core makes
 * the whole model slow. With no argument, all cores are used again. Linux only.
 */
export function useCores(cores = `0-${cpus().length - 1}`) {
  const parents = new Map(execFileSync("ps", ["-eo", "pid=,ppid="], { encoding: "utf8" }).trim().split("\n").map((l) => l.trim().split(/\s+/)));
  const ours = (pid) => pid === String(process.pid) || (parents.has(pid) && ours(parents.get(pid)));
  for (const pid of parents.keys()) {
    if (!ours(pid)) continue;
    try { execFileSync("taskset", ["-a", "-c", "-p", cores, pid], { stdio: "ignore" }); } catch { /* it has ended */ }
  }
}

export const VIEWPORT = { width: 1440, height: 900 };
export const BASE_URL = process.env.BASE_URL ?? "http://127.0.0.1:3000";

const SECRETS = [
  /\bkai_[0-9a-f]{12}_[\w-]{20,}/, // startIN API keys
  /\bsk-[\w-]{16,}/, /\bAIza[\w-]{30,}/, /\bgh[pousr]_\w{30,}/, /\bxox[abpr]-[\w-]{10,}/,
  /\beyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]+/, /-----BEGIN [A-Z ]*PRIVATE KEY-----/,
  /\bBearer\s+[\w.-]{20,}/i,
  /[\w.+-]+@(?!example\.(?:com|org|net)\b)[\w-]+\.[a-z]{2,}/i, // e-mail addresses
  /\/(?:home|Users|root)\/\w+/,
];

/** SCALE=1 draws a quarter of the pixels: smoother recordings on a slow computer. */
export async function open({ scale = Number(process.env.SCALE ?? 2), ...options } = {}) {
  const browser = await chromium.launch();
  const context = await browser.newContext({
    viewport: VIEWPORT, deviceScaleFactor: scale, colorScheme: "dark", locale: "en-GB",
    timezoneId: "UTC", ...options,
  });
  const page = await context.newPage();
  const problems = [];
  page.on("console", (m) => m.type() === "error" && problems.push(`console: ${m.text()}`));
  page.on("pageerror", (e) => problems.push(`page error: ${e.message}`));
  page.on("response", (r) => r.status() >= 400 && problems.push(`HTTP ${r.status()} ${r.url()}`));
  return { browser, context, page, problems };
}

export async function check(page) {
  const found = [];
  const text = await page.evaluate(() => {
    const values = [...document.querySelectorAll("input,textarea")]
      .filter((e) => e.type !== "password").map((e) => e.value);
    return [document.body.innerText, ...values].join("\n");
  });
  for (const pattern of SECRETS) {
    if (pattern.test(text)) found.push(`text matches ${pattern}`);
  }
  if (await page.locator("nextjs-portal, vite-error-overlay").count()) found.push("development overlay");
  if (/This page could not be found|Application error|ERR_CONNECTION/.test(text)) found.push("error page");
  return found;
}
