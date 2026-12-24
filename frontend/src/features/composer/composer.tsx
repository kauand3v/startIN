"use client";

import { FileText, ImagePlus, Paperclip, Play, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ClipboardEvent, type DragEvent, type FormEvent } from "react";
import { Spinner } from "@/components/ui/button";
import { Menu, MenuItem } from "@/components/ui/overlay";
import { Tooltip } from "@/components/ui/tooltip";
import { useQueryClient } from "@tanstack/react-query";
import { COMPOSER_ID } from "@/features/palette/use-shortcuts";
import { api, ApiError } from "@/lib/api/client";
import { keys, useCan, useStartRun, useVisionNotice, useWorkspace } from "@/lib/api/queries";
import type { Attachment, Run } from "@/lib/api/schemas";
import { agentLabel, formatBytes, formatNumber, shortId } from "@/lib/format";
import { cn } from "@/lib/utils";
import { useComposer } from "@/stores/composer";
import { toast } from "@/stores/toasts";
import { ComposerOptions } from "./options";
import { VisionNoticeDialog } from "./vision-notice";

/** Where an objective is written and sent. It reaches the backend as it is: nothing is run here. */
export function Composer({ onStarted, className }: { onStarted: (run: Run) => void; className?: string }) {
  const { data: workspace } = useWorkspace();
  const canRun = useCan("runs:write");
  const canAttach = useCan("attachments:write");
  const canUpload = useCan("documents:write");
  const draft = useComposer();
  const start = useStartRun();
  const client = useQueryClient();
  const router = useRouter();
  const { sending, uploading, error, unsure } = draft;
  const [askConsent, setAskConsent] = useState(false);
  const [dragging, setDragging] = useState(false);
  const field = useRef<HTMLTextAreaElement>(null);
  const imageInput = useRef<HTMLInputElement>(null);
  const pdfInput = useRef<HTMLInputElement>(null);

  const imagesOn = Boolean(workspace?.features.image_input && canAttach);
  const documentsOn = Boolean(workspace?.features.knowledge && canUpload);
  const imageLimit = workspace?.limits.images_per_run ?? 0;
  const maxChars = workspace?.limits.objective_max_chars ?? null;
  const notice = useVisionNotice(imagesOn && draft.images.length > 0);
  const length = draft.objective.length;

  // Grows with the text, up to a third of the screen.
  useEffect(() => {
    const element = field.current;
    if (!element) return;
    element.style.height = "0";
    element.style.height = `${Math.min(element.scrollHeight, window.innerHeight * 0.33)}px`;
  }, [draft.objective]);

  function problem(): string | null {
    if (!draft.objective.trim()) return "Write what you would like to accomplish.";
    if (maxChars !== null && length > maxChars) {
      return `The objective is too long: at most ${formatNumber(maxChars)} characters, and this has ${formatNumber(length)}.`;
    }
    if (uploading > 0) return "Wait for the images to finish uploading.";
    const blocked = draft.images.find((image) => image.screening?.outcome === "blocked");
    if (blocked) return `Remove ${blocked.filename ?? "the blocked image"}: its text broke a rule, so no execution may use it.`;
    return null;
  }

  async function submit(event?: FormEvent) {
    event?.preventDefault();
    // Asked of the store and not of what is drawn: a double click arrives before the page changes.
    const now = useComposer.getState();
    if (now.sending || performance.now() < now.quietUntil) return;
    const wrong = problem();
    now.note({ error: wrong, unsure: false });
    if (wrong) {
      field.current?.focus();
      return;
    }
    if (now.images.length > 0 && notice.data && !notice.data.accepted) {
      setAskConsent(true);
      return;
    }
    now.note({ sending: true });
    const left = () => useComposer.getState().owner !== now.owner;
    let starting = false;
    try {
      if (now.conversation === "new") {
        now.set({ conversation: (await api.newConversation()).id });
        void client.invalidateQueries({ queryKey: keys.conversations });
      }
      const taken = useComposer.getState();
      starting = true;
      const run = await start.mutateAsync({
        body: {
          objective: taken.objective.trim(),
          ...(taken.agent ? { agent: taken.agent } : {}),
          ...(taken.conversation ? { conversation_id: taken.conversation } : {}),
          ...(taken.images.length ? { attachments: taken.images.map((image) => image.id) } : {}),
        },
        key: taken.key,
      });
      if (left()) return;
      now.sent(taken);
      now.note({ quietUntil: performance.now() + 500 });
      onStarted(run);
    } catch (failure) {
      if (left()) return;
      if (failure instanceof ApiError && failure.code === "consent_required") {
        void client.invalidateQueries({ queryKey: keys.vision });
        setAskConsent(true);
        return;
      }
      now.note({
        error: failure instanceof Error ? failure.message : "The objective could not be sent.",
        unsure: starting && failure instanceof ApiError && failure.unanswered,
      });
    } finally {
      if (!left()) now.note({ sending: false });
    }
  }

  async function addImages(files: File[]) {
    const images = files.filter((file) => file.type.startsWith("image/"));
    if (images.length === 0) return;
    const { owner, note, images: added, uploading: coming } = useComposer.getState();
    if (!imagesOn) {
      note({ error: "Executions on this server do not take images.", unsure: false });
      return;
    }
    const room = imageLimit - added.length - coming;
    if (images.length > room) {
      note({ error: `An execution takes at most ${imageLimit} image${imageLimit === 1 ? "" : "s"}.`, unsure: false });
      if (room <= 0) return;
    } else note({ error: null, unsure: false });
    const taken = images.slice(0, room);
    note({ uploading: coming + taken.length });
    await Promise.all(
      taken.map(async (file) => {
        let image: Attachment | null = null;
        try {
          image = await api.uploadImage(file);
          void client.invalidateQueries({ queryKey: keys.attachments });
        } catch (failure) {
          toast.bad(`${file.name} was not added`, failure);
        }
        const now = useComposer.getState();
        if (now.owner !== owner) return;
        if (image) now.set({ images: [...now.images, image] });
        now.note({ uploading: now.uploading - 1 });
      }),
    );
  }

  async function addDocuments(files: File[]) {
    for (const file of files) {
      try {
        await api.uploadDocument(file);
        toast.good(`${file.name} is being read`, "Agents can cite it when it is ready. See Knowledge.");
      } catch (failure) {
        toast.bad(`${file.name} was not added`, failure);
      }
    }
    void client.invalidateQueries({ queryKey: keys.documents });
  }

  const onPaste = (event: ClipboardEvent) => {
    const files = [...event.clipboardData.files];
    if (files.length > 0) {
      event.preventDefault();
      void addImages(files);
    }
  };
  const onDrop = (event: DragEvent) => {
    event.preventDefault();
    setDragging(false);
    const files = [...event.dataTransfer.files];
    void addImages(files);
    const pdfs = files.filter((file) => file.type === "application/pdf");
    if (pdfs.length > 0 && documentsOn) void addDocuments(pdfs);
  };

  const described = [error ? "objective-error" : null, "objective-hint"].filter(Boolean).join(" ");

  return (
    <form
      onSubmit={submit}
      onDragOver={(event) => {
        if (!canRun) return;
        event.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={onDrop}
      className={cn("on-ivory relative [container-type:inline-size]", className)}
    >
      {error && (
        <p
          id="objective-error"
          role="alert"
          className="absolute inset-x-0 bottom-[calc(100%+0.6rem)] mx-auto w-fit max-w-full rounded-tile border border-danger/50 bg-ink-raised px-4 py-2.5 text-sm shadow-lift"
        >
          {error}
          {unsure && (
            <>
              {" "}
              The execution may have started anyway.{" "}
              <Link href="/executions" className="text-lime underline underline-offset-2">
                Look at the executions
              </Link>{" "}
              before you send it again.
            </>
          )}
        </p>
      )}
      <div
        className={cn(
          "rounded-[2.1rem] bg-ivory text-ink shadow-lift ring-1 ring-black/10 transition-shadow",
          dragging && "ring-4 ring-lime",
          !canRun && workspace && "opacity-70",
        )}
      >
        {(draft.images.length > 0 || uploading > 0 || draft.agent || draft.conversation) && (
          <ul aria-label="With this objective" className="flex flex-wrap items-center gap-2 px-7 pt-4 text-sm">
            {draft.agent && (
              <Chip onRemove={() => draft.set({ agent: null })} label="Let the Planner decide instead">
                Only {agentLabel(draft.agent)}
              </Chip>
            )}
            {draft.conversation && (
              <Chip onRemove={() => draft.set({ conversation: null })} label="Leave the conversation">
                {draft.conversation === "new" ? "Starts a conversation" : `Continues conversation ${shortId(draft.conversation)}`}
              </Chip>
            )}
            {draft.images.map((image) => (
              <Chip
                key={image.id}
                onRemove={() => draft.set({ images: draft.images.filter((i) => i.id !== image.id) })}
                label={`Remove ${image.filename ?? "image"}`}
                bad={image.screening?.outcome === "blocked"}
              >
                {/* eslint-disable-next-line @next/next/no-img-element -- behind the session: the optimizer cannot read it */}
                <img src={api.attachmentUrl(image.id)} alt="" className="size-6 rounded object-cover" />
                <span className="max-w-40 truncate">{image.filename ?? "Image"}</span>
                <span className="text-ink/60">
                  {image.screening?.outcome === "blocked" ? "Blocked" : formatBytes(image.size_bytes)}
                </span>
              </Chip>
            ))}
            {uploading > 0 && (
              <li className="flex items-center gap-2 text-ink/70">
                <Spinner className="size-3.5" /> Uploading
              </li>
            )}
          </ul>
        )}
        <div className="flex items-end gap-2 py-2 pl-7 pr-2 narrow:flex-wrap narrow:gap-1 narrow:pl-3">
          <Star className={cn("mb-3.5 size-6 shrink-0 narrow:hidden", sending && "animate-spin")} />
          <label htmlFor={COMPOSER_ID} className="sr-only">
            Objective
          </label>
          <textarea
            ref={field}
            id={COMPOSER_ID}
            rows={1}
            disabled={!canRun}
            readOnly={sending}
            placeholder="What would you like to accomplish?"
            aria-invalid={error !== null}
            aria-describedby={described}
            value={draft.objective}
            onChange={(event) => {
              draft.set({ objective: event.target.value });
              if (error) draft.note({ error: null, unsure: false });
            }}
            onPaste={onPaste}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                void submit();
              }
            }}
            className="min-h-[3.25rem] min-w-0 flex-1 resize-none self-center bg-transparent px-4 py-3 text-xl text-ink placeholder:text-ink/60 focus:outline-none disabled:cursor-not-allowed narrow:-mb-1 narrow:min-h-11 narrow:basis-full narrow:px-2 narrow:pb-1 narrow:text-lg"
          />
          <span id="objective-hint" className="sr-only">
            {workspace && !canRun
              ? "Your role can follow executions but not start them."
              : "Enter executes. Shift and Enter starts a new line."}
          </span>
          {maxChars !== null && length > maxChars * 0.9 && (
            <span className={cn("tabular mb-4 text-xs", length > maxChars ? "font-semibold text-[#b3261e]" : "text-ink/70")}>
              {formatNumber(length)} / {formatNumber(maxChars)}
            </span>
          )}
          {(imagesOn || documentsOn) && canRun && (
            <Menu
              trigger={
                <button
                  type="button"
                  aria-label="Attach"
                  className="mb-1 grid size-11 shrink-0 place-items-center rounded-full hover:bg-ink/[0.08]"
                >
                  <Paperclip className="size-5" strokeWidth={1.8} />
                </button>
              }
            >
              {imagesOn && (
                <MenuItem disabled={draft.images.length >= imageLimit} onSelect={() => imageInput.current?.click()}>
                  <ImagePlus className="size-4 text-ivory-mute" />
                  Images for this objective
                </MenuItem>
              )}
              {documentsOn && (
                <MenuItem onSelect={() => pdfInput.current?.click()}>
                  <FileText className="size-4 text-ivory-mute" />
                  A PDF for the knowledge base
                </MenuItem>
              )}
            </Menu>
          )}
          {canRun && <ComposerOptions />}
          <Tooltip text={canRun ? "Enter" : "Your role can follow executions but not start them"}>
            <span className="contents">
              <button
                type="submit"
                disabled={!canRun || sending}
                aria-busy={sending || undefined}
                className="flex h-[3.25rem] shrink-0 items-center gap-2.5 rounded-full bg-lime px-7 text-lg font-medium text-ink transition hover:brightness-105 disabled:cursor-not-allowed disabled:opacity-60 narrow:ml-auto narrow:h-11 narrow:px-4 narrow:text-base"
              >
                {sending ? <Spinner className="size-5" /> : <Play className="size-5" strokeWidth={2} aria-hidden="true" />}
                <span>{sending ? "Sending" : "Execute"}</span>
              </button>
            </span>
          </Tooltip>
        </div>
      </div>
      <input
        ref={imageInput}
        type="file"
        accept="image/png,image/jpeg,image/webp,image/gif"
        multiple
        hidden
        aria-label="Images"
        onChange={(event) => {
          void addImages([...(event.target.files ?? [])]);
          event.target.value = "";
        }}
      />
      <input
        ref={pdfInput}
        type="file"
        accept="application/pdf"
        multiple
        hidden
        aria-label="PDF documents"
        onChange={(event) => {
          void addDocuments([...(event.target.files ?? [])]);
          event.target.value = "";
        }}
      />
      {notice.data && (
        <VisionNoticeDialog
          notice={notice.data}
          open={askConsent}
          onOpenChange={setAskConsent}
          onAccepted={async () => {
            setAskConsent(false);
            await client.invalidateQueries({ queryKey: keys.vision });
            toast.info("Notice accepted", "Execute the objective when you are ready.");
            router.refresh();
          }}
        />
      )}
    </form>
  );
}

function Chip({
  children,
  onRemove,
  label,
  bad,
}: {
  children: React.ReactNode;
  onRemove: () => void;
  label: string;
  bad?: boolean;
}) {
  return (
    <li className={cn("flex items-center gap-2 rounded-full bg-ink/[0.08] py-1 pl-3 pr-1", bad && "bg-[#b3261e]/15 text-[#8c1d18]")}>
      {children}
      <button type="button" aria-label={label} onClick={onRemove} className="grid size-6 place-items-center rounded-full hover:bg-ink/10">
        <X className="size-3.5" />
      </button>
    </li>
  );
}

export function Star({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} fill="currentColor" aria-hidden="true">
      <path d="M12 0c.9 7.6 4.4 11.1 12 12-7.6.9-11.1 4.4-12 12-.9-7.6-4.4-11.1-12-12C7.6 11.1 11.1 7.6 12 0z" />
    </svg>
  );
}
