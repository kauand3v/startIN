"use client";

import { Search } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { AgentGlyph } from "@/components/agents/glyph";
import { Page } from "@/components/shell/page";
import { Empty, Loaded } from "@/components/ui/feedback";
import { Input, Segmented } from "@/components/ui/field";
import { Status } from "@/components/ui/status";
import { HISTORY, recordOf, useAgentWork } from "@/hooks/use-agent-work";
import { useRegistry, useWorkspace } from "@/lib/api/queries";
import { agentLabel, modelName, plural } from "@/lib/format";
import { cn } from "@/lib/utils";

type Filter = "all" | "tasks" | "system" | "busy";

export function Agents() {
  const workspace = useWorkspace();
  const work = useAgentWork();
  const registry = useRegistry().data;
  const [text, setText] = useState("");
  const [filter, setFilter] = useState<Filter>("all");

  return (
    <Page title="Agents" lead="Who does the work. Each one has its own instructions, models and tools, set by whoever runs this server.">
      <div className="mb-8 flex flex-wrap items-center gap-3">
        <div className="max-w-full overflow-x-auto">
          <Segmented
            label="Which agents"
            value={filter}
            onChange={setFilter}
            options={[
              { value: "all", label: "All" },
              { value: "tasks", label: "Take tasks" },
              { value: "system", label: "Part of every execution" },
              { value: "busy", label: "Busy now" },
            ]}
          />
        </div>
        <label className="relative w-full sm:ml-auto sm:w-72">
          <span className="sr-only">Search agents</span>
          <Search className="pointer-events-none absolute left-3 top-3 size-4 text-ivory-mute" aria-hidden="true" />
          <Input type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder="Name, role or model" className="pl-9" />
        </label>
      </div>
      <Loaded query={workspace} rows={6}>
        {({ agents }) => {
          const wanted = text.trim().toLowerCase();
          const shown = agents.filter((agent) => {
            const busy = work.now.get(agent.name)?.runId;
            if (filter === "tasks" ? agent.system : filter === "system" ? !agent.system : filter === "busy" && !busy) return false;
            return !wanted || [agent.name, agent.description, ...agent.models].some((v) => v.toLowerCase().includes(wanted));
          });
          if (shown.length === 0) {
            return (
              <Empty title={filter === "busy" && !wanted ? "Nobody is busy" : "No agent matches"}>
                {filter === "busy" && !wanted && "Agents work while an execution is in progress."}
              </Empty>
            );
          }
          return (
            <ul className="grid gap-x-12 md:grid-cols-2">
              {shown.map((agent) => {
                const now = work.now.get(agent.name);
                const record = recordOf(agent.name, work.runs);
                const entry = registry?.find((r) => r.name === agent.name);
                return (
                  <li key={agent.name} className="border-t border-line">
                    <Link href={`/agents/${agent.name}`} className="group flex h-full gap-5 py-7">
                      <AgentGlyph
                        name={agent.name}
                        className={cn("size-16 transition-transform duration-500 ease-out group-hover:-rotate-6 group-hover:scale-105", !now?.runId && "opacity-85")}
                      />
                      <span className="min-w-0 flex-1">
                        <span className="flex flex-wrap items-center gap-x-4 gap-y-1">
                          <span className="text-xl">{agentLabel(agent.name)}</span>
                          {entry && entry.status !== "active" ? (
                            <Status kind="registry" value={entry.status} />
                          ) : (
                            <Status kind="agent" value={now?.phase ?? "idle"} />
                          )}
                        </span>
                        <span className="mt-1.5 block text-base text-ivory-soft">{agent.description}</span>
                        <span className="mt-3 block text-sm text-ivory-mute">
                          {agent.models.length ? modelName(agent.models[0]!) : "Uses no model"}
                          {!agent.system && !work.isPending && record.tasks.length > 0 && `, ${plural(record.tasks.length, "recent task")}`}
                        </span>
                      </span>
                    </Link>
                  </li>
                );
              })}
            </ul>
          );
        }}
      </Loaded>
      <p className="mt-10 text-sm text-ivory-mute">Recent tasks are those of the latest {HISTORY} executions.</p>
    </Page>
  );
}
