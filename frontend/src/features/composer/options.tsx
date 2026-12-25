"use client";

import { SlidersHorizontal } from "lucide-react";
import { Popover } from "radix-ui";
import { Field, Select } from "@/components/ui/field";
import { Facts } from "@/components/ui/surface";
import { useConversations, useWorkspace } from "@/lib/api/queries";
import { agentLabel, formatDateTime, formatDuration, formatNumber, modelName, shortId } from "@/lib/format";
import { useComposer } from "@/stores/composer";

/**
 * How the next execution will run. Only what the backend accepts can be
 * changed: the models and limits are the server's, and are shown as such.
 */
export function ComposerOptions() {
  const { data: workspace } = useWorkspace();
  const conversations = useConversations();
  const draft = useComposer();
  const agents = (workspace?.agents ?? []).filter((agent) => !agent.system && agent.available);
  const chosen = draft.agent ? agents.find((a) => a.name === draft.agent) : null;
  const models = chosen ? chosen.models : (workspace?.default_models ?? []);
  const limits = workspace?.limits;
  const listed = conversations.data ?? [];

  return (
    <Popover.Root>
      <Popover.Trigger asChild>
        <button
          type="button"
          aria-label="Execution settings"
          className="mb-1 grid size-11 shrink-0 place-items-center rounded-full hover:bg-ink/[0.08]"
        >
          <SlidersHorizontal className="size-5" strokeWidth={1.8} />
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          align="end"
          sideOffset={14}
          collisionPadding={12}
          aria-label="Execution settings"
          className="z-50 max-h-[75dvh] w-[min(24rem,calc(100vw-1.5rem))] space-y-5 overflow-y-auto rounded-panel border border-line-strong bg-ink-raised p-5 text-ivory shadow-lift"
        >
          <Field id="option-agent" label="Who does the work" hint={chosen?.description ?? "The Planner splits the objective and picks the agents."}>
            {(field) => (
              <Select {...field} value={draft.agent ?? ""} onChange={(e) => draft.set({ agent: e.target.value || null })}>
                <option value="">The Planner decides</option>
                {agents.map((agent) => (
                  <option key={agent.name} value={agent.name}>
                    Only {agentLabel(agent.name)}
                  </option>
                ))}
              </Select>
            )}
          </Field>

          {workspace?.features.memory && (
            <Field id="option-conversation" label="Conversation" hint="A conversation remembers its earlier objectives and results.">
              {(field) => (
                <Select
                  {...field}
                  value={draft.conversation ?? ""}
                  onChange={(e) => draft.set({ conversation: e.target.value || null })}
                >
                  <option value="">None: this objective stands alone</option>
                  <option value="new">Start a new one</option>
                  {draft.conversation && draft.conversation !== "new" && !listed.some((c) => c.id === draft.conversation) && (
                    <option value={draft.conversation}>{shortId(draft.conversation)}</option>
                  )}
                  {listed.map((conversation) => (
                    <option key={conversation.id} value={conversation.id}>
                      {shortId(conversation.id)}, last used {formatDateTime(conversation.updated_at)}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          )}

          <div className="border-t border-line pt-4">
            <h3 className="mb-2.5 text-sm font-medium text-ivory-soft">Set by the server</h3>
            <Facts
              items={[
                ["Models", models.length > 0 ? models.map(modelName).join(", then ") : "–"],
                ...(limits
                  ? ([
                      ["Tasks", `Up to ${limits.max_plan_tasks}, ${limits.max_parallel_agents} at a time`],
                      ["Time", `Up to ${formatDuration(limits.run_timeout_seconds * 1000)}`],
                      ["Tokens", limits.run_max_tokens ? `Up to ${formatNumber(limits.run_max_tokens)}` : "No limit"],
                    ] as [string, string][])
                  : []),
              ]}
            />
            <p className="mt-3 text-sm text-ivory-mute">The backend does not take a model per execution.</p>
          </div>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
