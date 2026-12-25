// The screens of the library. RUN is a finished execution of the demo
// workspace, used where a screen shows one execution.
const RUN = process.env.RUN ?? "";
const text = (value) => (page) => page.getByText(value).first().waitFor();

export const SCREENS = [
  { name: "01-command-center", path: "/", ready: (page) => page.locator('[data-agent="planner"]').waitFor() },
  { name: "02-orchestration", path: `/orchestration?run=${RUN}`, ready: (page) => page.locator(".react-flow__node").first().waitFor() },
  { name: "03-agents", path: "/agents", ready: text("Researcher") },
  { name: "04-executions", path: "/executions", ready: text("Completed") },
  { name: "05-governance", path: "/governance?tab=audit", ready: (page) => page.getByRole("tabpanel").getByRole("listitem").or(page.getByRole("row")).first().waitFor() },
  {
    name: "06-approvals",
    path: "/governance",
    ready: (page) => page.getByRole("button", { name: /asked by/ }).first().waitFor(),
    prepare: async (page) => {
      await page.getByRole("button", { name: /asked by/ }).filter({ hasText: "Soft Opening" }).first().click();
      await page.getByText("What the tool will receive").waitFor();
    },
  },
  {
    name: "07-knowledge",
    path: "/knowledge?tab=search",
    ready: (page) => page.getByRole("searchbox").waitFor(),
    prepare: async (page) => {
      await page.getByRole("searchbox").fill("What could delay the Porto opening?");
      await page.keyboard.press("Enter");
      await page.getByRole("list", { name: "Passages" }).waitFor();
    },
  },
  { name: "08-memory", path: "/knowledge?tab=memory", ready: (page) => page.getByRole("list", { name: "Conversations" }).waitFor() },
  { name: "09-providers", path: "/integrations", ready: text("Model providers") },
  { name: "10-system-health", path: "/system", ready: text("Document index") },
].map((screen) => ({ ...screen, signedIn: true }));
