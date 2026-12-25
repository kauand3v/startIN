"use client";

import { Copy, Layers, MoreHorizontal, Search, SquareArrowOutUpRight, Waypoints } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { Elapsed } from "@/components/execution/progress";
import { Page } from "@/components/shell/page";
import { Button } from "@/components/ui/button";
import { Empty, Loaded } from "@/components/ui/feedback";
import { Input, Segmented } from "@/components/ui/field";
import { Menu, MenuItem, WithContextMenu, type MenuAction } from "@/components/ui/overlay";
import { Status } from "@/components/ui/status";
import { useNow } from "@/hooks/use-now";
import { useQueryState } from "@/hooks/use-query-state";
import { RUNS_LIMIT, useRuns, useSelf } from "@/lib/api/queries";
import type { RunSummary } from "@/lib/api/schemas";
import { isTerminal } from "@/lib/execution";
import { actorLabel, formatAgo, formatFull, shortId } from "@/lib/format";
import { toast } from "@/stores/toasts";

const FILTERS = [
  { value: "all", label: "All" },
  { value: "active", label: "In progress" },
  { value: "completed", label: "Completed" },
  { value: "failed", label: "Failed" },
  { value: "cancelled", label: "Cancelled" },
] as const;
type Filter = (typeof FILTERS)[number]["value"];

export function matches(run: RunSummary, filter: Filter, text: string): boolean {
  if (filter === "active" ? isTerminal(run.status) : filter !== "all" && run.status !== filter) return false;
  const wanted = text.trim().toLowerCase();
  return !wanted || [run.objective, run.id, run.created_by ?? ""].some((value) => value.toLowerCase().includes(wanted));
}

export function Executions() {
  const runs = useRuns();
  const [filter, setFilter] = useQueryState("status", "all");
  const [text, setText] = useState("");
  const now = useNow(30_000);
  const shown = useMemo(
    () => (runs.data ?? []).filter((run) => matches(run, filter as Filter, text)),
    [runs.data, filter, text],
  );

  return (
    <Page
      title="Executions"
      lead="Every objective this workspace was given, and what came of it."
      actions={
        <Button asChild variant="ivory">
          <Link href="/">New objective</Link>
        </Button>
      }
    >
      <div className="mb-5 flex flex-wrap items-center gap-3">
        <div className="max-w-full overflow-x-auto">
          <Segmented label="Status" value={filter as Filter} onChange={setFilter} options={[...FILTERS]} />
        </div>
        <label className="relative w-full sm:ml-auto sm:w-72">
          <span className="sr-only">Search executions</span>
          <Search className="pointer-events-none absolute left-3 top-3 size-4 text-ivory-mute" aria-hidden="true" />
          <Input
            type="search"
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder="Objective, id or key"
            className="pl-9"
          />
        </label>
      </div>
      <Loaded
        query={runs}
        rows={8}
        isEmpty={(all) => all.length === 0}
        empty={
          <Empty
            title="Nothing was run yet"
            action={
              <Button asChild variant="ivory">
                <Link href="/">Write the first objective</Link>
              </Button>
            }
          >
            Write what you would like to accomplish, and follow it here from its plan to its result.
          </Empty>
        }
      >
        {(all) =>
          shown.length === 0 ? (
            <Empty
              title="No execution matches"
              action={
                <Button
                  onClick={() => {
                    setText("");
                    setFilter(null);
                  }}
                >
                  Clear the filters
                </Button>
              }
            />
          ) : (
            <>
              <div role="table" aria-label="Executions" className="text-sm">
                <div role="row" className="hidden grid-cols-[1fr_10rem_7rem_6rem_2.5rem] gap-4 border-b border-line pb-2 text-xs text-ivory-mute md:grid">
                  <span role="columnheader">Objective</span>
                  <span role="columnheader">Status</span>
                  <span role="columnheader">Started</span>
                  <span role="columnheader">Took</span>
                  <span role="columnheader">
                    <span className="sr-only">Actions</span>
                  </span>
                </div>
                {shown.map((run) => (
                  <Row key={run.id} run={run} now={now} />
                ))}
              </div>
              <p className="mt-5 text-sm text-ivory-mute">
                {shown.length === all.length ? `${all.length} executions` : `${shown.length} of ${all.length} executions`}
                {all.length >= RUNS_LIMIT && `. The backend lists the latest ${RUNS_LIMIT} only.`}
              </p>
            </>
          )
        }
      </Loaded>
    </Page>
  );
}

function Row({ run, now }: { run: RunSummary; now: number }) {
  const router = useRouter();
  const self = useSelf();
  const actions: MenuAction[] = [
    { label: "Open", icon: <SquareArrowOutUpRight className="size-4" />, onSelect: () => router.push(`/executions/${run.id}`) },
    { label: "Show in the Command Center", icon: <Layers className="size-4" />, onSelect: () => router.push(`/?run=${run.id}`) },
    { label: "Show the graph", icon: <Waypoints className="size-4" />, onSelect: () => router.push(`/orchestration?run=${run.id}`) },
    {
      label: "Copy the id",
      icon: <Copy className="size-4" />,
      onSelect: () =>
        void navigator.clipboard.writeText(run.id).then(
          () => toast.good("Copied the id"),
          () => toast.bad("The browser did not allow copying"),
        ),
    },
  ];
  return (
    <WithContextMenu actions={actions}>
      <div
        role="row"
        className="relative grid grid-cols-[1fr_2.5rem] items-center gap-x-4 gap-y-1 border-b border-line py-3.5 transition-colors hover:bg-ivory/[0.03] md:grid-cols-[1fr_10rem_7rem_6rem_2.5rem]"
      >
        <div role="cell" className="min-w-0">
          <Link
            href={`/executions/${run.id}`}
            className="line-clamp-2 text-base after:absolute after:inset-0 after:content-['']"
          >
            {run.objective}
          </Link>
          <p className="mt-0.5 text-xs text-ivory-mute">
            {shortId(run.id)}
            {run.created_by && `, by ${actorLabel(run.created_by, self)}`}
            {run.resumed_from && ", resumed"}
          </p>
        </div>
        <div role="cell" className="max-md:col-start-1">
          <Status kind="run" value={run.status} />
        </div>
        <div role="cell" className="text-ivory-soft max-md:hidden" title={formatFull(run.created_at)}>
          {formatAgo(run.created_at, now)}
        </div>
        <div role="cell" className="tabular text-ivory-soft max-md:hidden">
          <Elapsed item={run} over={isTerminal(run.status)} />
        </div>
        <div role="cell" className="relative z-10 max-md:col-start-2 max-md:row-start-1">
          <Menu
            trigger={
              <Button variant="ghost" size="icon" aria-label={`Actions for ${run.objective.slice(0, 60)}`}>
                <MoreHorizontal className="size-4" />
              </Button>
            }
          >
            {actions.map((action) => (
              <MenuItem key={action.label} onSelect={action.onSelect}>
                {action.icon}
                {action.label}
              </MenuItem>
            ))}
          </Menu>
        </div>
      </div>
    </WithContextMenu>
  );
}
