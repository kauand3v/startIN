"use client";

import { FileText, FileUp, Trash2 } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Button, Spinner } from "@/components/ui/button";
import { Empty, FeatureOff, Loaded } from "@/components/ui/feedback";
import { ConfirmDialog, useDialogFor } from "@/components/ui/overlay";
import { Status } from "@/components/ui/status";
import { useNow } from "@/hooks/use-now";
import { api } from "@/lib/api/client";
import { keys, useCan, useDeleteDocument, useDocuments, useWorkspace } from "@/lib/api/queries";
import type { KnowledgeDocument } from "@/lib/api/schemas";
import { formatAgo, formatBytes, formatNumber, modelName, plural } from "@/lib/format";
import { cn } from "@/lib/utils";
import { toast } from "@/stores/toasts";

/** What is wrong with a file, before it is sent. The backend checks it again. */
export function documentProblem(file: Pick<File, "name" | "type" | "size">, maxBytes: number | null): string | null {
  if (file.type !== "application/pdf" && !file.name.toLowerCase().endsWith(".pdf")) return "Only PDF files can be added.";
  if (file.size === 0) return "The file is empty.";
  if (maxBytes !== null && file.size > maxBytes) return `The file has ${formatBytes(file.size)}. The most is ${formatBytes(maxBytes)}.`;
  return null;
}

type Upload = { id: number; name: string; error: string | null };

export function Documents() {
  const { data: workspace } = useWorkspace();
  const canWrite = useCan("documents:write");
  const documents = useDocuments();
  const client = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const next = useRef(0);
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [over, setOver] = useState(false);
  const max = workspace?.limits.document_max_bytes ?? null;

  if (workspace && !workspace.features.knowledge) return <KnowledgeOff />;

  async function add(files: File[]) {
    await Promise.all(
      files.map(async (file) => {
        const id = (next.current += 1);
        const update = (error: string | null) =>
          setUploads((all) => all.map((u) => (u.id === id ? { ...u, error } : u)));
        const wrong = documentProblem(file, max);
        setUploads((all) => [...all, { id, name: file.name, error: wrong }]);
        if (wrong) return;
        try {
          await api.uploadDocument(file);
          setUploads((all) => all.filter((u) => u.id !== id));
          await client.invalidateQueries({ queryKey: keys.documents });
        } catch (error) {
          update(error instanceof Error ? error.message : "It could not be uploaded.");
        }
      }),
    );
  }

  return (
    <>
      {canWrite && (
        <div
          onDragOver={(event) => {
            event.preventDefault();
            setOver(true);
          }}
          onDragLeave={() => setOver(false)}
          onDrop={(event) => {
            event.preventDefault();
            setOver(false);
            void add([...event.dataTransfer.files]);
          }}
          className={cn(
            "mb-6 flex flex-wrap items-center gap-x-5 gap-y-3 rounded-panel border border-dashed p-5 transition-colors",
            over ? "border-lime bg-lime/[0.06]" : "border-line-strong",
          )}
        >
          <FileUp className="size-6 text-ivory-mute" aria-hidden="true" />
          <p className="min-w-0 flex-1 text-ivory-soft">
            Drop PDF files here{max !== null && `, up to ${formatBytes(max)} each`}. Agents quote them by page.
          </p>
          <Button variant="ivory" onClick={() => input.current?.click()}>
            Add documents
          </Button>
          <input
            ref={input}
            type="file"
            accept="application/pdf,.pdf"
            multiple
            className="sr-only"
            tabIndex={-1}
            aria-label="PDF files to add"
            onChange={(event) => {
              void add([...(event.target.files ?? [])]);
              event.target.value = "";
            }}
          />
        </div>
      )}
      {uploads.length > 0 && (
        <ul className="mb-4 space-y-2" aria-label="Uploads">
          {uploads.map((upload) => (
            <li key={upload.id} role={upload.error ? "alert" : "status"} className="flex items-center gap-3 rounded-tile border border-line px-4 py-3 text-sm">
              {upload.error ? <FileText className="size-4 text-danger" aria-hidden="true" /> : <Spinner />}
              <span className="min-w-0 flex-1 break-words">
                {upload.name}
                <span className={cn("block", upload.error ? "text-danger" : "text-ivory-mute")}>{upload.error ?? "Uploading"}</span>
              </span>
              {upload.error && (
                <Button size="sm" variant="ghost" onClick={() => setUploads((all) => all.filter((u) => u.id !== upload.id))}>
                  Dismiss
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      <Loaded
        query={documents}
        isEmpty={(all) => all.length === 0}
        empty={
          <Empty title="There are no documents">
            {canWrite ? "Add a PDF, and executions can search it and cite the page." : "Somebody with a member role or higher can add PDF files."}
          </Empty>
        }
      >
        {(all) => <List documents={all} canWrite={canWrite} />}
      </Loaded>
    </>
  );
}

function List({ documents, canWrite }: { documents: KnowledgeDocument[]; canWrite: boolean }) {
  const now = useNow(30_000);
  const remove = useDeleteDocument();
  const asked = useDialogFor<KnowledgeDocument>();
  return (
    <>
      <ul aria-label="Documents">
        {documents.map((document) => (
          <li key={document.id} className="flex items-start gap-4 border-b border-line py-4">
            <FileText className="mt-1 size-5 shrink-0 text-ivory-mute" aria-hidden="true" />
            <div className="min-w-0 flex-1">
              <p className="break-words text-base">{document.filename}</p>
              <p className="mt-0.5 text-sm text-ivory-mute">
                {[
                  formatBytes(document.size_bytes),
                  document.pages !== null && plural(document.pages, "page"),
                  document.chunks !== null && `${plural(document.chunks, "passage")} indexed`,
                  document.embedding_model && `with ${modelName(document.embedding_model)}`,
                  document.embedding_tokens !== null && document.embedding_tokens > 0 && `${formatNumber(document.embedding_tokens)} tokens`,
                  `added ${formatAgo(document.created_at, now)}`,
                ]
                  .filter(Boolean)
                  .join(", ")}
              </p>
              {document.error && <p className="mt-1 break-words text-sm text-danger">{document.error}</p>}
            </div>
            <Status kind="document" value={document.status} className="mt-0.5" />
            {canWrite && (
              <Button variant="ghost" size="icon" aria-label={`Delete ${document.filename}`} onClick={() => asked.show(document)} className="-mt-1.5">
                <Trash2 className="size-4" />
              </Button>
            )}
          </li>
        ))}
      </ul>
      <ConfirmDialog
        open={asked.open}
        onOpenChange={(open) => {
          asked.setOpen(open);
          remove.reset();
        }}
        title="Delete this document?"
        description={`"${asked.subject?.filename}" and its index are deleted for everybody in this workspace. Earlier results keep the passages they quoted.`}
        confirm="Delete document"
        busy={remove.isPending}
        error={remove.error?.message}
        onConfirm={() =>
          asked.subject &&
          remove.mutate(asked.subject.id, {
            onSuccess: () => {
              asked.setOpen(false);
              toast.good("Document deleted");
            },
          })
        }
      />
    </>
  );
}

export const KnowledgeOff = () => (
  <FeatureOff name="Document search" setting="KNOWLEDGE_ENABLED=true">
    Executions answer from the models alone, without your documents.
  </FeatureOff>
);
