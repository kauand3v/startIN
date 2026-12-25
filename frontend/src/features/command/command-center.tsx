"use client";

import { Minimize2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { Backdrop } from "@/components/shell/backdrop";
import { Logo } from "@/components/shell/logo";
import { ActivityList } from "@/components/execution/activity-list";
import { RunResult } from "@/components/execution/result";
import { Button } from "@/components/ui/button";
import { ErrorNote } from "@/components/ui/feedback";
import { Sheet, useDialogFor } from "@/components/ui/overlay";
import { ApprovalDialog } from "@/features/approvals/approval-dialog";
import { Composer } from "@/features/composer/composer";
import { focusComposer } from "@/features/palette/use-shortcuts";
import { useMediaQuery } from "@/hooks/use-media-query";
import type { Activity } from "@/lib/activity";
import { useApprovals, useDoubts, usePendingApprovals } from "@/lib/api/queries";
import type { Approval, Run } from "@/lib/api/schemas";
import { handoffs } from "@/lib/execution";
import { agentLabel, plural } from "@/lib/format";
import { useComposer } from "@/stores/composer";
import { toast } from "@/stores/toasts";
import { useUi } from "@/stores/ui";
import { ActivityPanel, ResizeHandle } from "./activity-panel";
import { AgentInspector } from "./agent-inspector";
import { FocusView } from "./focus-view";
import { Headline } from "./headline";
import { ModeSwitch } from "./mode-switch";
import { ProgressStrip } from "./progress-strip";
import { Stage, type AgentAction } from "./scene/stage";
import { useStage } from "./use-stage";

/**
 * The Command Center. Its three modes are three arrangements of the same
 * data: the execution on stage, the open agent and the draft in the composer
 * stay as they are when the mode changes.
 */
export function CommandCenter() {
  const router = useRouter();
  const stage = useStage();
  const mode = useUi((s) => s.mode);
  const setMode = useUi((s) => s.setMode);
  const panelWidth = useUi((s) => s.panelWidth);
  const wide = useMediaQuery("(min-width: 1180px)", true);
  const short = useMediaQuery("(max-height: 799px)", false);
  const [agent, setAgent] = useState<string | null>(null);
  const [resultOpen, setResultOpen] = useState(false);
  const review = useDialogFor<Approval>();
  const pending = usePendingApprovals();
  const doubts = useDoubts();
  // The dialog shows the request as it is now, not as it was when it was opened.
  const reviewed = useApprovals().data?.find((a) => a.id === review.subject?.id) ?? review.subject;

  const onStarted = (run: Run) => stage.select(run.id);
  const onPick = (item: Activity) => {
    const approval = item.approvalId && stage.approvals.find((a) => a.id === item.approvalId);
    if (approval) review.show(approval);
    else setAgent(item.who);
  };
  const delegate = (name: string) => {
    const known = stage.agents?.find((a) => a.name === name);
    if (!known || known.system) {
      toast.info(`${known ? "This agent" : "It"} takes part in every execution`, "It cannot be given an objective of its own.");
      return;
    }
    if (!known.available) {
      toast.info(`${agentLabel(name)} gets no work now`, "Its profile says why.");
      return;
    }
    useComposer.getState().set({ agent: name });
    setAgent(null);
    if (mode === "focus") setMode("command");
    setTimeout(focusComposer, 60);
  };
  const actions: AgentAction[] = [
    { label: "What it is doing", run: setAgent },
    { label: "Give it an objective", run: delegate },
    { label: "Profile and history", run: (name) => router.push(`/agents/${encodeURIComponent(name)}`) },
  ];

  const links = useMemo(() => handoffs(stage.run), [stage.run]);
  const progress = stage.progress?.percent == null ? null : stage.progress.percent / 100;
  const scene = (className: string) => (
    <Stage
      states={stage.states}
      handoffs={links}
      progress={progress}
      mode={mode === "immersive" ? "immersive" : "command"}
      selected={agent}
      onSelect={setAgent}
      actions={actions}
      className={className}
    />
  );
  const missing = stage.id !== null && !stage.run && stage.runQuery.error && (
    <ErrorNote
      error={stage.runQuery.error}
      title="This execution cannot be shown"
      retry={() => void stage.runQuery.refetch()}
      className="pointer-events-auto max-w-xs py-2"
    />
  );

  return (
    <>
      {mode === "focus" && <FocusView stage={stage} onReview={review.show} onStarted={onStarted} />}

      {mode === "immersive" && (
        <div className="relative isolate h-full overflow-hidden" data-mode="immersive">
          <Backdrop />
          {scene("h-full w-full")}
          <div className="pointer-events-none absolute inset-0 z-10 flex flex-col justify-between p-5 sm:p-8">
            <div className="flex items-start justify-between gap-6">
              <div className="space-y-6">
                <Logo />
                {missing || (stage.run && <div className="max-sm:hidden"><Headline stage={stage} compact /></div>)}
              </div>
              <div className="pointer-events-auto flex flex-wrap-reverse items-center justify-end gap-2">
                {pending.length > 0 && (
                  <Button variant="ivory" size="sm" onClick={() => review.show(pending[0]!)}>
                    {plural(pending.length, "approval")} waiting
                  </Button>
                )}
                {doubts.length > 0 && (
                  <Button variant="ivory" size="sm" onClick={() => router.push("/governance")}>
                    {plural(doubts.length, "action")} to check
                  </Button>
                )}
                <ModeSwitch />
                <Button size="icon" aria-label="Leave the immersive view" onClick={() => setMode("command")}>
                  <Minimize2 className="size-4" />
                </Button>
              </div>
            </div>
            <div className="flex flex-col gap-4">
              <div className="flex items-end justify-between gap-6">
                <ProgressStrip stage={stage} onResult={() => setResultOpen(true)} className="pointer-events-auto" />
                {stage.activity.length > 0 && (
                  <div className="pointer-events-auto hidden w-80 rounded-panel border border-line bg-ink-panel/90 px-4 py-2 md:block">
                    <ActivityList items={stage.activity.slice(0, short ? 1 : 3)} onPick={onPick} label="Latest activity" />
                  </div>
                )}
              </div>
              <Composer onStarted={onStarted} className="pointer-events-auto mx-auto w-full max-w-4xl" />
            </div>
          </div>
        </div>
      )}

      {mode === "command" && (
        <div className="flex min-h-full flex-col desk:h-full" data-mode="command">
          <div className="flex min-h-0 flex-1 max-desk:flex-col">
            <div className="relative isolate flex flex-1 flex-col overflow-hidden desk:min-h-[34rem]">
              <Backdrop />
              <div className="pointer-events-none z-10 flex items-start justify-between gap-4 p-5 sm:px-7 desk:absolute desk:inset-x-0 desk:top-0">
                {missing || <Headline stage={stage} />}
                <ModeSwitch className="pointer-events-auto bg-ink/90 max-sm:hidden" />
              </div>
              {scene("min-h-[34rem] w-full flex-1 max-sm:min-h-[38rem] desk:h-full desk:min-h-[30rem]")}
              <ProgressStrip
                stage={stage}
                onResult={() => setResultOpen(true)}
                className="z-10 m-5 sm:mx-7 desk:absolute desk:bottom-0 desk:left-0 desk:mb-5"
              />
            </div>
            <ResizeHandle />
            <aside
              aria-label="Activity and approvals"
              className="shrink-0 border-line bg-ink-side/95 max-desk:border-t"
              style={wide ? { width: panelWidth } : undefined}
            >
              <ActivityPanel stage={stage} onPick={onPick} onReview={review.show} />
            </aside>
          </div>
          <div className="sticky bottom-0 z-20 border-t border-line bg-ink-side px-4 py-4 sm:px-7">
            <Composer onStarted={onStarted} />
          </div>
        </div>
      )}

      <AgentInspector name={agent} stage={stage} onClose={() => setAgent(null)} onDelegate={delegate} />
      <ApprovalDialog approval={reviewed} open={review.open} onOpenChange={review.setOpen} />
      <Sheet
        open={resultOpen && stage.run !== undefined}
        onOpenChange={setResultOpen}
        title="Result"
        description={stage.run?.objective}
        className="max-w-3xl"
      >
        {stage.run && <RunResult run={stage.run} />}
      </Sheet>
    </>
  );
}
