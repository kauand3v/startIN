import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { workspace } from "@/test/fixtures";
import { goTo } from "@/test/navigation";
import { problem, server, show } from "@/test/render";
import { documentProblem } from "./documents";
import { Knowledge } from "./knowledge";

const document = (changes = {}) => ({
  id: "d1", filename: "contract.pdf", sha256: "x", size_bytes: 2048, status: "ready", pages: 3, chunks: 7, error: null,
  embedding_model: "ollama/embed", embedding_tokens: 120, created_at: "2026-05-04T10:00:00Z", ...changes,
});
const pdf = (name = "contract.pdf", size = 10) => new File(["x".repeat(size)], name, { type: "application/pdf" });
const LIST = "GET /api/backend/knowledge/documents";
const ADD = "POST /api/backend/knowledge/documents";

describe("a document", () => {
  it.each([
    [{ name: "notes.txt", type: "text/plain", size: 5 }, "Only PDF files can be added."],
    [{ name: "a.pdf", type: "application/pdf", size: 0 }, "The file is empty."],
    [{ name: "a.pdf", type: "application/pdf", size: 3 * 1024 * 1024 }, "The file has 3.0 MB. The most is 1.0 MB."],
    [{ name: "a.PDF", type: "", size: 5 }, null],
  ])("%j is checked before it is sent", (file, wrong) => {
    expect(documentProblem(file, 1024 * 1024)).toBe(wrong);
  });

  it("is sent as it is, and the list is read again", async () => {
    const backend = server({ routes: { [ADD]: () => { backend.set(LIST, [document()]); return document(); } } });
    const { user } = show(<Knowledge />);
    expect(await screen.findByText("There are no documents")).toBeVisible();
    await user.upload(screen.getByLabelText("PDF files to add"), pdf());
    expect(await screen.findByRole("list", { name: "Documents" })).toHaveTextContent(/contract\.pdf.*3 pages.*7 passages indexed/);
    expect(backend.to(ADD)[0]!.search.get("filename")).toBe("contract.pdf");
    expect(backend.to(ADD)[0]!.headers.get("content-type")).toBe("application/pdf");
    expect(screen.queryByRole("list", { name: "Uploads" })).toBeNull();
  });

  it("the backend refuses stays on the page with the reason", async () => {
    server({ routes: { [ADD]: problem(422, "the document has no text") } });
    const { user } = show(<Knowledge />);
    await screen.findByText("There are no documents");
    await user.upload(screen.getByLabelText("PDF files to add"), pdf());
    const failed = await screen.findByRole("alert");
    expect(failed).toHaveTextContent("The document has no text.");
    await user.click(within(failed).getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("is deleted only after a yes", async () => {
    const REMOVE = "DELETE /api/backend/knowledge/documents/d1";
    const backend = server({ routes: { [LIST]: [document()], [REMOVE]: () => { backend.set(LIST, []); return new Response(null, { status: 204 }); } } });
    const { user } = show(<Knowledge />);
    await user.click(await screen.findByRole("button", { name: "Delete contract.pdf" }));
    const question = screen.getByRole("alertdialog", { name: "Delete this document?" });
    expect(backend.to(REMOVE)).toEqual([]);
    await user.click(within(question).getByRole("button", { name: "Delete document" }));
    expect(await screen.findByText("There are no documents")).toBeVisible();
  });

  it("cannot be added or deleted by a role that only reads", async () => {
    server({ workspace: workspace({ role: "viewer" }), routes: { [LIST]: [document({ status: "failed", error: "The PDF is damaged." })] } });
    show(<Knowledge />);
    expect(await screen.findByText("The PDF is damaged.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Add documents" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Delete/ })).toBeNull();
  });
});

describe("search", () => {
  const SEARCH = "POST /api/backend/knowledge/search";

  it("shows the passages the agents would find, with their page", async () => {
    goTo("/knowledge?tab=search");
    const found = { chunk_id: "c1", document_id: "d1", filename: "contract.pdf", page: 2, score: 0.812, text: "A notice of 60 days." };
    const backend = server({ routes: { [LIST]: [document()], [SEARCH]: { query: "notice", results: [found] } } });
    const { user } = show(<Knowledge />);
    await user.type(await screen.findByLabelText("What to look for"), " notice {Enter}");
    expect(await screen.findByRole("list", { name: "Passages" })).toHaveTextContent(/contract\.pdf, page 2.*Match 0\.81.*A notice of 60 days\./);
    expect(backend.to(SEARCH)[0]!.body).toEqual({ query: "notice", top_k: 8 });
  });

  it("says when nothing was found, and when it did not work", async () => {
    goTo("/knowledge?tab=search");
    const backend = server({ routes: { [SEARCH]: { query: "x", results: [] } } });
    const { user } = show(<Knowledge />);
    const box = await screen.findByLabelText("What to look for");
    await user.type(box, "x{Enter}");
    expect(await screen.findByText("Nothing was found")).toBeVisible();
    backend.set(SEARCH, problem(503, "the vector store is unavailable"));
    await user.type(box, "y{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("The vector store is unavailable.");
  });
});

describe("what the server has turned off", () => {
  it.each([["documents", "KNOWLEDGE_ENABLED=true"], ["search", "KNOWLEDGE_ENABLED=true"], ["memory", "MEMORY_ENABLED=true"]])(
    "is said on the %s tab, with the setting",
    async (tab, setting) => {
      goTo(`/knowledge?tab=${tab}`);
      const backend = server({ workspace: workspace({ features: { knowledge: false, memory: false } }) });
      show(<Knowledge />);
      expect(await screen.findByText(setting)).toBeVisible();
      await waitFor(() => expect(backend.to(LIST)).toEqual([]));
    },
  );
});
