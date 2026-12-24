// Records the real page through the browser's own screencast, then encodes it.
// Waiting for a model can take minutes, so a scene can mark that stretch with
// `wait()`: it is played faster, never removed or replaced. The speed used is
// written to info.json and must be stated in docs/demonstrations.md.
import { execFileSync } from "node:child_process";
import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { VIEWPORT } from "./lib.mjs";

const CURSOR = `(() => {
  const dot = document.createElement("div");
  dot.style.cssText = "position:fixed;z-index:2147483647;width:22px;height:22px;margin:-11px 0 0 -11px;border-radius:50%;border:2px solid #fff;box-shadow:0 0 0 1px #0008;background:#ffffff38;pointer-events:none;left:-50px;top:-50px;transition:transform .15s";
  const mount = () => document.body ? document.body.append(dot) : requestAnimationFrame(mount);
  mount();
  addEventListener("mousemove", (e) => { dot.style.left = e.clientX + "px"; dot.style.top = e.clientY + "px"; }, true);
  addEventListener("mousedown", () => { dot.style.transform = "scale(.65)"; }, true);
  addEventListener("mouseup", () => { dot.style.transform = ""; }, true);
})()`;

export async function addCursor(context) {
  await context.addInitScript(CURSOR);
}

export class Recorder {
  constructor(page, name, { work, out }) {
    Object.assign(this, { page, name, out, dir: join(work, name), frames: [], waits: [] });
  }

  async start() {
    rmSync(this.dir, { recursive: true, force: true });
    mkdirSync(this.dir, { recursive: true });
    this.cdp = await this.page.context().newCDPSession(this.page);
    this.cdp.on("Page.screencastFrame", ({ data, metadata, sessionId }) => {
      const file = `${String(this.frames.length).padStart(6, "0")}.jpg`;
      writeFileSync(join(this.dir, file), Buffer.from(data, "base64"));
      this.frames.push({ file, at: metadata.timestamp });
      this.cdp.send("Page.screencastFrameAck", { sessionId }).catch(() => {});
    });
    await this.cdp.send("Page.startScreencast", {
      format: "jpeg", quality: 95, maxWidth: VIEWPORT.width * 2, maxHeight: VIEWPORT.height * 2,
    });
  }

  /** Move to an element in a straight, short path and click it. */
  async click(locator, { pause = 350 } = {}) {
    await locator.scrollIntoViewIfNeeded();
    const box = await locator.boundingBox();
    await this.page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, { steps: 18 });
    await this.page.waitForTimeout(pause);
    await this.page.mouse.down();
    await this.page.waitForTimeout(90);
    await this.page.mouse.up();
  }

  /** Run `work` and play the time it took in about `seconds`. */
  async wait(seconds, work) {
    const from = Date.now() / 1000;
    const result = await work();
    this.waits.push({ from, to: Date.now() / 1000, seconds });
    return result;
  }

  async stop({ fps = 30, width = 1440, gif = false } = {}) {
    const end = Date.now() / 1000;
    await this.cdp.send("Page.stopScreencast");
    const speed = (at) => {
      const w = this.waits.find((x) => at >= x.from && at < x.to);
      return w ? Math.max(1, (w.to - w.from) / w.seconds) : 1;
    };
    let list = "ffconcat version 1.0\n";
    this.frames.forEach((frame, i) => {
      // Long still stretches are cut at the borders of a wait, so that the
      // speed change starts and ends where it should.
      const stop = this.frames[i + 1]?.at ?? end;
      const cuts = [frame.at, ...this.waits.flatMap((w) => [w.from, w.to]).filter((t) => t > frame.at && t < stop).sort((a, b) => a - b), stop];
      let time = 0;
      for (let k = 1; k < cuts.length; k++) time += (cuts[k] - cuts[k - 1]) / speed(cuts[k - 1] + 1e-4);
      list += `file ${frame.file}\nduration ${time.toFixed(4)}\n`;
    });
    list += `file ${this.frames.at(-1).file}\n`;
    writeFileSync(join(this.dir, "frames.ffconcat"), list);
    mkdirSync(this.out, { recursive: true });
    const target = (ext) => join(this.out, `${this.name}.${ext}`);
    const input = ["-hide_banner", "-loglevel", "error", "-y", "-safe", "0", "-i", join(this.dir, "frames.ffconcat")];
    const scale = `fps=${fps},scale=${width}:-2:flags=lanczos`;
    execFileSync("ffmpeg", [...input, "-vf", `${scale},format=yuv420p`, "-c:v", "libx264", "-preset", "slow", "-crf", "22", "-movflags", "+faststart", "-an", target("mp4")]);
    execFileSync("ffmpeg", [...input, "-vf", `${scale},format=yuv420p`, "-c:v", "libvpx-vp9", "-crf", "34", "-b:v", "0", "-row-mt", "1", "-cpu-used", "3", "-an", target("webm")]);
    if (gif) {
      execFileSync("ffmpeg", [...input, "-vf", `fps=12,scale=960:-2:flags=lanczos,split[a][b];[a]palettegen=stats_mode=diff:max_colors=160[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle`, target("gif")]);
    }
    const info = {
      name: this.name, frames: this.frames.length, recorded_seconds: +(end - this.frames[0].at).toFixed(1),
      faster_stretches: this.waits.map((w) => ({ real_seconds: +(w.to - w.from).toFixed(1), shown_seconds: Math.min(w.seconds, +(w.to - w.from).toFixed(1)) })),
    };
    writeFileSync(join(this.dir, "info.json"), JSON.stringify(info, null, 2));
    return info;
  }
}
