"use client";

import { Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Empty, FeatureOff, Loaded } from "@/components/ui/feedback";
import { ConfirmDialog, useDialogFor } from "@/components/ui/overlay";
import { useNow } from "@/hooks/use-now";
import { api } from "@/lib/api/client";
import { useAttachments, useCan, useDeleteAttachment, useWorkspace } from "@/lib/api/queries";
import type { Attachment } from "@/lib/api/schemas";
import { formatBytes, formatRelative, humanize } from "@/lib/format";
import { cn } from "@/lib/utils";
import { toast } from "@/stores/toasts";

const SCREENING: Record<string, { text: string; tone: string }> = {
  no_findings: { text: "Can be used", tone: "text-ivory-mute" },
  blocked: { text: "Blocked: its text broke a rule", tone: "text-danger" },
  pending: { text: "Being checked", tone: "text-amber" },
};

export function Images() {
  const { data: workspace } = useWorkspace();
  const images = useAttachments();
  const canWrite = useCan("attachments:write");
  const remove = useDeleteAttachment();
  const asked = useDialogFor<Attachment>();
  const now = useNow(60_000);
  if (workspace && !workspace.features.attachments) {
    return <FeatureOff name="Image storage" setting="ATTACHMENTS_ENABLED=true">Objectives are text only.</FeatureOff>;
  }
  return (
    <>
      <Loaded
        query={images}
        isEmpty={(all) => all.length === 0}
        empty={<Empty title="No images are stored">Attach one to an objective, and it is kept here until it expires or is deleted.</Empty>}
      >
        {(all) => (
          <ul className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4" aria-label="Images">
            {all.map((image) => {
              const check = image.screening ? SCREENING[image.screening.outcome] ?? { text: humanize(image.screening.outcome), tone: "text-ivory-mute" } : null;
              const name = image.filename ?? "Image";
              return (
                <li key={image.id}>
                  {/* Served by the backend through the session, so next/image cannot fetch it. */}
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={api.attachmentUrl(image.id)}
                    alt={name}
                    loading="lazy"
                    width={image.width ?? undefined}
                    height={image.height ?? undefined}
                    className="aspect-[4/3] w-full rounded-tile border border-line bg-ink-panel object-contain"
                  />
                  <div className="mt-2 flex items-start gap-2">
                    <div className="min-w-0 flex-1 text-sm">
                      <p className="truncate" title={name}>{name}</p>
                      <p className="text-ivory-mute">
                        {image.width && image.height ? `${image.width} × ${image.height}, ` : ""}
                        {formatBytes(image.size_bytes)}
                      </p>
                      {image.expires_at && <p className="text-ivory-mute">Deleted {formatRelative(image.expires_at, now)}</p>}
                      {check && <p className={cn(check.tone)}>{check.text}</p>}
                    </div>
                    {canWrite && (
                      <Button variant="ghost" size="icon" aria-label={`Delete ${name}`} onClick={() => asked.show(image)}>
                        <Trash2 className="size-4" />
                      </Button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </Loaded>
      <ConfirmDialog
        open={asked.open}
        onOpenChange={(open) => {
          asked.setOpen(open);
          remove.reset();
        }}
        title="Delete this image?"
        description="It is deleted for everybody in this workspace, and no execution can use it any more."
        confirm="Delete image"
        busy={remove.isPending}
        error={remove.error?.message}
        onConfirm={() =>
          asked.subject &&
          remove.mutate(asked.subject.id, {
            onSuccess: () => {
              asked.setOpen(false);
              toast.good("Image deleted");
            },
          })
        }
      />
    </>
  );
}
