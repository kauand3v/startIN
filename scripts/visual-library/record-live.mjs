// Records scenes 01 to 04 from one real execution.
//   STARTIN_API_KEY=... [RECORDER_CORES=3] node record-live.mjs <work directory>
// RECORDER_CORES leaves the other cores to a model on the same computer while
// the agents work.
import { mkdirSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { check, open, useCores } from "./lib.mjs";
import { addCursor, Recorder } from "./recorder.mjs";
import { LIVE, url } from "./scenes.mjs";
import { signIn } from "./session.mjs";

const work = resolve(process.argv[2]);
const out = resolve(import.meta.dirname, "../../assets/animations");
mkdirSync(work, { recursive: true });
const problems = [];

async function prepare(name, run) {
  const session = await open();
  await addCursor(session.context);
  await signIn(session.page);
  if (LIVE[name].path) await session.page.goto(url(LIVE[name].path(run)), { waitUntil: "load" });
  await session.page.waitForTimeout(3500);
  return { ...session, rec: new Recorder(session.page, name, { work, out }) };
}

async function record({ browser, page, problems: found, rec }, run) {
  await rec.start();
  const result = await LIVE[rec.name].play(page, rec, run);
  await rec.stop();
  problems.push(...[...found, ...(await check(page))].map((p) => `${rec.name}: ${p}`));
  await browser.close();
  return { rec, result };
}

const first = await record(await prepare("01-objective-submission"));
const run = first.result;
console.log("execution", run);
const scenes = await Promise.all(Object.keys(LIVE).slice(1).map((name) => prepare(name, run)));
if (process.env.RECORDER_CORES) useCores(process.env.RECORDER_CORES);
const rest = await Promise.all(scenes.map((scene) => record(scene, run)));
const info = [first, ...rest].map(({ rec }) => rec.encode({ gif: LIVE[rec.name].gif }));
writeFileSync(join(work, "live.json"), JSON.stringify({ run, info, problems }, null, 2));
console.log(JSON.stringify({ info, problems }, null, 2));
process.exit(problems.length ? 1 : 0);
