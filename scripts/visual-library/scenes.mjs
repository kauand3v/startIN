// The demonstrations. Each one uses the interface the way a person does, on
// the real backend. Scenes 01 to 04 follow one execution from four screens.
import { BASE_URL, useCores } from "./lib.mjs";

export const OBJECTIVE =
  "Researcher: find the Porto opening risks in our documents. Analyst: check which stock the Porto store is missing. " +
  "Then creative: publish one short announcement about both to the store teams.";

/** Waits until the backend says that the execution has ended. */
async function over(page, run) {
  for (;;) {
    const status = await page.evaluate(async (id) => (await (await fetch(`/api/backend/runs/${id}`)).json()).status, run);
    if (["completed", "failed", "cancelled"].includes(status)) {
      useCores();
      return status;
    }
    await page.waitForTimeout(1500);
  }
}

export const LIVE = {
  "01-objective-submission": {
    gif: true,
    async play(page, rec) {
      await rec.click(page.getByLabel("Objective"));
      await page.keyboard.type(OBJECTIVE, { delay: 22 });
      await page.waitForTimeout(500);
      await rec.click(page.getByRole("button", { name: "Execute" }));
      await page.locator('[data-agent="planner"][data-phase="working"]').waitFor();
      await page.waitForTimeout(2500);
      await rec.still();
      await page.waitForTimeout(1500);
      return new URL(page.url()).searchParams.get("run");
    },
  },
  "02-agent-orchestration": {
    path: (run) => `/orchestration?run=${run}`,
    async play(page, rec, run) {
      await page.waitForTimeout(1500);
      await rec.wait(16, () => over(page, run));
      await page.waitForTimeout(2000);
      await rec.still();
      await page.waitForTimeout(1000);
    },
  },
  "03-agent-task-delegation": {
    path: (run) => `/?run=${run}`,
    async play(page, rec, run) {
      await page.waitForTimeout(1200);
      const handoff = page.locator('[data-handoff][data-active="true"]').first();
      const shot = handoff.waitFor({ state: "attached", timeout: 600_000 }).then(() => page.waitForTimeout(3000)).then(() => rec.still());
      await rec.wait(18, () => over(page, run));
      await shot;
      await page.waitForTimeout(2500);
    },
  },
  "04-execution-monitoring": {
    path: (run) => `/executions/${run}?tab=activity`,
    async play(page, rec, run) {
      await page.waitForTimeout(1500);
      await rec.wait(14, () => over(page, run));
      await page.waitForTimeout(1500);
      await rec.click(page.getByRole("tab", { name: "Timeline" }));
      await page.waitForTimeout(2200);
      await rec.still();
      await rec.click(page.getByRole("tab", { name: "Result" }));
      await page.waitForTimeout(2500);
    },
  },
};

/** Scenes that need no execution in progress. `run` is the finished one of scenes 01 to 04. */
export const FINISHED = {
  "05-human-approval": {
    gif: true,
    path: () => "/",
    async play(page, rec) {
      await page.waitForTimeout(700);
      const card = page.getByRole("article").filter({ hasText: "Soft Opening" });
      await rec.click(card.getByRole("button", { name: "Review and decide" }));
      const dialog = page.getByRole("dialog");
      await dialog.getByText("What the tool will receive").waitFor();
      await page.waitForTimeout(2600);
      await rec.still();
      await rec.click(dialog.getByRole("button", { name: "Approve and run" }));
      await page.getByText("It has run.").waitFor();
      await page.waitForTimeout(2600);
    },
  },
  "06-governance-workflow": {
    path: () => "/governance",
    async play(page, rec) {
      await page.waitForTimeout(1000);
      await rec.click(page.getByRole("tabpanel").getByRole("button", { name: /asked by/ }).first());
      const dialog = page.getByRole("dialog");
      await page.waitForTimeout(2200);
      await rec.click(dialog.getByRole("button", { name: "Deny" }));
      await dialog.getByRole("button", { name: "Deny" }).scrollIntoViewIfNeeded();
      await page.keyboard.type("The message is cut off. Please ask again with the full text.", { delay: 35 });
      await page.waitForTimeout(400);
      await rec.click(dialog.getByRole("button", { name: "Deny" }));
      await dialog.waitFor({ state: "detached" });
      await page.waitForTimeout(1300);
      await rec.click(page.getByRole("tab", { name: "Permissions" }));
      await page.waitForTimeout(2600);
      await rec.click(page.getByRole("tab", { name: "Audit log" }));
      await page.waitForTimeout(2600);
      await rec.still();
      await page.waitForTimeout(600);
    },
  },
  "07-knowledge-retrieval": {
    gif: true,
    path: () => "/knowledge?tab=search",
    async play(page, rec) {
      await page.waitForTimeout(500);
      await rec.click(page.getByRole("searchbox"));
      await page.keyboard.type("What could delay the Porto opening?", { delay: 45 });
      await rec.click(page.getByRole("button", { name: "Search", exact: true }));
      await page.getByRole("list", { name: "Passages" }).waitFor();
      await page.waitForTimeout(2500);
      await rec.still();
      await page.waitForTimeout(1500);
    },
  },
  "08-agent-inspection": {
    gif: true,
    path: (run) => `/?run=${run}`,
    async play(page, rec) {
      await page.waitForTimeout(700);
      await rec.click(page.locator('[data-agent="researcher"]'));
      await page.getByRole("dialog").waitFor();
      await page.waitForTimeout(3000);
      await rec.still();
      await rec.click(page.getByRole("dialog").getByRole("link", { name: "Profile and history" }));
      await page.waitForURL(/\/agents\/researcher/);
      await page.waitForTimeout(3000);
    },
  },
  "09-focus-mode": {
    gif: true,
    path: (run) => `/?run=${run}`,
    async play(page, rec) {
      await page.waitForTimeout(900);
      await rec.click(page.getByRole("radio", { name: /Focus/ }).or(page.getByRole("button", { name: /^Focus/ })).first());
      await page.waitForTimeout(2600);
      await rec.still();
      await page.mouse.move(720, 620, { steps: 10 });
      for (let i = 0; i < 24; i++) { await page.mouse.wheel(0, 24); await page.waitForTimeout(45); }
      await page.waitForTimeout(2200);
    },
  },
  "10-immersive-mode": {
    gif: true,
    path: (run) => `/?run=${run}`,
    async play(page, rec) {
      await page.waitForTimeout(900);
      await rec.click(page.getByRole("radio", { name: /Immersive/ }).or(page.getByRole("button", { name: /^Immersive/ })).first());
      // Without a graphics card the new 3D scene takes seconds to be drawn.
      await rec.wait(1, () => page.waitForTimeout(400).then(() => page.screenshot()));
      await page.waitForTimeout(2600);
      await rec.still();
      await rec.click(page.locator('[data-agent="creative"]'));
      await page.waitForTimeout(2600);
      await page.keyboard.press("Escape");
      await page.waitForTimeout(1500);
    },
  },
};

export const url = (path) => BASE_URL + path;
