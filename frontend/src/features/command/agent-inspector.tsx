"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { AgentGlyph } from "@/components/agents/glyph";
import { Block, TaskDetail } from "@/components/execution/task-detail";
import { Button } from "@/components/ui/button";
import { Sheet } from "@/components/ui/overlay";
import { Status } from "@/components/ui/status";
import { useTools } from "@/lib/api/queries";
import { agentLabel, modelName } from "@/lib/format";
import { handoffs } from "@/lib/execution";
import { ReviewNote } from "@/components/execution/result";
import type { StageData } from "./use-stage";

/** An agent, seen from the execution on stage: what it is, what it did here and with whom. */
export function AgentInspector({
  name,
  stage,
  onClose,
  onDelegate,
}: {
  name: string | null;
  stage: StageData;
  onClose: () => void;
  onDelegate: (name: string) => void;
}) {
  const agent = stage.agents?.find((a) => a.name === name);
  const state = name ? stage.states.get(name) : undefined;
  const tools = useTools().data?.filter((tool) => name && tool.agents.includes(name)) ?? [];
  const links = handoffs(stage.run);
  const receives = links.filter((l) => l.to === name).map((l) => l.from);
  const gives = links.filter((l) => l.from === name).map((l) => l.to);

  return (
    <Sheet
      open={name !== null}
      onOpenChange={(open) => !open && onClose()}
      title={name ? agentLabel(name) : ""}
      description={agent?.description ?? "This agent is not in the workspace any more."}
    >
      {name && state && (
        <div className="space-y-7">
          <div className="flex items-center gap-5">
            <AgentGlyph name={name} className="size-16" />
            <div className="space-y-1">
              <Status kind="agent" value={state.phase} />
              <p className="text-base">{state.line}</p>
            </div>
          </div>

          <div className="flex flex-wrap gap-2">
            {agent && !agent.system && agent.available && (
              <Button variant="ivory" size="sm" onClick={() => onDelegate(name)}>
                Give it an objective
              </Button>
            )}
            <Button asChild size="sm">
              <Link href={`/agents/${encodeURIComponent(name)}`}>
                Profile and history
                <ArrowRight className="size-3.5" aria-hidden="true" />
              </Link>
            </Button>
          </div>

          {(receives.length > 0 || gives.length > 0) && (
            <Block title="In this execution">
              <ul className="space-y-1.5 text-sm">
                {receives.length > 0 && <Relation label="Receives work from" names={receives} />}
                {gives.length > 0 && <Relation label="Hands work to" names={gives} />}
              </ul>
            </Block>
          )}

          {name === "reviewer" && stage.run && <ReviewNote run={stage.run} />}

          {state.tasks.map((task) => (
            <section key={task.id} aria-label={`Task: ${task.instruction.slice(0, 80)}`} className="border-t border-line pt-5">
              <TaskDetail task={task} tasks={stage.run?.tasks ?? []} />
            </section>
          ))}
          {stage.run && state.tasks.length === 0 && !agent?.system && (
            <p className="text-sm text-ivory-soft">It has no task in the execution on stage.</p>
          )}

          <Block title="Models, first choice first">
            <p className="text-sm">
              {agent?.models.length ? agent.models.map(modelName).join(", then ") : "It works by fixed rules, without a model."}
            </p>
          </Block>
          {tools.length > 0 && (
            <Block title="Tools it may use">
              <ul className="space-y-1.5 text-sm">
                {tools.map((tool) => (
                  <li key={tool.name} className="flex justify-between gap-4">
                    <span>{tool.name}</span>
                    <span className="text-ivory-mute">{tool.requires_approval ? "Asks for approval" : "Runs on its own"}</span>
                  </li>
                ))}
              </ul>
            </Block>
          )}
        </div>
      )}
    </Sheet>
  );
}

function Relation({ label, names }: { label: string; names: string[] }) {
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <span className="text-ivory-mute">{label}</span>
      {names.map((name) => (
        <span key={name} className="flex items-center gap-1.5">
          <AgentGlyph name={name} className="size-4" />
          {agentLabel(name)}
        </span>
      ))}
    </li>
  );
}
