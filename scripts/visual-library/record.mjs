// Records the scenes that need no execution in progress (05 to 10).
//   STARTIN_API_KEY=... RUN=<finished execution> node record.mjs <work directory> [name ...]
import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import { check, open } from "./lib.mjs";
import { addCursor, Recorder } from "./recorder.mjs";
import { FINISHED, url } from "./scenes.mjs";
import { signIn } from "./session.mjs";

const [directory, ...only] = process.argv.slice(2);
const work = resolve(directory);
const out = resolve(import.meta.dirname, "../../assets/animations");
mkdirSync(work, { recursive: true });
let failed = false;

for (const [name, { path, play, gif }] of Object.entries(FINISHED)) {
  if (only.length && !only.includes(name)) continue;
  const { browser, context, page, problems } = await open();
  await addCursor(context);
  await signIn(page);
  await page.goto(url(path(process.env.RUN)), { waitUntil: "load" });
  await page.waitForTimeout(3500);
  const rec = new Recorder(page, name, { work, out });
  await rec.start();
  try {
    await play(page, rec);
  } catch (error) {
    problems.push(error.message.split("\n")[0]);
  }
  await rec.stop();
  problems.push(...(await check(page)));
  await browser.close();
  if (problems.length) {
    failed = true;
    console.error(`${name}: not written\n  ${problems.join("\n  ")}`);
    continue;
  }
  console.log(JSON.stringify(rec.encode({ gif })));
}
process.exit(failed ? 1 : 0);
