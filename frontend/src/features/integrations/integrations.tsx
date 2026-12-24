"use client";

import { Page } from "@/components/shell/page";
import { Loaded } from "@/components/ui/feedback";
import { StatusMark, TONE_TEXT } from "@/components/ui/status";
import { Section } from "@/components/ui/surface";
import { RISK_SHORT } from "@/features/approvals/approval-row";
import { useTools, useWorkspace } from "@/lib/api/queries";
import type { Provider, Tool, Workspace } from "@/lib/api/schemas";
import { agentLabel, humanize, modelName } from "@/lib/format";
import type { StatusIcon, Tone } from "@/lib/status";
import { cn } from "@/lib/utils";

type State = { label: string; tone: Tone; icon: StatusIcon; about: string };

/**
 * What is known of a provider, from its configuration and the last call to its
 * models. The backend has no way to test a connection, so one that has not
 * been called is not said to be connected.
 */
export function providerState(provider: Provider): State {
  if (!provider.configured) {
    return { label: "Not configured", tone: "quiet", icon: "dash", about: "The server has no credentials for it." };
  }
  if (provider.models.length === 0) {
    return { label: "Not used", tone: "quiet", icon: "dot", about: "The server can call it, but no agent is set to use its models." };
  }
  // The backend does not follow the calls of embedding models: they say nothing either way.
  const followed = provider.models.filter((m) => m.circuit !== null || m.last_call !== null);
  const failing = followed.filter((m) => m.circuit === "open" || m.last_call === "failed");
  if (failing.length > 0 && failing.length === followed.length) {
    return { label: "Disconnected", tone: "bad", icon: "cross", about: "Its last call failed." };
  }
  if (failing.length > 0) {
    return { label: "Partly working", tone: "wait", icon: "warning", about: "The last call to some of its models failed." };
  }
  if (followed.some((m) => m.last_call === "ok")) {
    return { label: "Connected", tone: "good", icon: "check", about: "Its last call was answered." };
  }
  return { label: "Not called yet", tone: "wait", icon: "clock", about: "Configured. Nothing has used it since the server started." };
}

const NAMES: Record<string, string> = { openai: "OpenAI", anthropic: "Anthropic", google: "Google", ollama: "Ollama" };

export function Integrations() {
  const workspace = useWorkspace();
  return (
    <Page
      title="Integrations"
      lead="The models, tools and channels this server is connected to. They are set up on the server, so credentials never reach this page."
    >
      <Loaded query={workspace} rows={8}>
        {(data) => (
          <div className="space-y-14">
            <Section title="Model providers">
              <ul>
                {data.providers.map((provider) => (
                  <ProviderRow key={provider.name} provider={provider} />
                ))}
              </ul>
            </Section>
            <Tools on={data.features.tools} />
            <Channels features={data.features} />
            <Section title="Not supported" description="The backend has no way to do these yet, so this page does not offer them.">
              <ul className="space-y-2 text-ivory-soft">
                {[
                  "Adding, changing or removing a provider or a tool from the browser. An operator changes the server's settings.",
                  "Testing a connection. A provider's state comes from the last real call to it.",
                  "Other model providers, such as Azure OpenAI or Amazon Bedrock.",
                ].map((text) => (
                  <li key={text} className="flex gap-3">
                    <StatusMark icon="dash" className="mt-0.5 text-ivory-mute" />
                    {text}
                  </li>
                ))}
              </ul>
            </Section>
          </div>
        )}
      </Loaded>
    </Page>
  );
}

function StateLabel({ state }: { state: Pick<State, "label" | "tone" | "icon"> }) {
  return (
    <span className={cn("inline-flex items-center gap-1.5 whitespace-nowrap text-sm", TONE_TEXT[state.tone])}>
      <StatusMark icon={state.icon} />
      {state.label}
    </span>
  );
}

const CIRCUIT: Record<string, string> = {
  open: "Paused after repeated failures",
  half_open: "Being tried again",
};

function ProviderRow({ provider }: { provider: Provider }) {
  const state = providerState(provider);
  return (
    <li className="grid gap-x-10 gap-y-3 border-b border-line py-6 md:grid-cols-[14rem_1fr]">
      <div>
        <p className="text-lg">{NAMES[provider.name] ?? humanize(provider.name)}</p>
        <StateLabel state={state} />
        <p className="mt-1 text-sm text-ivory-mute">{state.about}</p>
      </div>
      {provider.models.length > 0 && (
        <ul className="min-w-0 space-y-3">
          {provider.models.map((model) => (
            <li key={model.ref} className="flex flex-wrap items-baseline justify-between gap-x-6">
              <span className="min-w-0">
                <span className="break-words">{modelName(model.ref)}</span>
                <span className="block text-sm text-ivory-mute">
                  Used by {model.used_by.map((name) => (name === "default" ? "agents without one of their own" : name === "embeddings" ? "document search" : agentLabel(name))).join(", ")}
                </span>
              </span>
              <span className={cn("text-sm", model.circuit === "open" || model.last_call === "failed" ? "text-danger" : "text-ivory-soft")}>
                {(model.circuit && CIRCUIT[model.circuit]) ??
                  (model.last_call === "ok"
                    ? "Last call answered"
                    : model.last_call === "failed"
                      ? "Last call failed"
                      : model.used_by.includes("embeddings")
                        ? "Calls are not tracked"
                        : "Not called yet")}
              </span>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

/** Tools by the connector they come from, those of startIN itself last. */
export function byConnector(tools: Tool[]): [string | null, Tool[]][] {
  const groups = new Map<string | null, Tool[]>();
  for (const tool of tools) groups.set(tool.connector, [...(groups.get(tool.connector) ?? []), tool]);
  return [...groups].sort(([a], [b]) => Number(a === null) - Number(b === null) || (a ?? "").localeCompare(b ?? ""));
}

function Tools({ on }: { on: boolean }) {
  const tools = useTools();
  return (
    <Section title="Tools" description={on ? "What agents can do outside startIN." : undefined}>
      {!on ? (
        <p className="text-ivory-soft">
          Turned off on this server. An operator turns tools on with <code className="font-mono text-sm text-ivory">TOOLS_ENABLED=true</code>.
        </p>
      ) : (
        <Loaded query={tools} isEmpty={(all) => all.length === 0} empty={<p className="text-ivory-soft">No connector is configured.</p>}>
          {(all) => (
            <ul>
              {byConnector(all).map(([connector, own]) => (
                <li key={connector ?? ""} className="grid gap-x-10 gap-y-3 border-b border-line py-6 md:grid-cols-[14rem_1fr]">
                  <div>
                    <p className="text-lg">{connector ? humanize(connector) : "Built in"}</p>
                    <StateLabel state={{ label: "Configured", tone: "good", icon: "check" }} />
                    <p className="mt-1 text-sm text-ivory-mute">Whether it answers is seen when a tool runs.</p>
                  </div>
                  <ul className="space-y-3">
                    {own.map((tool) => (
                      <li key={tool.name}>
                        <p>{tool.name}</p>
                        <p className="text-sm text-ivory-mute">
                          {tool.description}
                          {tool.description && " "}
                          {tool.risk ? `${RISK_SHORT[tool.risk] ?? humanize(tool.risk)}. ` : ""}
                          {tool.requires_approval ? "A person approves each use." : "Used without asking."}
                        </p>
                      </li>
                    ))}
                  </ul>
                </li>
              ))}
            </ul>
          )}
        </Loaded>
      )}
    </Section>
  );
}

function Channels({ features }: { features: Workspace["features"] }) {
  const items = [
    {
      name: "Slack",
      on: features.slack,
      text: "Objectives by mentioning the app, and approvals with buttons, in Slack itself.",
    },
    {
      name: "Voice",
      on: features.voice,
      text: "The backend can transcribe recordings through its API. The Control Center does not record audio yet.",
    },
    {
      name: "Image input",
      on: features.image_input,
      text: "Objectives can come with images, for the agents whose models can see them.",
    },
  ];
  return (
    <Section title="Channels and inputs">
      <ul>
        {items.map((item) => (
          <li key={item.name} className="grid gap-x-10 gap-y-1 border-b border-line py-5 md:grid-cols-[14rem_1fr]">
            <div>
              <p className="text-lg">{item.name}</p>
              <StateLabel state={item.on ? { label: "Configured", tone: "good", icon: "check" } : { label: "Not configured", tone: "quiet", icon: "dash" }} />
            </div>
            <p className="text-ivory-soft">{item.text}</p>
          </li>
        ))}
      </ul>
    </Section>
  );
}
