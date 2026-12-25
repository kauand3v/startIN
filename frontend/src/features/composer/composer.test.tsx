import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { run, workspace } from "@/test/fixtures";
import { problem, server, show } from "@/test/render";
import { useComposer } from "@/stores/composer";
import { useToasts } from "@/stores/toasts";
import { Composer } from "./composer";

const RUNS = "POST /api/backend/runs";
const started = run({ status: "planning", plan: null, tasks: [], review: null, output: null, finished_at: null });
const ready = async () => {
  const field = screen.getByRole("textbox", { name: "Objective" });
  await waitFor(() => expect(field).toBeEnabled());
  return field;
};
/** Two views with a composer each, of which one is on the page, as in the Command Center. */
function switchable() {
  let view = (_: string) => {};
  function Views() {
    const [name, setName] = useState("one");
    view = (next) => act(() => setName(next));
    return <Composer key={name} onStarted={() => {}} />;
  }
  return { ...show(<Views />), view: (name: string) => view(name) };
}
const image = (changes = {}) => ({ id: "i1", filename: "a.png", mime_type: "image/png", size_bytes: 9, created_at: "2026-01-01T00:00:00Z", ...changes });

describe("the composer", () => {
  it("sends the objective to the backend and hands over the execution it made", async () => {
    const backend = server({ routes: { [RUNS]: started } });
    const onStarted = vi.fn();
    const { user } = show(<Composer onStarted={onStarted} />);
    const field = await ready();
    expect(field).toHaveAttribute("placeholder", "What would you like to accomplish?");
    await user.type(field, "Prepare the launch");
    await user.click(screen.getByRole("button", { name: "Execute" }));
    await waitFor(() => expect(onStarted).toHaveBeenCalledWith(expect.objectContaining({ id: "run-1", status: "planning" })));
    const [call] = backend.to(RUNS);
    expect(call!.body).toEqual({ objective: "Prepare the launch" });
    expect(call!.headers.get("idempotency-key")).toMatch(/\S{16,}/);
    expect(field).toHaveValue("");
  });

  it("sends with Enter, and Shift with Enter starts a line", async () => {
    const backend = server({ routes: { [RUNS]: started } });
    const { user } = show(<Composer onStarted={() => {}} />);
    await user.type(await ready(), "one{Shift>}{Enter}{/Shift}two{Enter}");
    await waitFor(() => expect(backend.to(RUNS)).toHaveLength(1));
    expect(backend.to(RUNS)[0]!.body).toEqual({ objective: "one\ntwo" });
  });

  it("refuses an empty or too long objective before sending", async () => {
    const backend = server();
    const { user } = show(<Composer onStarted={() => {}} />);
    const field = await ready();
    await user.click(screen.getByRole("button", { name: "Execute" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Write what you would like to accomplish.");
    expect(field).toBeInvalid();
    expect(field).toHaveFocus();
    fireEvent.change(field, { target: { value: "x".repeat(201) } });
    expect(screen.queryByRole("alert")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Execute" }));
    expect(screen.getByRole("alert")).toHaveTextContent("at most 200 characters, and this has 201");
    expect(backend.to(RUNS)).toEqual([]);
  });

  it("keeps the text and the key after a failure, so that the backend knows the second try", async () => {
    const backend = server({ routes: { [RUNS]: problem(503, "the backend is shutting down") } });
    const { user } = show(<Composer onStarted={() => {}} />);
    const field = await ready();
    await user.type(field, "Prepare the launch{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("The backend is shutting down.");
    expect(field).toHaveValue("Prepare the launch");
    backend.set(RUNS, started);
    await user.type(field, "{Enter}");
    await waitFor(() => expect(field).toHaveValue(""));
    const keys = backend.to(RUNS).map((call) => call.headers.get("idempotency-key"));
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
  });

  it("offers only the agents that may be given work", async () => {
    const all = workspace();
    server({ workspace: { ...all, agents: all.agents.map((a) => ({ ...a, available: a.name !== "analyst" })) } });
    const { user } = show(<Composer onStarted={() => {}} />);
    await ready();
    await user.click(screen.getByRole("button", { name: "Execution settings" }));
    const options = [...(await screen.findByLabelText("Who does the work")).querySelectorAll("option")].map((o) => o.textContent);
    expect(options).toContain("Only Creative");
    expect(options).not.toContain("Only Analyst");
  });

  it("starts one execution and one conversation for two presses at once, however fast the answer is", async () => {
    const backend = server({ routes: { [RUNS]: started, "POST /api/backend/conversations": { id: "c1", created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z" } } });
    show(<Composer onStarted={() => {}} />);
    const field = await ready();
    act(() => useComposer.getState().set({ objective: "Prepare the launch", conversation: "new" }));
    const form = field.closest("form")!;
    // Without act, React has not drawn anything between the two, nor after the first answer.
    form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    await waitFor(() => expect(field).toHaveValue(""));
    form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(backend.to(RUNS)).toHaveLength(1);
    expect(backend.to("POST /api/backend/conversations")).toHaveLength(1);
  });

  it("says that nobody knows whether it started when no answer came, and not after a refusal", async () => {
    const backend = server({ routes: { [RUNS]: problem(504, "The startIN backend did not answer in time.", "backend_timeout") } });
    const { user } = show(<Composer onStarted={() => {}} />);
    await user.type(await ready(), "Prepare the launch{Enter}");
    const unsure = await screen.findByRole("alert");
    expect(unsure).toHaveTextContent("did not answer in time. The execution may have started anyway. It is safe to send it again: it does not start twice.");
    backend.set(RUNS, problem(429, "too many executions are in progress"));
    await user.click(screen.getByRole("button", { name: "Execute" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(/^Too many executions are in progress\.$/));
  });

  it("is still sending after a change of view, and then says what became of it", async () => {
    let finish = (_: unknown) => {};
    const backend = server({ routes: { [RUNS]: () => new Promise((resolve) => (finish = resolve)) } });
    const { user, view } = switchable();
    await user.type(await ready(), "Go{Enter}");
    await waitFor(() => expect(backend.to(RUNS)).toHaveLength(1));
    view("other");
    expect(screen.getByRole("button", { name: "Sending" })).toBeDisabled();
    await user.type(await ready(), "{Enter}");
    expect(backend.to(RUNS)).toHaveLength(1);
    finish(problem(429, "too many executions are in progress"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many executions");
    expect(await ready()).toHaveValue("Go");
  });

  it("keeps what was added while it was sending", async () => {
    let finish = (_: unknown) => {};
    server({ routes: { [RUNS]: () => new Promise((resolve) => (finish = resolve)) } });
    const { user } = show(<Composer onStarted={() => {}} />);
    const field = await ready();
    await user.type(field, "Go{Enter}");
    await screen.findByRole("button", { name: "Sending" });
    await user.type(field, " and more");
    expect(field).toHaveValue("Go");
    act(() => useComposer.getState().set({ agent: "analyst" }));
    finish(started);
    await waitFor(() => expect(field).toHaveValue(""));
    expect(useComposer.getState().agent).toBe("analyst");
  });

  it("does not touch the draft of the next person after a sign-out", async () => {
    let finish = (_: unknown) => {};
    server({ routes: { [RUNS]: () => new Promise((resolve) => (finish = resolve)) } });
    const onStarted = vi.fn();
    const { user } = show(<Composer onStarted={onStarted} />);
    await user.type(await ready(), "Go{Enter}");
    await screen.findByRole("button", { name: "Sending" });
    act(() => useComposer.getState().reset({ objective: "Go" }));
    finish(started);
    await act(() => new Promise((done) => setTimeout(done, 30)));
    expect(useComposer.getState().objective).toBe("Go");
    expect(onStarted).not.toHaveBeenCalled();
  });

  it("uses a new key for a new objective", () => {
    const first = useComposer.getState().key;
    useComposer.getState().set({ objective: "Another" });
    expect(useComposer.getState().key).not.toBe(first);
  });

  it("does not send twice while the first request is on its way", async () => {
    let finish = (_: unknown) => {};
    const backend = server({ routes: { [RUNS]: () => new Promise((resolve) => (finish = resolve)) } });
    const { user } = show(<Composer onStarted={() => {}} />);
    await user.type(await ready(), "Go{Enter}{Enter}{Enter}");
    const button = await screen.findByRole("button", { name: "Sending" });
    expect(button).toBeDisabled();
    expect(backend.to(RUNS)).toHaveLength(1);
    finish(started);
    await screen.findByRole("button", { name: "Execute" });
  });

  it("starts a conversation first, and goes on in it", async () => {
    const conversation = { id: "conv-1", created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z" };
    const backend = server({ routes: { [RUNS]: started, "POST /api/backend/conversations": conversation } });
    useComposer.getState().set({ objective: "Go", conversation: "new", agent: "analyst" });
    const { user } = show(<Composer onStarted={() => {}} />);
    await user.type(await ready(), "{Enter}");
    await waitFor(() => expect(backend.to(RUNS)).toHaveLength(1));
    expect(backend.to(RUNS)[0]!.body).toEqual({ objective: "Go", agent: "analyst", conversation_id: "conv-1" });
    await waitFor(() => expect(useComposer.getState()).toMatchObject({ objective: "", agent: null, conversation: "conv-1" }));
  });

  it("is off for a role that cannot run", async () => {
    server({ workspace: workspace({ role: "viewer" }) });
    show(<Composer onStarted={() => {}} />);
    await screen.findByText(/Your role can follow executions but not start them/);
    expect(screen.getByRole("textbox", { name: "Objective" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Execute" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Attach" })).toBeNull();
  });

  it("offers only what the server takes", async () => {
    server({ workspace: workspace({ features: { image_input: false, knowledge: false } }) });
    show(<Composer onStarted={() => {}} />);
    await ready();
    expect(screen.queryByRole("button", { name: "Attach" })).toBeNull();
  });
});

describe("images", () => {
  const png = (name = "a.png") => new File(["x"], name, { type: "image/png" });
  const notice = (accepted: boolean) => ({ version: "1", providers: ["ollama"], text: "Images are sent to the model.", accepted });

  it("go with the objective", async () => {
    const backend = server({
      routes: { [RUNS]: started, "POST /api/backend/attachments": image(), "GET /api/backend/vision/notice": notice(true) },
    });
    const { user } = show(<Composer onStarted={() => {}} />);
    const field = await ready();
    await user.upload(screen.getByLabelText("Images"), png());
    await screen.findByText("a.png");
    await waitFor(() => expect(backend.to("GET /api/backend/vision/notice")).toHaveLength(1));
    await user.type(field, "Describe it{Enter}");
    await waitFor(() => expect(backend.to(RUNS)[0]?.body).toEqual({ objective: "Describe it", attachments: ["i1"] }));
  });

  it("are waited for after a change of view, and join the draft they were chosen for", async () => {
    let finish = (_: unknown) => {};
    const backend = server({
      routes: { [RUNS]: started, "POST /api/backend/attachments": () => new Promise((resolve) => (finish = resolve)), "GET /api/backend/vision/notice": notice(true) },
    });
    const { user, view } = switchable();
    await ready();
    await user.upload(screen.getByLabelText("Images"), png());
    await screen.findByText("Uploading");
    view("other");
    expect(screen.getByText("Uploading")).toBeInTheDocument();
    await user.type(await ready(), "Describe it{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("Wait for the images to finish uploading.");
    expect(backend.to(RUNS)).toEqual([]);
    finish(image());
    await screen.findByText("a.png");
    await waitFor(() => expect(screen.queryByText("Uploading")).toBeNull());
    await user.click(screen.getByRole("button", { name: "Execute" }));
    await waitFor(() => expect(backend.to(RUNS)[0]?.body).toEqual({ objective: "Describe it", attachments: ["i1"] }));
  });

  it("that arrive after a sign-out do not join the draft of the next person", async () => {
    let finish = (_: unknown) => {};
    server({ routes: { "POST /api/backend/attachments": () => new Promise((resolve) => (finish = resolve)) } });
    const { user } = show(<Composer onStarted={() => {}} />);
    await ready();
    await user.upload(screen.getByLabelText("Images"), png());
    await screen.findByText("Uploading");
    act(() => useComposer.getState().reset());
    finish(image());
    await act(() => new Promise((done) => setTimeout(done, 30)));
    expect(useComposer.getState()).toMatchObject({ images: [], uploading: 0 });
  });

  it("wait for the notice to be accepted, when the server asks for it", async () => {
    const backend = server({ routes: { [RUNS]: problem(403, "consent needed", "consent_required"), "GET /api/backend/vision/notice": notice(false) } });
    useComposer.getState().set({ objective: "Describe it", images: [{ ...image(), width: null, height: null, expires_at: null, screening: null }] });
    const { user } = show(<Composer onStarted={() => {}} />);
    const field = await ready();
    await waitFor(() => expect(backend.to("GET /api/backend/vision/notice")).toHaveLength(1));
    await user.type(field, "{Enter}");
    expect(await screen.findByRole("dialog")).toHaveTextContent("Images are sent to the model.");
  });

  it("are refused over the limit, and when the screening blocked one", async () => {
    const backend = server({ routes: { "GET /api/backend/vision/notice": notice(true) } });
    const blocked = { ...image(), width: null, height: null, expires_at: null, screening: { outcome: "blocked", rules: ["x"] } };
    useComposer.getState().set({ objective: "Go", images: [blocked, { ...blocked, id: "i2" }] });
    const { user } = show(<Composer onStarted={() => {}} />);
    const field = await ready();
    await user.upload(screen.getByLabelText("Images"), png("c.png"));
    expect(await screen.findByRole("alert")).toHaveTextContent("at most 2 images");
    await user.type(field, "{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("Remove a.png");
    expect(backend.to("POST /api/backend/attachments")).toEqual([]);
    expect(backend.to(RUNS)).toEqual([]);
  });

  it("that the server refuses are not added", async () => {
    server({ routes: { "POST /api/backend/attachments": problem(413, "the image is too large") } });
    const { user } = show(<Composer onStarted={() => {}} />);
    await ready();
    await user.upload(screen.getByLabelText("Images"), png());
    await waitFor(() => expect(useToasts.getState().toasts).toEqual([expect.objectContaining({ tone: "bad", title: "a.png was not added", detail: "The image is too large." })]));
    expect(useComposer.getState().images).toEqual([]);
  });
});
