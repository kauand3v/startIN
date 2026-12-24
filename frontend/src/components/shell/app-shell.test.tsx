import type { QueryClient } from "@tanstack/react-query";
import { act, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { approval, summary, workspace } from "@/test/fixtures";
import { goTo, router } from "@/test/navigation";
import { problem, server, show } from "@/test/render";
import { useToasts } from "@/stores/toasts";
import { useUi } from "@/stores/ui";
import { AppShell } from "./app-shell";
import { DESTINATIONS } from "./navigation";

const wide = () => vi.stubGlobal("matchMedia", (media: string) => ({ matches: media.includes("min-width"), media, addEventListener: () => {}, removeEventListener: () => {} }));
const shell = (options?: Parameters<typeof server>[0]) => {
  wide();
  const backend = server(options);
  return { backend, ...show(<AppShell>content</AppShell>) };
};
const nav = () => screen.getByRole("navigation", { name: "Main" });

describe("the navigation", () => {
  it("lists the ten places and marks the one that is open", async () => {
    goTo("/executions/run-1");
    shell();
    const links = within(nav()).getAllByRole("link");
    expect(links.map((l) => l.textContent)).toEqual([
      "Overview", "Workspace", "Executions", "Agents", "Orchestration", "Knowledge", "Governance", "Integrations", "System", "Settings",
    ]);
    expect(links.filter((l) => l.getAttribute("aria-current") === "page").map((l) => l.textContent)).toEqual(["Executions"]);
  });

  it("collapses to icons that keep their names, and expands again", async () => {
    const { user } = shell();
    await user.click(screen.getByRole("button", { name: "Collapse the navigation" }));
    expect(within(within(nav()).getByRole("link", { name: "Agents" })).getByText("Agents")).toHaveClass("sr-only");
    expect(JSON.parse(localStorage.getItem("startin-preferences")!).state.sidebarCollapsed).toBe(true);
    await user.click(screen.getByRole("button", { name: "Expand the navigation" }));
    expect(within(within(nav()).getByRole("link", { name: "Agents" })).getByText("Agents")).not.toHaveClass("sr-only");
  });

  it("says how many approvals wait", async () => {
    shell({ approvals: [approval(), approval({ id: "ap-2" }), approval({ id: "ap-3", status: "executed" })] });
    expect(await within(nav()).findByRole("link", { name: "Governance, 2 waiting" })).toBeVisible();
  });

  it("lets the keyboard skip it", () => {
    shell();
    expect(screen.getByRole("link", { name: "Skip to the content" })).toHaveAttribute("href", "#main");
    expect(screen.getByRole("main")).toHaveAttribute("id", "main");
  });

  it("opens as a panel on small screens, and closes after a choice", async () => {
    server();
    const { user } = show(<AppShell>content</AppShell>);
    await user.click(screen.getByRole("button", { name: "Open the navigation" }));
    const panel = await screen.findByRole("dialog", { name: "Navigation" });
    await user.click(within(panel).getByRole("link", { name: "Agents" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });
});

describe("the keyboard", () => {
  it.each(DESTINATIONS.map((d) => [d.key, d.href]))("g and %s opens %s", async (key, href) => {
    const { user } = shell();
    await user.keyboard(`g${key}`);
    expect(router.push).toHaveBeenCalledWith(href);
  });

  it("has no key twice", () => {
    expect(new Set(DESTINATIONS.map((d) => d.key)).size).toBe(DESTINATIONS.length);
  });

  it("changes the mode, and keeps the execution in the address", async () => {
    goTo("/?run=run-1");
    const { user } = shell();
    await user.keyboard("mf");
    expect(useUi.getState().mode).toBe("focus");
    expect(router.push).toHaveBeenCalledWith("/?run=run-1");
  });

  it("leaves a view with Escape, unless Escape closed something", async () => {
    const { user } = shell();
    act(() => useUi.getState().setMode("immersive"));
    const dialog = (event: KeyboardEvent) => event.preventDefault();
    document.addEventListener("keydown", dialog, { capture: true, once: true });
    await user.keyboard("{Escape}");
    expect(useUi.getState().mode).toBe("immersive");
    await user.keyboard("{Escape}");
    expect(useUi.getState().mode).toBe("command");
  });

  it("leaves letters alone while somebody is writing", async () => {
    wide();
    server();
    const { user } = show(<AppShell><textarea aria-label="Notes" /></AppShell>);
    await user.type(screen.getByLabelText("Notes"), "gamma");
    expect(screen.getByLabelText("Notes")).toHaveValue("gamma");
    expect(router.push).not.toHaveBeenCalled();
  });
});

describe("the command palette", () => {
  it("opens with Ctrl K, finds an execution, and opens it", async () => {
    const { user } = shell({ runs: [summary({ id: "run-9", objective: "Réviser le contrat" }), summary()] });
    await user.keyboard("{Control>}k{/Control}");
    const box = await screen.findByRole("combobox", { name: "Search and commands" });
    expect(box).toHaveFocus();
    await user.type(box, "reviser");
    await waitFor(() => expect(screen.getAllByRole("option")).toHaveLength(1));
    await user.keyboard("{Enter}");
    expect(router.push.mock.calls.flat().join()).toContain("run-9");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("moves with the arrows, around both ends, and says when nothing matches", async () => {
    const { user } = shell();
    await user.keyboard("{Control>}k{/Control}");
    const chosen = () => screen.getAllByRole("option").findIndex((o) => o.getAttribute("aria-selected") === "true");
    await screen.findByRole("combobox");
    expect(chosen()).toBe(0);
    await user.keyboard("{ArrowDown}");
    expect(chosen()).toBe(1);
    await user.keyboard("{ArrowUp}{ArrowUp}");
    expect(chosen()).toBe(screen.getAllByRole("option").length - 1);
    await user.type(screen.getByRole("combobox"), "zzz");
    expect(screen.getByText(/Nothing matches/)).toBeVisible();
  });
});

describe("when something happens elsewhere", () => {
  /** Answers reach the page a moment after they reach the cache. */
  const drawn = () => act(() => new Promise((done) => setTimeout(done, 30)));
  const again = async (client: QueryClient) => {
    await act(() => client.refetchQueries({ queryKey: ["runs"] }));
    await drawn();
  };
  const loaded = async (client: QueryClient) => {
    await waitFor(() => expect(client.getQueryData(["runs"])).toBeDefined());
    await drawn();
  };

  it("says that the backend stopped answering, instead of looking quiet", async () => {
    const { backend, client } = shell();
    await waitFor(() => expect(backend.to("GET /api/backend/workspace")).not.toEqual([]));
    expect(screen.queryByRole("alert")).toBeNull();
    backend.set("GET /api/backend/workspace", problem(502, "The startIN backend cannot be reached.", "backend_unreachable"));
    await act(() => client.refetchQueries({ queryKey: ["workspace"] }));
    expect(await screen.findByRole("alert")).toHaveTextContent("cannot be reached. What you see may be out of date");
  });

  it("announces an execution that ended, once, with a link, and not the ones that were over already", async () => {
    goTo("/agents");
    const { backend, client } = shell({ runs: [summary({ id: "a", status: "running", finished_at: null }), summary({ id: "b" })] });
    await loaded(client);
    expect(useToasts.getState().toasts).toEqual([]);
    backend.set("GET /api/backend/runs", [summary({ id: "a", status: "completed" }), summary({ id: "b" })]);
    await again(client);
    await again(client);
    expect(useToasts.getState().toasts).toEqual([expect.objectContaining({ title: "An execution is complete", href: "/executions/a" })]);
  });

  it("does not announce the execution that is on screen", async () => {
    goTo("/?run=a");
    const { backend, client } = shell({ runs: [summary({ id: "a", status: "running", finished_at: null })] });
    await loaded(client);
    backend.set("GET /api/backend/runs", [summary({ id: "a", status: "failed" })]);
    await again(client);
    expect(useToasts.getState().toasts).toEqual([]);
  });
});

describe("the state of the system, at the top", () => {
  it("is good only when every check is", async () => {
    shell();
    expect(await screen.findByText("All systems operational")).toBeInTheDocument();
  });
  it("names what is broken", async () => {
    shell({ routes: { "GET /api/ready": { status: "degraded", checks: { database: "ok", vector_store: "error" } } } });
    expect(await screen.findByText("Some systems degraded")).toBeInTheDocument();
  });
  it("does not call the system fine while a model is failing", async () => {
    const providers = [{ name: "ollama", configured: true, models: [{ ref: "ollama/small", used_by: ["default"], circuit: "open", last_call: "failed" }] }];
    shell({ workspace: workspace({ providers }) });
    expect(await screen.findByText("A model is failing")).toBeInTheDocument();
  });
});
