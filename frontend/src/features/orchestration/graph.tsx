"use client";

import {
  Background,
  BaseEdge,
  BackgroundVariant,
  Controls,
  Handle,
  MiniMap,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useNodesInitialized,
  useReactFlow,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
  type OnNodesChange,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Flag, ShieldQuestion } from "lucide-react";
import { memo, useCallback, useEffect, useMemo, useState } from "react";
import { AgentGlyph } from "@/components/agents/glyph";
import { Status } from "@/components/ui/status";
import { Elapsed } from "@/components/execution/progress";
import { useReducedMotion } from "@/hooks/use-reduced-motion";
import type { Approval, Run } from "@/lib/api/schemas";
import { isTaskOver } from "@/lib/execution";
import { agentLabel } from "@/lib/format";
import { buildGraph, lineage, NODE_WIDTH, type GraphEdge, type GraphNode } from "@/lib/graph";
import type { StatusKind } from "@/lib/status";
import { cn } from "@/lib/utils";

type FlowNode = Node<{ item: GraphNode; dimmed: boolean }, "item">;

const KIND: Record<GraphNode["kind"], StatusKind> = {
  planner: "task",
  task: "task",
  reviewer: "task",
  approval: "approval",
  result: "run",
};

const handle = "!size-1.5 !border-0 !bg-ivory-mute";

const Item = memo(function Item({ data, selected }: NodeProps<FlowNode>) {
  const { item, dimmed } = data;
  const small = item.kind === "approval";
  const name =
    item.kind === "result" ? "Result" : item.kind === "approval" ? item.title : agentLabel(item.agent ?? "");
  return (
    <div
      className={cn(
        "relative border bg-ink-raised text-left shadow-lift transition-[opacity,border-color] duration-300",
        small ? "w-[11.5rem] rounded-lg px-3 py-2" : "h-[12.25rem] w-[12.5rem] rounded-panel p-3.5",
        item.kind === "result" && "bg-ivory text-ink",
        item.status === "running" && "border-lime/70",
        item.status === "failed" && "border-danger/70",
        item.kind === "approval" && item.status === "pending" && "border-amber/70",
        selected ? "border-lime ring-1 ring-lime" : "border-line-strong",
        dimmed && "opacity-30",
      )}
    >
      {item.kind !== "planner" && <Handle type="target" position={small ? Position.Top : Position.Left} className={handle} isConnectable={false} />}
      <div className="flex items-center gap-2">
        {item.kind === "result" ? (
          <Flag className="size-4 shrink-0" aria-hidden="true" />
        ) : small ? (
          <ShieldQuestion className="size-4 shrink-0 text-amber" aria-hidden="true" />
        ) : (
          <AgentGlyph name={item.agent ?? ""} />
        )}
        <span className={cn("truncate font-medium", small ? "text-sm" : "text-base")}>{name}</span>
        {item.task && !small && (
          <span className="ml-auto text-xs text-ivory-mute">
            {item.task.started_at && <Elapsed item={item.task} over={isTaskOver(item.task.status)} />}
          </span>
        )}
      </div>
      {!small && (
        <p className={cn("mt-1.5 line-clamp-4 text-[1.1rem] leading-snug", item.kind === "result" ? "text-ink/80" : "text-ivory-soft")}>{item.title}</p>
      )}
      {item.kind !== "result" && <Status kind={KIND[item.kind]} value={item.status} className={small ? "mt-1.5 text-xs" : "absolute bottom-3.5 text-base"} />}
      {item.kind === "result" && <p className="absolute bottom-3.5 text-base font-medium">{item.status === "completed" ? "Completed" : item.status === "failed" ? "Failed" : "Cancelled"}</p>}
      {item.kind !== "result" && item.kind !== "approval" && (
        <Handle type="source" position={Position.Right} className={handle} isConnectable={false} />
      )}
      {item.kind === "task" && (
        <Handle id="below" type="source" position={Position.Bottom} className="!size-px !border-0 !bg-transparent" isConnectable={false} />
      )}
    </div>
  );
});

const nodeTypes = { item: Item };

type FlowEdge = Edge<{ via: GraphEdge["via"] }, "line">;

const curve = (x: number, y: number, toX: number, toY: number) => {
  const mid = (x + toX) / 2;
  return `C${mid} ${y} ${mid} ${toY} ${toX} ${toY}`;
};

/** A line that goes around the tasks between its two ends. */
function Line({ sourceX, sourceY, targetX, targetY, data, style, sourcePosition }: EdgeProps<FlowEdge>) {
  if (sourcePosition === Position.Bottom) return <BaseEdge path={`M${sourceX} ${sourceY}L${targetX} ${targetY}`} style={style} />;
  let [x, y] = [sourceX, sourceY];
  let path = `M${x} ${y}`;
  for (const stop of data?.via ?? []) {
    path += `${curve(x, y, stop.x, stop.y)}H${stop.x + NODE_WIDTH}`;
    [x, y] = [stop.x + NODE_WIDTH, stop.y];
  }
  return <BaseEdge path={path + curve(x, y, targetX, targetY)} style={style} />;
}

const edgeTypes = { line: Line };

/** The run as a graph. It can be moved around, zoomed and read. It cannot be changed: the backend has no way to edit a plan. */
export function RunGraph(props: {
  run: Run;
  approvals: Approval[];
  selected: string | null;
  onSelect: (id: string | null) => void;
}) {
  return (
    <ReactFlowProvider>
      <Flow {...props} />
    </ReactFlowProvider>
  );
}

function Flow({
  run,
  approvals,
  selected,
  onSelect,
}: {
  run: Run;
  approvals: Approval[];
  selected: string | null;
  onSelect: (id: string | null) => void;
}) {
  const still = useReducedMotion();
  const graph = useMemo(() => buildGraph(run, approvals), [run, approvals]);
  // The nodes come from the run and not from React Flow, so the sizes it measures are kept for it.
  const [sizes, setSizes] = useState<Record<string, { width: number; height: number }>>({});
  const onNodesChange: OnNodesChange<FlowNode> = useCallback(
    (changes) => {
      const measured = changes.getByType("dimensions").flatMap((c) => (c.dimensions ? [[c.id, c.dimensions] as const] : []));
      if (measured.length > 0) setSizes((known) => ({ ...known, ...Object.fromEntries(measured) }));
      // Enter or Space on a focused node.
      for (const change of changes.getByType("select")) if (change.selected) onSelect(change.id);
    },
    [onSelect],
  );
  const path = useMemo(() => (selected ? lineage(selected, graph.edges) : null), [selected, graph]);

  const nodes: FlowNode[] = graph.nodes.map((item) => ({
    id: item.id,
    type: "item",
    position: { x: item.x, y: item.y },
    data: { item, dimmed: path !== null && !path.has(item.id) },
    selected: item.id === selected,
    measured: sizes[item.id],
    ariaLabel: `${item.kind === "result" ? "Result" : agentLabel(item.agent ?? item.title)}: ${item.title}`,
  }));
  const edges: FlowEdge[] = graph.edges.map((edge) => {
    const dim = path !== null && !(path.has(edge.source) && path.has(edge.target));
    return {
      id: edge.id,
      type: "line",
      data: { via: edge.via },
      source: edge.source,
      target: edge.target,
      sourceHandle: edge.kind === "approval" ? "below" : undefined,
      animated: edge.active && !still,
      style: {
        stroke: edge.active ? "rgb(var(--lime))" : edge.kind === "approval" ? "rgb(var(--amber) / 0.6)" : "rgb(var(--ivory) / 0.45)",
        strokeWidth: edge.active ? 2 : 1.25,
        opacity: dim ? 0.2 : 1,
        ...(edge.kind === "approval" ? { strokeDasharray: "4 4" } : {}),
      },
    };
  });

  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      edgeTypes={edgeTypes}
      forceColorMode="dark"
      nodesDraggable={false}
      nodesConnectable={false}
      edgesFocusable={false}
      onNodeClick={(_event, node) => onSelect(node.id === selected ? null : node.id)}
      onPaneClick={() => onSelect(null)}
      onNodesChange={onNodesChange}
      minZoom={0.2}
      maxZoom={1.6}
      className="[--xy-background-color:transparent]"
      proOptions={{ hideAttribution: false }}
    >
      <Fit count={graph.nodes.length} runId={run.id} still={still} />
      <Background variant={BackgroundVariant.Lines} gap={96} color="rgb(var(--ivory) / 0.035)" />
      <Controls showInteractive={false} className="!border !border-line-strong !shadow-none [&_button]:!border-line [&_button]:!bg-ink-raised [&_button]:!fill-ivory" />
      <MiniMap
        pannable
        zoomable
        ariaLabel="Overview of the graph"
        className="!hidden !rounded-lg !border !border-line !bg-ink-panel md:!block"
        maskColor="rgb(var(--ink) / 0.7)"
        nodeColor={(node) => {
          const status = (node as FlowNode).data.item.status;
          return status === "running" || status === "succeeded" || status === "completed"
            ? "rgb(var(--lime-deep))"
            : status === "failed"
              ? "rgb(var(--danger))"
              : "rgb(var(--ink-strong))";
        }}
      />
    </ReactFlow>
  );
}

/** Keeps the whole graph in view as it grows, until somebody moves it. */
function Fit({ count, runId, still }: { count: number; runId: string; still: boolean }) {
  const { fitView, getNodes } = useReactFlow();
  const ready = useNodesInitialized();
  useEffect(() => {
    if (!ready) return;
    // On a phone the whole graph is too small to read: it opens on the plan and the first task, to be dragged from there.
    const nodes = window.innerWidth < 640 ? getNodes().slice(0, 2) : undefined;
    void fitView({ nodes, padding: "3%", maxZoom: 1, duration: still ? 0 : 500 });
  }, [ready, count, runId, fitView, getNodes, still]);
  return null;
}
