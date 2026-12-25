import { backend, control, crmNotes, execution, expect, expectAccessible, ORIGIN, reaches, signIn, stack, stored, test } from "./support";

const NOTE = "Call back on Monday about the renewal";

test.describe("an action whose answer is lost", () => {
  test.afterEach(() => control("/crm/ok"));

  test("is in doubt until a person who looked says that it happened, and is never sent again", async ({ page }) => {
    const before = (await crmNotes()).length;
    const run = await execution("member", "Follow-up with a lost answer", "waiting");
    await control("/crm/lost");
    await signIn(page, "approver");
    await page.goto(`/?run=${run.id}`);
    await page.getByRole("button", { name: "Review and decide" }).first().click();
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("button", { name: /^Approve/ }).click();
    // Neither done nor failed: the same dialog asks what became of it.
    await expect(dialog.getByRole("alert")).toContainText("nobody can tell whether it acted");
    await expect(page.getByRole("status").getByText(/Approved crm\.add_note|failed/)).toHaveCount(0);
    await expectAccessible(page);
    expect(await crmNotes()).toHaveLength(before + 1);
    expect(await reaches(run.id, "waiting")).toMatchObject({ waiting_for: [{ reason: "review" }] });

    await dialog.getByLabel(/How you know/).fill("It is on the contact");
    await dialog.getByRole("button", { name: "It happened" }).click();
    await expect(page.getByRole("status").getByText("Recorded that crm.add_note happened")).toBeVisible();
    const done = await reaches(run.id);
    expect(done).toMatchObject({ status: "completed", tasks: [{}, { output: "The note for contact c42 was added." }] });
    expect(await crmNotes()).toHaveLength(before + 1);
    const [event] = (await backend("admin", "/audit?action=operation.resolved&limit=1")).body;
    expect(event).toMatchObject({ outcome: "success", target_id: done.tasks[1].tool_calls[0].operation_id });
  });

  test("is found again later, where people look for what needs them, and can have done nothing", async ({ page }) => {
    const run = await execution("member", "Follow-up to check later", "waiting");
    await control("/crm/lost");
    expect((await backend("approver", `/approvals/${run.waiting_for[0].approval_id}/approve`, { method: "POST" })).body.outcome_unknown).toBe(true);

    // A member sees it and cannot settle it, here or past the interface.
    await signIn(page, "member");
    await page.goto(`/executions/${run.id}`);
    await page.getByRole("article", { name: "crm.add_note, needs checking" }).getByRole("button", { name: "See the action" }).click();
    await expect(page.getByRole("dialog")).toContainText("Your role cannot settle this");
    expect((await backend("member", `/operations/${run.waiting_for[0].operation_id}/resolve`, { method: "POST", body: '{"outcome":"done"}' })).status).toBe(403);

    await signIn(page, "admin");
    await page.goto("/governance");
    await page.getByRole("region", { name: "Needs checking" }).getByRole("button", { name: "Say what happened" }).click();
    const dialog = page.getByRole("dialog", { name: "Did crm.add_note happen?" });
    await expect(dialog).toContainText(NOTE);
    await expectAccessible(page);
    await dialog.getByRole("button", { name: "It did not happen" }).click();
    await expect(page.getByRole("status").getByText("Recorded that crm.add_note did not happen")).toBeVisible();
    await expect(page.getByRole("region", { name: "Needs checking" })).toHaveCount(0);
    expect(await reaches(run.id)).toMatchObject({ status: "completed", tasks: [{}, { output: "The note for contact c42 was not added." }] });
  });
});

test.describe("an agent that is suspended", () => {
  test.use({ expected: [/status of 409/] });
  test.afterEach(() => backend("admin", "/agents/analyst/reinstate", { method: "POST" }));

  test("does nothing more, not even what was approved, until it is reinstated", async ({ page }) => {
    const before = (await crmNotes()).length;
    const held = await execution("member", "Follow-up of an agent that is suspended", "waiting");
    await signIn(page, "admin");
    await page.goto("/agents/analyst");
    await page.getByRole("button", { name: "Suspend", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "Suspend Analyst?" });
    await dialog.getByLabel("Reason").fill("Wrong answers");
    await dialog.getByRole("button", { name: "Suspend", exact: true }).click();
    await expect(page.getByText("Suspended by you: Wrong answers")).toBeVisible();
    await page.goto("/agents");
    await expect(page.getByRole("main").getByRole("link", { name: /Analyst/ })).toContainText("Suspended");

    // What it had asked for before is refused when somebody approves it.
    await page.goto(`/?run=${held.id}`);
    await page.getByRole("button", { name: "Review and decide" }).first().click();
    await page.getByRole("dialog").getByRole("button", { name: /^Approve/ }).click();
    await expect(page.getByText("crm.add_note was approved, but failed")).toBeVisible();
    await expect(page.getByText(/agent 'analyst' is suspended/i).first()).toBeVisible();
    expect(await reaches(held.id)).toMatchObject({ status: "failed" });
    expect(await crmNotes()).toHaveLength(before);
    // And it gets no new work.
    const given = await backend("member", "/runs", { method: "POST", body: JSON.stringify({ objective: "One step for the analyst", agent: "analyst" }) });
    if (given.status === 202) expect((await reaches(given.body.id)).status).toBe("failed");
    else expect(given.status).toBeGreaterThanOrEqual(400);

    await page.goto("/agents/analyst");
    await page.getByRole("button", { name: "Reinstate", exact: true }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Reinstate", exact: true }).click();
    await expect(page.getByRole("status").getByText("Analyst was reinstated")).toBeVisible();
    expect((await execution("member", "One step for the analyst again")).status).toBe("completed");
    expect(await crmNotes()).toHaveLength(before);
  });
});

test.describe("a backend that crashes", () => {
  test.use({ expected: [/status of 50[234]/] });
  test.afterEach(async () => {
    await control("/backend/start");
    await control("/outage/on");
  });

  test("keeps the execution that waits, and the decision made afterwards counts once", async ({ page }) => {
    const before = (await crmNotes()).length;
    const run = await execution("member", "Follow-up across a crash", "waiting");
    await control("/backend/kill");
    await control("/backend/start");
    await signIn(page, "approver");
    await page.goto(`/?run=${run.id}`);
    await page.getByRole("button", { name: "Review and decide" }).first().click();
    await page.getByRole("dialog").getByRole("button", { name: /^Approve/ }).click();
    await expect(page.getByRole("status").getByText("Approved crm.add_note")).toBeVisible();
    expect(await reaches(run.id)).toMatchObject({ status: "completed", tasks: [{}, { output: "The note for contact c42 was added." }] });
    expect(await crmNotes()).toHaveLength(before + 1);
  });

  test("in the middle of a task leaves an execution that can be resumed", async ({ page }) => {
    const started = (await backend("member", "/runs", { method: "POST", body: '{"objective":"Something slow, cut short"}' })).body;
    await expect.poll(async () => (await backend("member", `/runs/${started.id}`)).body.tasks?.[1]?.status, { timeout: 20_000 }).toBe("running");
    await control("/backend/kill");
    await control("/backend/start");
    await signIn(page, "member");
    await page.goto(`/executions/${started.id}`);
    await expect(page.getByText("Failed").first()).toBeVisible();
    await page.getByRole("button", { name: "Resume" }).click();
    await expect(page.getByRole("alertdialog")).toContainText("1 finished task is kept");
    await page.getByRole("alertdialog").getByRole("button", { name: "Resume" }).click();
    await page.waitForURL((url) => !url.pathname.endsWith(started.id));
    const next = (await backend("member", `/runs/${new URL(page.url()).pathname.split("/").at(-1)}`)).body;
    expect(next).toMatchObject({ resumed_from: started.id, tasks: [{ status: "succeeded", reused: true }, {}] });
    await backend("member", `/runs/${next.id}/cancel`, { method: "POST" });
    // Once: the first one names the one that took over, and offers no second.
    await page.goto(`/executions/${started.id}?tab=record`);
    await expect(page.getByRole("link", { name: "The execution after it" })).toHaveAttribute("href", `/executions/${next.id}`);
    await expect(page.getByRole("button", { name: "Resume" })).toHaveCount(0);
  });

  test("or a failed execution goes on without doing again what was done", async ({ page }) => {
    const before = (await crmNotes()).length;
    const run = await execution("member", "Follow-up, and then an outage", "waiting");
    await backend("approver", `/approvals/${run.waiting_for[0].approval_id}/approve`, { method: "POST" });
    expect((await reaches(run.id)).status).toBe("failed");
    expect(await crmNotes()).toHaveLength(before + 1);
    await control("/outage/over");
    await signIn(page, "member");
    await page.goto(`/executions/${run.id}`);
    await page.getByRole("button", { name: "Resume" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Resume" }).click();
    await page.waitForURL((url) => !url.pathname.endsWith(run.id));
    await expect(page.getByText("Completed").first()).toBeVisible({ timeout: 20_000 });
    expect(await crmNotes()).toHaveLength(before + 1);
  });
});

test("a credential that an agent puts in a tool call is kept nowhere, and the call is not made", async ({ page }) => {
  const { leaked } = stack();
  const before = (await crmNotes()).length;
  const run = await execution("member", "Follow-up with a leaked key", "waiting");
  // The execution waits with its progress on the disk, and what the Guardian blocked is not in it.
  expect(run.tasks[1].tool_calls).toEqual(
    expect.arrayContaining([expect.objectContaining({ status: "denied", arguments_withheld: true }), expect.objectContaining({ status: "pending_approval" })]),
  );
  expect(stored()).toContain(NOTE);
  expect(stored()).not.toContain(leaked);
  await signIn(page, "approver");
  await page.goto(`/executions/${run.id}?tab=tasks&task=note`);
  const task = page.getByRole("dialog", { name: "Analyst" });
  await task.getByText("Refused").click();
  await expect(task).toContainText("Not recorded: the Guardian blocked these values.");
  await backend("approver", `/approvals/${run.waiting_for[0].approval_id}/approve`, { method: "POST" });
  expect((await reaches(run.id)).status).toBe("completed");
  expect((await crmNotes()).slice(before)).toEqual([{ path: "/contacts/c42/notes", body: { text: NOTE } }]);
  expect(stored()).not.toContain(leaked);
  const everything = await page.request.get(`${ORIGIN}/api/backend/runs/${run.id}`);
  expect(await everything.text()).not.toContain(leaked);
});

test("the same request with the same key is one execution, and another request with it is refused", async ({ page }) => {
  await signIn(page, "member");
  const key = `e2e-${Date.now()}`;
  const send = (objective: string) =>
    page.request.post("/api/backend/runs", { data: { objective }, headers: { "X-StartIN-Request": "1", Origin: ORIGIN, "Idempotency-Key": key } });
  const first = await send("One step asked for with a key");
  const again = await send("One step asked for with a key");
  expect([first.status(), again.status()]).toEqual([202, 202]);
  expect((await again.json()).id).toBe((await first.json()).id);
  expect((await send("One step that is another one")).status()).toBe(422);
});

test.describe("another workspace", () => {
  test.use({ expected: [/status of 404/] });

  test("finds nothing of this one, and can decide nothing in it", async ({ page }) => {
    const run = await execution("member", "Follow-up of this company only", "waiting");
    const [{ approval_id, operation_id }] = run.waiting_for;
    await signIn(page, "empty");
    await page.goto(`/executions/${run.id}`);
    await expect(page.getByText("There is no such execution")).toBeVisible();
    const ask = (method: string, path: string, data?: object) =>
      page.request.fetch(`/api/backend/${path}`, { method, data, headers: { "X-StartIN-Request": "1", Origin: ORIGIN } }).then((r) => r.status());
    expect(await ask("GET", `runs/${run.id}`)).toBe(404);
    expect(await ask("GET", `runs/${run.id}/trace`)).toBe(404);
    expect(await ask("POST", `runs/${run.id}/cancel`)).toBe(404);
    expect(await ask("GET", `approvals/${approval_id}`)).toBe(404);
    expect(await ask("POST", `approvals/${approval_id}/approve`)).toBe(404);
    expect(await ask("POST", `operations/${operation_id}/resolve`, { outcome: "done" })).toBe(404);
    expect(await (await page.request.get("/api/backend/operations")).json()).toEqual([]);
    expect((await backend("admin", `/approvals/${approval_id}`)).body.status).toBe("pending");
    await backend("member", `/runs/${run.id}/cancel`, { method: "POST" });
  });
});
