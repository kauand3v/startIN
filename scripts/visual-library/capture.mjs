// Takes the screenshots of the visual library from a running startIN.
//
//   BASE_URL=http://127.0.0.1:3000 node capture.mjs [name ...]
//
// Writes the PNG original and a WebP for the gallery, and stops with an error
// if a page has a console error, a failed request or text like a credential.
import { execFileSync } from "node:child_process";
import { mkdirSync } from "node:fs";
import { join, resolve } from "node:path";
import { BASE_URL, check, open } from "./lib.mjs";
import { SCREENS } from "./screens.mjs";

const out = resolve(import.meta.dirname, "../../assets/screenshots");
mkdirSync(out, { recursive: true });
const only = process.argv.slice(2);
let failed = false;

for (const { name, path, ready, prepare, signedIn } of SCREENS) {
  if (only.length && !only.includes(name)) continue;
  const { browser, page, problems } = await open();
  try {
    if (signedIn) await (await import("./session.mjs")).signIn(page);
    await page.goto(BASE_URL + path, { waitUntil: "load" });
    await ready(page);
    await prepare?.(page);
    await page.evaluate(() => document.fonts.ready);
    await page.waitForTimeout(2500); // entrance animations
    const png = join(out, `${name}.png`);
    const found = [...problems, ...(await check(page))];
    if (found.length) {
      failed = true;
      console.error(`${name}: not saved\n  ${found.join("\n  ")}`);
      continue;
    }
    await page.screenshot({ path: png });
    execFileSync("ffmpeg", ["-hide_banner", "-loglevel", "error", "-y", "-i", png, "-c:v", "libwebp", "-quality", "88", "-compression_level", "6", png.replace(/png$/, "webp")]);
    console.log(`${name}: ${page.url().replace(BASE_URL, "")}`);
  } catch (error) {
    failed = true;
    console.error(`${name}: ${error.message.split("\n")[0]}`);
  } finally {
    await browser.close();
  }
}
process.exit(failed ? 1 : 0);
