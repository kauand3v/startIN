"use client";

import { MessagesSquare, Trash2 } from "lucide-react";
import Link from "next/link";
import { Button } from "@/components/ui/button";
import { Empty, FeatureOff, Loaded } from "@/components/ui/feedback";
import { ConfirmDialog, useDialogFor } from "@/components/ui/overlay";
import { useNow } from "@/hooks/use-now";
import { useCan, useConversations, useDeleteConversation, useRuns, useWorkspace } from "@/lib/api/queries";
import type { Conversation, RunSummary } from "@/lib/api/schemas";
import { formatAgo, formatDateTime, plural } from "@/lib/format";
import { cn } from "@/lib/utils";
import { toast } from "@/stores/toasts";

/** The backend gives conversations no title: the first objective known serves as one. */
export function conversationTitle(conversation: Conversation, runs: RunSummary[] | undefined): string {
  const own = runs?.filter((run) => run.conversation_id === conversation.id) ?? [];
  return own.at(-1)?.objective ?? `Conversation of ${formatDateTime(conversation.created_at)}`;
}

export function Conversations({ selected, onDeleted }: { selected?: string; onDeleted?: (id: string) => void }) {
  const { data: workspace } = useWorkspace();
  const conversations = useConversations();
  const runs = useRuns().data;
  const canWrite = useCan("conversations:write");
  const remove = useDeleteConversation();
  const asked = useDialogFor<Conversation>();
  const now = useNow(30_000);

  if (workspace && !workspace.features.memory) {
    return (
      <FeatureOff name="Conversation memory" setting="MEMORY_ENABLED=true">
        Each execution stands alone and remembers nothing of the others.
      </FeatureOff>
    );
  }
  return (
    <>
      <Loaded
        query={conversations}
        isEmpty={(all) => all.length === 0}
        empty={
          <Empty title="No conversation yet">
            Choose &ldquo;Start a new conversation&rdquo; in the settings of the objective, and the next ones can build on its results.
          </Empty>
        }
      >
        {(all) => (
          <ul aria-label="Conversations">
            {all.map((conversation) => {
              const count = runs?.filter((run) => run.conversation_id === conversation.id).length ?? 0;
              return (
                <li key={conversation.id} className={cn("flex items-start gap-2 border-b border-line", conversation.id === selected && "bg-ivory/[0.05]")}>
                  <Link
                    href={`/workspace?conversation=${conversation.id}`}
                    aria-current={conversation.id === selected ? "true" : undefined}
                    className="flex min-w-0 flex-1 gap-3 px-2 py-3.5 hover:bg-ivory/[0.03]"
                  >
                    <MessagesSquare className="mt-1 size-4 shrink-0 text-ivory-mute" aria-hidden="true" />
                    <span className="min-w-0">
                      <span className="line-clamp-2">{conversationTitle(conversation, runs)}</span>
                      <span className="mt-0.5 block text-sm text-ivory-mute">
                        {count > 0 && `${plural(count, "recent execution")}, `}last used {formatAgo(conversation.updated_at, now)}
                        {conversation.has_image_history && ", with images"}
                      </span>
                    </span>
                  </Link>
                  {canWrite && (
                    <Button variant="ghost" size="icon" className="mt-2.5" aria-label="Delete this conversation" onClick={() => asked.show(conversation)}>
                      <Trash2 className="size-4" />
                    </Button>
                  )}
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
        title="Delete this conversation?"
        description="Its messages, and the images given to its executions, are deleted for everybody in this workspace. The executions themselves stay in the history."
        confirm="Delete conversation"
        busy={remove.isPending}
        error={remove.error?.message}
        onConfirm={() =>
          asked.subject &&
          remove.mutate(asked.subject.id, {
            onSuccess: () => {
              asked.setOpen(false);
              onDeleted?.(asked.subject!.id);
              toast.good("Conversation deleted");
            },
          })
        }
      />
    </>
  );
}
