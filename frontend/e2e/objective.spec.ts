import { agent, backend, composer, control, crmNotes, execution, expect, ORIGIN, reaches, signIn, submit, test } from "./support";

test.describe("an objective, from the Command Center to the history", () => {
  test("is planned, worked on, held for a person, approved, reviewed and kept", async ({ page }) => {
    const before = (await crmNotes()).length;
    await signIn(page, "admin");

    // 1. The Command Center, 2. an objective, 3. the backend makes an execution.
    await page.goto("/");
    await expect(page.getByText("All systems operational").first()).toBeVisible();
    const id = await submit(page, "Prepare the follow-up of contact c42");
    expect((await backend("admin", `/runs/${id}`)).body.objective).toBe("Prepare the follow-up of contact c42");

    // 4. The plan, 5. the agents get their tasks, 6. the activity is live.
    await expect(agent(page, "researcher")).toHaveAttribute("data-phase", "working");
    const activity = page.getByRole("list", { name: "Live activity" });
    await expect(activity).toContainText("Summarise what was agreed with contact c42");
    await expect(agent(page, "analyst")).toHaveAttribute("data-phase", /queued|working|held/);

    // 7. A tool needs a person, and nothing ran yet.
    const waiting = page.getByRole("region", { name: "Pending approvals (1)" });
    await expect(waiting).toBeVisible();
    await expect(agent(page, "analyst")).toHaveAttribute("data-phase", "held");
    await expect(page.getByRole("region", { name: "Execution details" })).toContainText("Waiting for a decision");
    expect((await backend("admin", `/runs/${id}`)).body.status).toBe("waiting");
    expect(await crmNotes()).toHaveLength(before);

    // 8. It is looked at in full, 9. and approved.
    await waiting.getByRole("button", { name: "Review and decide" }).click();
    const request = page.getByRole("dialog", { name: "Analyst asks to use crm.add_note" });
    await expect(request).toContainText("Call back on Monday about the renewal");
    await expect(request).toContainText("Prepare the follow-up of contact c42");
    await request.getByRole("button", { name: /^Approve/ }).click();
    await expect(page.getByRole("status").getByText("Approved crm.add_note")).toBeVisible();
    expect((await crmNotes()).slice(before)).toEqual([
      { path: "/contacts/c42/notes", body: { text: "Call back on Monday about the renewal" } },
    ]);

    // 10. The same execution goes on with what the tool answered and ends, 11. with a result the Reviewer read.
    const done = await reaches(id);
    expect(done).toMatchObject({ status: "completed", resumed_from: null, waiting_for: [] });
    expect(done.tasks[1]).toMatchObject({ output: "The note for contact c42 was added.", tool_calls: [{ status: "executed" }] });
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "Read the result" }).click();
    const result = page.getByRole("dialog", { name: "Result" });
    await expect(result).toContainText("The Reviewer accepted this result");
    await page.keyboard.press("Escape");

    // 12. It is in the history, with who decided.
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Executions" }).click();
    await page.getByRole("link", { name: /Prepare the follow-up of contact c42/ }).first().click();
    await expect(page.getByRole("heading", { level: 1, name: "Prepare the follow-up of contact c42" })).toBeVisible();
    await expect(page.getByText("Completed").first()).toBeVisible();
    await page.goto("/governance?tab=audit");
    await expect(page.getByRole("list", { name: "Events" })).toContainText(/crm\.add_note/);
  });

  test("goes on without the tool when a person denies it", async ({ page }) => {
    const before = (await crmNotes()).length;
    await signIn(page, "approver");
    const run = await execution("member", "Follow-up that will be denied", "waiting");
    await page.goto(`/?run=${run.id}`);
    await page.getByRole("button", { name: "Review and decide" }).first().click();
    const request = page.getByRole("dialog", { name: /asks to use crm\.add_note/ });
    await request.getByRole("button", { name: /^Deny/ }).click();
    await request.getByLabel(/Reason/).fill("The contact asked not to be called");
    await request.getByRole("button", { name: /^Deny/ }).click();
    await expect(page.getByRole("status").getByText("Denied crm.add_note")).toBeVisible();
    await page.goto("/governance");
    await page.getByRole("radio", { name: /^Denied/ }).click();
    await expect(page.getByRole("list", { name: "Requests" })).toContainText("crm.add_note");
    const [decided] = (await backend("admin", `/approvals?run_id=${run.id}`)).body;
    expect(decided).toMatchObject({ status: "rejected", reason: "The contact asked not to be called" });
    const done = await reaches(run.id);
    expect(done.status).toBe("completed");
    expect(done.tasks[1]).toMatchObject({ output: "The note for contact c42 was not added.", tool_calls: [{ status: "denied" }] });
    expect(await crmNotes()).toHaveLength(before);
    await page.goto(`/executions/${run.id}?tab=activity`);
    await expect(page.getByRole("list", { name: "Activity" })).toContainText("Denied crm.add_note");
  });

  test("shows its parts and their order as a graph and as a timeline", async ({ page }) => {
    const run = await execution("admin", "Prepare the launch of the booking product");
    await signIn(page, "admin");
    await page.goto(`/orchestration?run=${run.id}`);
    await expect(page.locator(".react-flow__node")).toHaveCount(run.tasks.length + 3);
    await page.locator(".react-flow__node", { hasText: "Estimate the size of the segment" }).click();
    const task = page.getByRole("dialog", { name: "Analyst" });
    await expect(task).toContainText("Map the market");
    await page.keyboard.press("Escape");
    await page.getByRole("radio", { name: "Timeline" }).click();
    await expect(page.getByText("Write the message for the first landing page").first()).toBeVisible();
  });

  test("keeps its place in the three views", async ({ page }) => {
    const run = await execution("admin", "One step to see in every view");
    await signIn(page, "admin");
    await page.goto(`/?run=${run.id}`);
    await composer(page).fill("A draft that must stay");
    // Letters typed in the field are text, not shortcuts.
    await composer(page).blur();
    for (const [key, view] of [["i", "Immersive"], ["f", "Focus"], ["c", "Command"]] as const) {
      await page.keyboard.press("m");
      await page.keyboard.press(key);
      await expect(page.getByRole("radio", { name: view })).toBeChecked();
      await expect(page.getByRole("heading", { level: 1, name: run.objective })).toBeVisible();
    }
    // Escape closes what is open first, and only then the view.
    await page.keyboard.press("m");
    await page.keyboard.press("i");
    await agent(page, "analyst").click();
    await expect(page.getByRole("dialog", { name: "Analyst" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(page.getByRole("radio", { name: "Immersive" })).toBeChecked();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("radio", { name: "Command" })).toBeChecked();
    await expect(composer(page)).toHaveValue("A draft that must stay");
    expect(new URL(page.url()).searchParams.get("run")).toBe(run.id);
  });

  test("can be cancelled while it runs, and resumed", async ({ page }) => {
    await signIn(page, "member");
    await page.goto("/");
    const id = await submit(page, "Something slow to compare");
    await expect(agent(page, "analyst")).toHaveAttribute("data-phase", "working");
    await page.getByRole("region", { name: "Execution details" }).getByRole("button", { name: "Cancel" }).click();
    const question = page.getByRole("alertdialog", { name: "Cancel this execution?" });
    await question.getByRole("button", { name: "Cancel execution" }).click();
    await expect(page.getByRole("status").getByText("Execution cancelled")).toBeVisible();
    expect((await backend("member", `/runs/${id}`)).body.status).toBe("cancelled");

    await page.goto(`/executions/${id}`);
    await page.getByRole("button", { name: "Resume" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Resume" }).click();
    await page.waitForURL((url) => !url.pathname.endsWith(id));
    const next = new URL(page.url()).pathname.split("/").at(-1)!;
    const resumed = (await backend("member", `/runs/${next}`)).body;
    expect(resumed.resumed_from).toBe(id);
    await backend("member", `/runs/${next}/cancel`, { method: "POST" });
  });

  test("that the interface sends twice is one execution", async ({ page }, { repeatEachIndex }) => {
    const objective = `One step sent twice, round ${repeatEachIndex + 1}`;
    await signIn(page, "member");
    await page.goto("/");
    await composer(page).fill(objective);
    await page.getByRole("button", { name: "Execute" }).dblclick();
    await page.waitForURL(/\?run=/);
    const runs = (await backend("member", "/runs?limit=100")).body as { objective: string }[];
    expect(runs.filter((r) => r.objective === objective)).toHaveLength(1);
  });
});

test.describe("decisions", () => {
  test.use({ expected: [/status of (403|409)/] });

  test("made by two people at once count once", async ({ page, browser }) => {
    const before = (await crmNotes()).length;
    const run = await execution("member", "Follow-up decided by two people", "waiting");
    const other = await (await browser.newContext()).newPage();
    for (const [who, role] of [[page, "admin"], [other, "approver"]] as const) {
      await signIn(who, role);
      await who.goto(`${ORIGIN}/?run=${run.id}`);
      await who.getByRole("button", { name: "Review and decide" }).first().click();
    }
    await Promise.all([page, other].map((p) => p.getByRole("dialog").getByRole("button", { name: /^Approve/ }).click()));
    await expect.poll(async () => (await crmNotes()).length).toBe(before + 1);
    // One is told that it was approved. The other, that somebody else was first.
    const told = (p: typeof page) => p.getByRole("status").getByText("Approved crm.add_note").or(p.getByText(/Somebody may have decided it first/));
    for (const p of [page, other]) await expect(told(p)).toBeVisible();
    const refused = await Promise.all([page, other].map((p) => p.getByText(/Somebody may have decided it first/).count()));
    expect(refused.sort()).toEqual([0, 1]);
    expect(await crmNotes()).toHaveLength(before + 1);
    await other.context().close();
  });

  test("are not possible after the time of the request", async ({ page }) => {
    const before = (await crmNotes()).length;
    const run = await execution("member", "Follow-up that nobody answers", "waiting");
    await signIn(page, "admin");
    await page.goto(`/?run=${run.id}`);
    await page.getByRole("button", { name: "Review and decide" }).first().click();
    await control("/approvals/expire");
    const request = page.getByRole("dialog");
    await expect(request).toContainText("Expired");
    await expect(request.getByRole("button", { name: /^Approve/ })).toHaveCount(0);
    const [late] = (await backend("admin", `/approvals?run_id=${run.id}`)).body;
    expect((await backend("admin", `/approvals/${late.id}/approve`, { method: "POST" })).status).toBe(409);
    expect(await crmNotes()).toHaveLength(before);
  });

  test("belong to approvers: the others see the request and cannot decide it, here or past the interface", async ({ page }) => {
    const run = await execution("member", "Follow-up seen by a member", "waiting");
    await signIn(page, "member");
    await page.goto(`/?run=${run.id}`);
    await page.getByRole("button", { name: "See the request" }).first().click();
    const request = page.getByRole("dialog");
    await expect(request).toContainText("Your role cannot decide this");
    await expect(request.getByRole("button", { name: /Approve|Deny/ })).toHaveCount(0);
    const [held] = (await backend("admin", `/approvals?run_id=${run.id}`)).body;
    const answer = await page.evaluate(
      async (id) => (await fetch(`/api/backend/approvals/${id}/approve`, { method: "POST", headers: { "X-StartIN-Request": "1" } })).status,
      held.id,
    );
    expect(answer).toBe(403);
    expect((await backend("admin", `/approvals/${held.id}`)).body.status).toBe("pending");
  });
});
