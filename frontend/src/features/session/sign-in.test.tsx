import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { router } from "@/test/navigation";
import { problem, server, show } from "@/test/render";
import { SignIn } from "./sign-in";

describe("signing in", () => {
  it("sends the key, clears the field and opens the page that was asked for", async () => {
    const backend = server({ routes: { "POST /api/session": { ok: true } } });
    const { user } = show(<SignIn />);
    const field = screen.getByLabelText("API key");
    expect(field).toHaveAttribute("type", "password");
    await user.type(field, " kai_1 {Enter}");
    await waitFor(() => expect(router.refresh).toHaveBeenCalledOnce());
    expect(backend.to("POST /api/session")[0]!.body).toEqual({ key: "kai_1" });
    expect(field).toHaveValue("");
    expect(JSON.stringify({ ...localStorage })).not.toContain("kai_1");
  });

  it("asks for the key before asking the server", async () => {
    const backend = server();
    const { user } = show(<SignIn />);
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(screen.getByLabelText("API key")).toHaveAccessibleDescription(/Enter the API key you were given/);
    expect(backend.calls).toEqual([]);
  });

  it("explains a refusal next to the field and lets the person try again", async () => {
    server({ routes: { "POST /api/session": problem(401, "The backend did not accept this key.", "key_refused") } });
    const { user } = show(<SignIn />);
    await user.type(screen.getByLabelText("API key"), "bad{Enter}");
    await waitFor(() => expect(screen.getByLabelText("API key")).toHaveAccessibleDescription(/did not accept this key/));
    expect(screen.getByLabelText("API key")).toBeInvalid();
    expect(router.refresh).not.toHaveBeenCalled();
  });

  it("says so when the browser drops the cookie, instead of asking for the key again", async () => {
    server({ routes: { "POST /api/session": { ok: true }, "GET /api/backend/workspace": problem(401, "Sign in to continue.", "signed_out") } });
    const { user } = show(<SignIn />);
    await user.type(screen.getByLabelText("API key"), "kai_1{Enter}");
    await waitFor(() => expect(screen.getByLabelText("API key")).toHaveAccessibleDescription(/did not keep the session.*over HTTPS/));
  });

  it("asks for the workspace only when the server shares one key", async () => {
    const backend = server({ routes: { "POST /api/session": problem(422, "Name the workspace to open.", "tenant_required") } });
    const { user } = show(<SignIn />);
    expect(screen.queryByLabelText("Workspace")).toBeNull();
    await user.type(screen.getByLabelText("API key"), "shared{Enter}");
    await user.type(await screen.findByLabelText("Workspace"), "acme{Enter}");
    await waitFor(() => expect(backend.to("POST /api/session")).toHaveLength(2));
    expect(backend.to("POST /api/session")[1]!.body).toEqual({ key: "shared", tenant: "acme" });
  });
});
