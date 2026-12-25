"use client";

import { CircleCheck, CircleDashed } from "lucide-react";
import { AgentGlyph } from "@/components/agents/glyph";
import { Loaded } from "@/components/ui/feedback";
import { Facts, Section } from "@/components/ui/surface";
import { RISK_SHORT } from "@/features/approvals/approval-row";
import { useTools, useWorkspace } from "@/lib/api/queries";
import { agentLabel, humanize, plural } from "@/lib/format";
import { cn } from "@/lib/utils";

/** What each permission of the backend is for. One it adds later is shown by its own name. */
const ABOUT: Record<string, string> = {
  "runs:read": "See executions, their steps and results",
  "runs:write": "Start, cancel and resume executions",
  "conversations:read": "Read conversations",
  "conversations:write": "Start and delete conversations",
  "documents:read": "See and search documents",
  "documents:write": "Upload and delete documents",
  "attachments:read": "See images",
  "attachments:write": "Upload and delete images",
  "tools:read": "See tools and requests for approval",
  "approvals:decide": "Approve or deny tool calls",
  "audit:read": "Read the audit log",
  "usage:read": "See model usage and cost",
  "agents:read": "See how agents are registered",
  "agents:manage": "Suspend and reinstate agents",
};
/** Newer backends have these. Not listed as missing where they may not exist. */
const NEWER = ["agents:read", "agents:manage"];

export function Permissions() {
  const workspace = useWorkspace();
  const tools = useTools();
  return (
    <div className="space-y-10">
      <Loaded query={workspace}>
        {({ principal, features }) => {
          const names = [
            ...new Set([...Object.keys(ABOUT).filter((n) => !NEWER.includes(n) || principal.permissions.includes(n)), ...principal.permissions]),
          ];
          return (
            <>
              <div className="grid gap-10 lg:grid-cols-[20rem_1fr]">
                <div>
                  <h2 className="mb-4 text-lg font-medium">Your key</h2>
                  <Facts
                    items={[
                      ["Name", principal.name],
                      ["Role", humanize(principal.role)],
                      ["Workspace", principal.tenant_id ?? "None chosen"],
                      ["Signed in with", principal.auth_mode === "shared_key" ? "The key everybody shares" : "A key of your own"],
                    ]}
                  />
                  {principal.auth_mode === "shared_key" && (
                    <p className="mt-4 text-sm text-amber">
                      A shared key has every permission, and the audit log cannot tell who used it. Use keys per person outside development.
                    </p>
                  )}
                  <p className="mt-4 text-sm text-ivory-mute">
                    Keys and roles are managed on the server, on the command line. The backend checks every permission again on each request.
                  </p>
                </div>
                <div>
                  <h2 className="mb-4 text-lg font-medium">What your role allows</h2>
                  <ul className="grid gap-x-8 gap-y-2.5 sm:grid-cols-2">
                    {names.map((name) => {
                      const has = principal.permissions.includes(name);
                      const Icon = has ? CircleCheck : CircleDashed;
                      return (
                        <li key={name} className={cn("flex gap-2.5", !has && "text-ivory-mute")}>
                          <Icon className={cn("mt-1 size-4 shrink-0", has && "text-lime")} aria-hidden="true" />
                          <span>
                            {ABOUT[name] ?? humanize(name)}
                            <span className="sr-only">{has ? " (allowed)" : " (not allowed)"}</span>
                          </span>
                        </li>
                      );
                    })}
                  </ul>
                </div>
              </div>
              <Section title="Which agent may use which tool" description="Set by the operator in the tools file. Calls outside of it are refused and recorded.">
                {!features.tools ? (
                  <p className="text-ivory-soft">Tools are turned off on this server.</p>
                ) : (
                  <Loaded query={tools} isEmpty={(all) => all.length === 0} empty={<p className="text-ivory-soft">No tool is configured.</p>}>
                    {(all) => (
                      <ul>
                        {all.map((tool) => (
                          <li key={tool.name} className="grid gap-x-8 gap-y-2 border-b border-line py-4 md:grid-cols-[1fr_16rem_12rem]">
                            <div className="min-w-0">
                              <p className="font-medium">{tool.name}</p>
                              {tool.description && <p className="text-sm text-ivory-soft">{tool.description}</p>}
                            </div>
                            <p className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm" aria-label={`Used by ${plural(tool.agents.length, "agent")}`}>
                              {tool.agents.length === 0 && <span className="text-ivory-mute">No agent</span>}
                              {tool.agents.map((agent) => (
                                <span key={agent} className="flex items-center gap-1.5">
                                  <AgentGlyph name={agent} className="size-4" />
                                  {agentLabel(agent)}
                                </span>
                              ))}
                            </p>
                            <p className="text-sm">
                              <span className={tool.requires_approval ? "text-amber" : "text-ivory-soft"}>
                                {tool.requires_approval ? "A person approves" : "Used without asking"}
                              </span>
                              <span className="block text-ivory-mute">
                                {tool.risk ? (RISK_SHORT[tool.risk] ?? humanize(tool.risk)) : humanize(tool.access)}
                              </span>
                            </p>
                          </li>
                        ))}
                      </ul>
                    )}
                  </Loaded>
                )}
              </Section>
            </>
          );
        }}
      </Loaded>
    </div>
  );
}
