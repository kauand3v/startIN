import { screen, waitFor } from "@testing-library/react";
import { expect, it } from "vitest";
import { router } from "@/test/navigation";
import { problem, server, show } from "@/test/render";
import { useComposer } from "@/stores/composer";
import { useUi } from "@/stores/ui";
import { Settings } from "./settings";

it("changes the interface at once, and puts it back", async () => {
  server();
  const { user } = show(<Settings />);
  const reset = screen.getByRole("button", { name: "Reset" });
  expect(reset).toBeDisabled();
  await user.click(screen.getByRole("radio", { name: "Reduced" }));
  await user.click(screen.getByRole("radio", { name: "Icons" }));
  await user.click(screen.getByRole("radio", { name: "Focus" }));
  expect(useUi.getState()).toMatchObject({ motion: "reduce", sidebarCollapsed: true, mode: "focus" });
  expect(JSON.parse(localStorage.getItem("startin-preferences")!).state).toMatchObject({ motion: "reduce", mode: "focus" });
  await user.click(reset);
  expect(useUi.getState()).toMatchObject({ motion: "system", sidebarCollapsed: false, mode: "command" });
});

it("shows who is signed in, and signs out without leaving anything for the next person", async () => {
  const backend = server({
    routes: {
      "DELETE /api/session": () => {
        backend.set("GET /api/backend/workspace", problem(401, "Sign in to continue.", "signed_out"));
        return new Response(null, { status: 204 });
      },
    },
  });
  const { user, client } = show(<Settings />);
  expect(await screen.findByText("Ana Lima")).toBeVisible();
  useComposer.getState().set({ objective: "Confidential", conversation: "c1" });
  useUi.getState().setCurrentRun("run-1");
  await user.click(screen.getByRole("button", { name: "Sign out" }));
  await waitFor(() => expect(router.refresh).toHaveBeenCalledOnce());
  expect(backend.to("DELETE /api/session")).toHaveLength(1);
  expect(useComposer.getState()).toMatchObject({ objective: "", conversation: null });
  expect(useUi.getState().currentRun).toBeUndefined();
  expect(client.getQueryCache().findAll({ predicate: (query) => query.state.data !== undefined })).toEqual([]);
});
