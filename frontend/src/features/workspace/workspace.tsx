"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef } from "react";
import { Page } from "@/components/shell/page";
import { Button } from "@/components/ui/button";
import { Empty, Loaded } from "@/components/ui/feedback";
import { Markdown } from "@/components/ui/markdown";
import { Status } from "@/components/ui/status";
import { Tabs } from "@/components/ui/surface";
import { Composer } from "@/features/composer/composer";
import { useNow } from "@/hooks/use-now";
import { useQueryState } from "@/hooks/use-query-state";
import { useCan, useConversation, useConversations, useRuns } from "@/lib/api/queries";
import type { ConversationDetail } from "@/lib/api/schemas";
import { isTerminal } from "@/lib/execution";
import { formatAgo, formatFull } from "@/lib/format";
import { useComposer } from "@/stores/composer";
import { Conversations } from "./conversations";
import { Images } from "./images";

export function Workspace() {
  const [tab, setTab] = useQueryState("tab", "conversations");
  const [conversation, setConversation] = useQueryState("conversation");
  const any = (useConversations().data?.length ?? 0) > 0;
  return (
    <Page title="Workspace" lead="Conversations that carry on from one objective to the next, and the images given to them." wide>
      <Tabs
        label="Workspace"
        value={tab}
        onChange={setTab}
        tabs={[
          {
            value: "conversations",
            label: "Conversations",
            content: (
              <div className="grid gap-x-12 gap-y-10 lg:grid-cols-[22rem_1fr]">
                <div className={conversation ? "max-lg:hidden" : undefined}>
                  <Conversations selected={conversation} onDeleted={(id) => id === conversation && setConversation(null)} />
                </div>
                {conversation ? (
                  <Thread key={conversation} id={conversation} onBack={() => setConversation(null)} />
                ) : (
                  any && <p className="text-ivory-mute max-lg:hidden">Choose a conversation to read it and go on with it.</p>
                )}
              </div>
            ),
          },
          { value: "images", label: "Images", content: <Images /> },
        ]}
      />
    </Page>
  );
}

function Thread({ id, onBack }: { id: string; onBack: () => void }) {
  const query = useConversation(id);
  return (
    <div className="min-w-0 max-w-3xl">
      <Button size="sm" variant="ghost" onClick={onBack} className="mb-4 lg:hidden">
        All conversations
      </Button>
      <Loaded query={query}>{(conversation) => <Messages conversation={conversation} />}</Loaded>
    </div>
  );
}

function Messages({ conversation }: { conversation: ConversationDetail }) {
  const router = useRouter();
  const canRun = useCan("runs:write");
  const now = useNow(30_000);
  const runs = useRuns().data;
  const running = runs?.filter((run) => run.conversation_id === conversation.id && !isTerminal(run.status)) ?? [];
  const draft = useComposer();
  const { refetch } = useConversation(conversation.id);

  // What is written here goes on with this conversation.
  const { set } = draft;
  useEffect(() => set({ conversation: conversation.id }), [set, conversation.id]);

  // An execution that ended has added its result.
  const before = useRef(running.length);
  useEffect(() => {
    if (running.length < before.current) void refetch();
    before.current = running.length;
  }, [running.length, refetch]);

  return (
    <>
      {conversation.messages.length === 0 && running.length === 0 && (
        <Empty title="Nothing was said yet">The first objective and its result will be remembered here.</Empty>
      )}
      <ol className="space-y-8" aria-label="Messages">
        {conversation.messages.map((message) => (
          <li key={message.id}>
            <p className="mb-1.5 flex flex-wrap items-baseline gap-x-3 text-sm">
              <span className="font-medium">{message.role === "user" ? "Objective" : "Result"}</span>
              <span className="text-ivory-mute" title={formatFull(message.created_at)}>
                {formatAgo(message.created_at, now)}
              </span>
              {message.run_id && message.role !== "user" && (
                <Link href={`/executions/${message.run_id}`} className="text-lime underline underline-offset-2">
                  See how it was done
                </Link>
              )}
            </p>
            {message.role === "user" ? (
              <p className="whitespace-pre-wrap break-words text-lg">{message.content}</p>
            ) : (
              <div className="border-l-2 border-line-strong pl-4">
                <Markdown text={message.content} citations={message.citations} />
              </div>
            )}
          </li>
        ))}
        {running.map((run) => (
          <li key={run.id}>
            <p className="text-lg">{run.objective}</p>
            <p className="mt-1 flex items-center gap-4 text-sm">
              <Status kind="run" value={run.status} />
              <Link href={`/?run=${run.id}`} className="text-lime underline underline-offset-2">
                Follow it
              </Link>
            </p>
          </li>
        ))}
      </ol>
      {canRun && (
        <div className="mt-10">
          <Composer onStarted={(run) => router.push(`/?run=${run.id}`)} />
        </div>
      )}
    </>
  );
}
