"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/overlay";
import { api } from "@/lib/api/client";
import type { VisionNotice } from "@/lib/api/schemas";

/** The backend asks each key to accept, once, who receives its images. */
export function VisionNoticeDialog({
  notice,
  open,
  onOpenChange,
  onAccepted,
}: {
  notice: VisionNotice;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onAccepted: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="Before your images are sent"
      description="Read who receives them. You accept once for this version of the notice."
    >
      <p className="mt-4 whitespace-pre-line rounded-tile border border-line bg-ink p-4 text-sm">{notice.text}</p>
      {error && (
        <p role="alert" className="mt-3 text-sm text-danger">
          {error}
        </p>
      )}
      <div className="mt-6 flex justify-end gap-2">
        <Button onClick={() => onOpenChange(false)} disabled={busy}>
          Do not send
        </Button>
        <Button
          variant="ivory"
          busy={busy}
          onClick={async () => {
            setBusy(true);
            setError(null);
            try {
              await api.acceptVision(notice.version);
              onAccepted();
            } catch (failure) {
              setError(failure instanceof Error ? failure.message : "The notice was not accepted.");
            } finally {
              setBusy(false);
            }
          }}
        >
          Accept
        </Button>
      </div>
    </Dialog>
  );
}
