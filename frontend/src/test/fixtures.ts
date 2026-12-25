import { z } from "zod";
import {
  approvalSchema,
  operationSchema,
  registryAgentSchema,
  runSchema,
  runSummarySchema,
  spanSchema,
  taskSchema,
  toolSchema,
  workspaceSchema,
  type Approval,
  type Operation,
  type Run,
  type RunSummary,
  type Span,
  type Task,
  type Tool,
  type Workspace,
} from "@/lib/api/schemas";

/**
 * Records shaped like the backend's answers. They go through the same schemas
 * as a real answer, so a test cannot use a field the interface does not read.
 */
export const T0 = "2026-05-04T10:00:00.000Z";
export const at = (seconds: number) => new Date(Date.parse(T0) + seconds * 1000).toISOString();

export const PERMISSIONS = {
  viewer: ["runs:read", "conversations:read", "documents:read", "attachments:read", "tools:read", "agents:read"],
  member: [
    "runs:read", "runs:write", "conversations:read", "conversations:write", "documents:read", "documents:write",
    "attachments:read", "attachments:write", "tools:read", "agents:read",
  ],
  admin: [
    "runs:read", "runs:write", "conversations:read", "conversations:write", "documents:read", "documents:write",
    "attachments:read", "attachments:write", "tools:read", "agents:read", "agents:manage", "approvals:decide", "audit:read", "usage:read",
  ],
};

type Deep<T> = { [K in keyof T]?: T[K] extends unknown[] ? T[K] : T[K] extends object ? Deep<T[K]> : T[K] };

export function workspace(changes: Deep<z.input<typeof workspaceSchema>> & { role?: keyof typeof PERMISSIONS } = {}): Workspace {
  const { role = "admin", principal, features, limits, ...rest } = changes;
  return workspaceSchema.parse({
    version: "0.1.0",
    environment: "test",
    principal: {
      id: "key:self", name: "Ana Lima", role, tenant_id: "acme", auth_mode: "api_keys", permissions: PERMISSIONS[role], ...principal,
    },
    features: {
      memory: true, knowledge: true, tools: true, attachments: true, image_input: true, voice: false, slack: false, review: true, ...features,
    },
    limits: {
      max_active_runs: 10, max_active_runs_per_tenant: null, max_plan_tasks: 8, max_parallel_agents: 5,
      task_timeout_seconds: 120, run_timeout_seconds: 600, run_max_tokens: null, task_retries: 1,
      objective_max_chars: 200, document_max_bytes: 1_048_576, images_per_run: 2, ...limits,
    },
    default_models: ["ollama/small"],
    agents: ["planner", "researcher", "analyst", "developer", "creative", "reviewer", "guardian"].map((name) => ({
      name, description: `What ${name} does`, system: ["planner", "reviewer", "guardian"].includes(name),
      models: name === "guardian" ? [] : ["ollama/small"], sees_images: false,
    })),
    providers: [
      { name: "ollama", configured: true, models: [{ ref: "ollama/small", used_by: ["default"], circuit: "closed", last_call: "ok" }] },
      { name: "openai", configured: false, models: [] },
    ],
    ...rest,
  });
}

export const task = (changes: Partial<z.input<typeof taskSchema>> = {}): Task =>
  taskSchema.parse({ id: "t1", agent: "analyst", instruction: "Size the market", status: "succeeded", ...changes });

export function run(changes: Partial<z.input<typeof runSchema>> = {}): Run {
  const tasks = changes.tasks ?? [
    task({ id: "t1", agent: "researcher", instruction: "Map the market", started_at: at(1), finished_at: at(3), latency_ms: 2000 }),
    task({ id: "t2", agent: "analyst", instruction: "Size the market", depends_on: ["t1"], started_at: at(3), finished_at: at(6), latency_ms: 3000 }),
  ];
  return runSchema.parse({
    id: "run-1", objective: "Prepare the launch", created_by: "key:self", status: "completed", created_at: T0, finished_at: at(8),
    plan: { tasks: tasks.map((t) => ({ id: t.id, agent: t.agent, instruction: t.instruction, depends_on: t.depends_on ?? [] })) },
    output: "# Launch plan\n\nStart with **clinics**.", review: { verdict: { approved: true, summary: "Good", issues: [] } },
    ...changes, tasks,
  });
}

export const summary = (changes: Partial<z.input<typeof runSummarySchema>> = {}): RunSummary =>
  runSummarySchema.parse({ id: "run-1", status: "completed", objective: "Prepare the launch", created_by: "key:self", created_at: T0, finished_at: at(8), ...changes });

export const heldTask = (approval = "ap-1") =>
  task({
    id: "t1", agent: "analyst", instruction: "Record the follow-up", status: "waiting",
    tool_calls: [{ id: "c1", tool: "crm.add_note", status: "pending_approval", approval_id: approval, operation_id: "op-1", arguments: { contact_id: "c42" } }],
  });

/** Stopped until a person decides the request, or until one finds out whether the action happened. */
export const waitingRun = (reason: "approval" | "review" = "approval", changes: Partial<z.input<typeof runSchema>> = {}) =>
  run({
    status: "waiting", finished_at: null, output: null, review: null, tasks: [heldTask()], waiting_since: at(2),
    waiting_for: [{ task_id: "t1", tool: "crm.add_note", operation_id: "op-1", approval_id: "ap-1", reason }], ...changes,
  });

export const doubt = (changes: Partial<z.input<typeof operationSchema>> = {}): Operation =>
  operationSchema.parse({
    id: "op-1", tool: "crm.add_note", access: "write", arguments: { contact_id: "c42" }, agent: "analyst", run_id: "run-1", task_id: "t1",
    status: "needs_review", attempts: 1, created_at: T0, started_at: at(1),
    record: { error: "the CRM closed the connection; the action may or may not have happened" }, ...changes,
  });

export const approval = (changes: Partial<z.input<typeof approvalSchema>> = {}): Approval =>
  approvalSchema.parse({
    id: "ap-1", tool: "crm.add_note", access: "write", arguments: { contact_id: "c42", text: "Call back on Monday" }, agent: "analyst",
    run_id: "run-1", task_id: "t1", status: "pending", created_at: new Date(Date.now() - 60_000).toISOString(),
    expires_at: new Date(Date.now() + 3_600_000).toISOString(), ...changes,
  });

export const tool = (changes: Partial<z.input<typeof toolSchema>> = {}): Tool =>
  toolSchema.parse({ name: "crm.add_note", connector: "crm", description: "Add a note to a contact.", access: "write", requires_approval: true, risk: "write", agents: ["analyst"], ...changes });

let spans = 0;
export const span = (changes: Partial<z.input<typeof spanSchema>> & { name: string }): Span =>
  spanSchema.parse({ span_id: `s${++spans}`, status: "ok", attributes: {}, started_at: T0, finished_at: at(1), duration_ms: 1000, ...changes });

export const registryAgent = (changes: Partial<z.input<typeof registryAgentSchema>> = {}) =>
  registryAgentSchema.parse({ name: "analyst", status: "active", registered: true, ...changes });
