import { z } from "zod";

/**
 * Shapes of the backend's answers (see STARTIN_API_MAPPING.md). Statuses are
 * plain strings on purpose: a status this version does not know is shown as it
 * is, instead of breaking the page or being taken for another one.
 */
const text = z.string();
const time = z.string();
const maybe = <T extends z.ZodType>(schema: T) => schema.nullish().transform((v) => v ?? null);
const list = <T extends z.ZodType>(schema: T) =>
  z
    .array(schema)
    .nullish()
    .transform((v) => v ?? []);
const flag = z
  .boolean()
  .nullish()
  .transform((v) => v ?? false);
const count = z
  .number()
  .nullish()
  .transform((v) => v ?? 0);
const json = z.record(z.string(), z.unknown());

// Workspace

export const agentSchema = z.object({
  name: text,
  description: text,
  system: z.boolean(),
  models: z.array(text),
  sees_images: z.boolean(),
  /** Whether it may be given work now. Its entry under /agents says why not. */
  available: z
    .boolean()
    .nullish()
    .transform((v) => v ?? true),
});

export const providerSchema = z.object({
  name: text,
  configured: z.boolean(),
  models: z.array(
    z.object({
      ref: text,
      used_by: z.array(text),
      circuit: maybe(text),
      last_call: maybe(text),
    }),
  ),
});

export const workspaceSchema = z.object({
  version: text,
  environment: text,
  principal: z.object({
    id: text,
    name: text,
    role: text,
    tenant_id: z.string().nullable(),
    auth_mode: text,
    permissions: z.array(text),
  }),
  features: z.object({
    memory: z.boolean(),
    knowledge: z.boolean(),
    tools: z.boolean(),
    attachments: z.boolean(),
    image_input: z.boolean(),
    voice: z.boolean(),
    slack: z.boolean(),
    review: z.boolean(),
  }),
  limits: z.object({
    max_active_runs: z.number(),
    max_active_runs_per_tenant: maybe(z.number()),
    max_plan_tasks: z.number(),
    max_parallel_agents: z.number(),
    task_timeout_seconds: z.number(),
    run_timeout_seconds: z.number(),
    run_max_tokens: maybe(z.number()),
    task_retries: z.number(),
    objective_max_chars: maybe(z.number()),
    document_max_bytes: maybe(z.number()),
    images_per_run: maybe(z.number()),
  }),
  default_models: z.array(text),
  agents: z.array(agentSchema),
  providers: z.array(providerSchema),
});

// Runs

const usageSchema = z.object({ prompt_tokens: z.number(), completion_tokens: z.number() });

export const citationSchema = z.object({
  label: text,
  document_id: text,
  filename: text,
  page: maybe(z.number()),
  chunk_id: maybe(text),
  score: maybe(z.number()),
  excerpt: maybe(text),
});

export const toolCallSchema = z.object({
  id: maybe(text),
  tool: text,
  arguments: maybe(z.unknown()),
  arguments_withheld: flag,
  status: text,
  result: maybe(z.unknown()),
  result_withheld: flag,
  error: maybe(text),
  approval_id: maybe(text),
  /** Its record under /operations: only calls that can write, or that a person had to approve. */
  operation_id: maybe(text),
  /** Made by the run this one resumes, and not made again. */
  reused: flag,
  started_at: maybe(time),
  finished_at: maybe(time),
});

export const taskSchema = z.object({
  id: text,
  agent: text,
  agent_version: maybe(text),
  instruction: text,
  depends_on: list(text),
  status: text,
  output: maybe(text),
  error: maybe(text),
  model: maybe(text),
  usage: maybe(usageSchema),
  citations: list(citationSchema),
  tool_calls: list(toolCallSchema),
  /** The attempts that failed and were tried again. Going on after a decision is not one. */
  retry_errors: list(text),
  reused: flag,
  started_at: maybe(time),
  finished_at: maybe(time),
  waiting_since: maybe(time),
  waited_seconds: count,
  /** Without the time it waited for a person. */
  latency_ms: maybe(z.number()),
});

export const runSchema = z.object({
  id: text,
  objective: text,
  conversation_id: maybe(text),
  created_by: maybe(text),
  resumed_from: maybe(text),
  /** The run that took this one up. A run is resumed at most once. */
  resumed_by: maybe(text),
  attachments: list(
    z.object({ label: text, id: text, media_type: maybe(text), width: maybe(z.number()), height: maybe(z.number()) }),
  ),
  status: text,
  /** What a person has to do before the run can go on. */
  waiting_for: list(
    z.object({
      task_id: text,
      tool: text,
      operation_id: text,
      approval_id: maybe(text),
      /** approval: decide the request. review: find out whether the action happened. */
      reason: text,
    }),
  ),
  waiting_since: maybe(time),
  waited_seconds: count,
  plan: maybe(
    z.object({
      tasks: z.array(
        z.object({ id: text, agent: text, instruction: text, depends_on: list(text) }),
      ),
    }),
  ),
  tasks: list(taskSchema),
  output: maybe(text),
  error: maybe(text),
  review: maybe(
    z.object({
      verdict: z.object({ approved: z.boolean(), summary: maybe(text), issues: list(text) }),
      model: maybe(text),
      image_content_checked: maybe(z.boolean()),
    }),
  ),
  guardian_findings: list(
    z.object({ rule: text, target: maybe(text), detail: maybe(text), task_id: maybe(text) }),
  ),
  cost: maybe(
    z.object({
      currency: text,
      amount: maybe(z.number()),
      priced_calls: z.number(),
      unpriced_calls: z.number(),
    }),
  ),
  usage: maybe(usageSchema),
  citations: list(citationSchema),
  approval_requests: list(text),
  created_at: time,
  finished_at: maybe(time),
  trace_id: maybe(text),
});

export const runSummarySchema = z.object({
  id: text,
  status: text,
  conversation_id: maybe(text),
  created_by: maybe(text),
  resumed_from: maybe(text),
  objective: text,
  created_at: time,
  finished_at: maybe(time),
});

export const spanSchema = z.object({
  span_id: text,
  parent_id: maybe(text),
  name: text,
  status: text,
  error: maybe(text),
  attributes: json.nullish().transform((v) => v ?? {}),
  started_at: time,
  finished_at: maybe(time),
  duration_ms: maybe(z.number()),
});

export const traceSchema = z.object({
  run_id: text,
  trace_id: maybe(text),
  spans: z.array(spanSchema),
});

// Governance

export const toolSchema = z.object({
  name: text,
  connector: maybe(text),
  description: maybe(text),
  access: text,
  requires_approval: z.boolean(),
  risk: maybe(text),
  agents: list(text),
  input_schema: maybe(z.unknown()),
});

export const approvalSchema = z.object({
  id: text,
  tool: text,
  access: maybe(text),
  arguments: maybe(z.unknown()),
  agent: maybe(text),
  run_id: maybe(text),
  task_id: maybe(text),
  status: text,
  created_at: time,
  expires_at: maybe(time),
  decided_at: maybe(time),
  decided_by: maybe(text),
  reason: maybe(text),
  result: maybe(z.unknown()),
  error: maybe(text),
  finished_at: maybe(time),
  operation_id: maybe(text),
  /** The call was sent, and nobody can tell whether it happened. */
  outcome_unknown: flag,
  run_has_images: flag,
  conversation_has_image_history: flag,
  image_labels: list(text),
});

/** One action: a tool call that can change something, or that a person had to approve. */
export const operationSchema = z.object({
  id: text,
  tool: text,
  access: maybe(text),
  arguments: maybe(z.unknown()),
  agent: maybe(text),
  run_id: maybe(text),
  task_id: maybe(text),
  status: text,
  /** Times it was sent. */
  attempts: count,
  approval_id: maybe(text),
  record: maybe(z.object({ result: maybe(z.unknown()), result_withheld: flag, error: maybe(text) })),
  cancelled_because: maybe(text),
  created_at: time,
  started_at: maybe(time),
  finished_at: maybe(time),
  resolved_by: maybe(text),
  resolution: maybe(text),
  note: maybe(text),
});

export const auditEventSchema = z.object({
  id: z.union([z.string(), z.number()]).transform(String),
  occurred_at: time,
  tenant_id: maybe(text),
  actor: text,
  action: text,
  outcome: text,
  target_type: maybe(text),
  target_id: maybe(text),
  request_id: maybe(text),
  details: json.nullish().transform((v) => v ?? {}),
});

const usageTotalSchema = z.object({
  calls: z.number(),
  prompt_tokens: z.number(),
  completion_tokens: z.number(),
  cost: maybe(z.number()),
  unpriced_calls: z.number(),
});

export const usageReportSchema = z.object({
  currency: text,
  total: usageTotalSchema,
  groups: z.array(usageTotalSchema.extend({ key: text })),
});

/** An agent as its rules see it. Without a registry on the server, only suspensions count. */
export const registryAgentSchema = z.object({
  name: text,
  status: text,
  registered: flag,
  version: maybe(z.union([z.string(), z.number()]).transform(String)),
  owner: maybe(text),
  organization: maybe(text),
  purpose: maybe(text),
  environments: list(text),
  expires_at: maybe(time),
  data_scope: maybe(z.unknown()),
  max_risk: maybe(text),
  tools: list(
    z.object({
      name: text,
      access: maybe(text),
      risk: maybe(text),
      requires_approval: flag,
      expires_at: maybe(time),
    }),
  ),
  suspensions: list(
    z.object({
      by_operator: flag,
      reason: maybe(text),
      suspended_by: maybe(text),
      suspended_at: maybe(time),
    }),
  ),
});

// Knowledge and memory

export const documentSchema = z.object({
  id: text,
  filename: text,
  content_type: maybe(text),
  size_bytes: z.number(),
  status: text,
  error: maybe(text),
  pages: maybe(z.number()),
  chunks: maybe(z.number()),
  embedding_model: maybe(text),
  embedding_tokens: maybe(z.number()),
  created_at: time,
  updated_at: maybe(time),
});

export const searchSchema = z.object({
  results: z.array(
    z.object({
      chunk_id: text,
      document_id: text,
      filename: text,
      page: maybe(z.number()),
      chunk_index: maybe(z.number()),
      text,
      score: z.number(),
    }),
  ),
});

export const conversationSchema = z.object({
  id: text,
  created_at: time,
  updated_at: time,
  has_image_history: flag,
});

export const conversationDetailSchema = conversationSchema.extend({
  messages: list(
    z.object({
      id: z.union([z.string(), z.number()]).transform(String),
      role: text,
      content: text,
      run_id: maybe(text),
      citations: list(citationSchema),
      created_at: time,
    }),
  ),
});

export const attachmentSchema = z.object({
  id: text,
  filename: maybe(text),
  mime_type: text,
  size_bytes: z.number(),
  width: maybe(z.number()),
  height: maybe(z.number()),
  created_at: time,
  expires_at: maybe(time),
  /** Whether runs may use the image: no_findings, blocked or pending. */
  screening: maybe(z.object({ outcome: text, rules: list(text) })),
});

export const visionNoticeSchema = z.object({
  version: text,
  providers: list(text),
  region: maybe(text),
  text,
  accepted: z.boolean(),
});

export const readinessSchema = z.object({
  status: text,
  checks: z.record(z.string(), z.string()).nullish().transform((v) => v ?? {}),
  timestamp: maybe(time),
});

/** The Control Center server's own report on reaching the backend (lib/api/health.ts). */
export const healthSchema = z.object({
  reachable: z.boolean(),
  healthy: z.boolean(),
  latencyMs: maybe(z.number()),
  checkedAt: time,
  error: maybe(text),
});

export type Workspace = z.infer<typeof workspaceSchema>;
export type WorkspaceAgent = z.infer<typeof agentSchema>;
export type Provider = z.infer<typeof providerSchema>;
export type Run = z.infer<typeof runSchema>;
export type RunSummary = z.infer<typeof runSummarySchema>;
export type Task = z.infer<typeof taskSchema>;
export type ToolCall = z.infer<typeof toolCallSchema>;
export type Citation = z.infer<typeof citationSchema>;
export type Trace = z.infer<typeof traceSchema>;
export type Span = z.infer<typeof spanSchema>;
export type Tool = z.infer<typeof toolSchema>;
export type Approval = z.infer<typeof approvalSchema>;
export type Operation = z.infer<typeof operationSchema>;
export type AuditEvent = z.infer<typeof auditEventSchema>;
export type UsageReport = z.infer<typeof usageReportSchema>;
export type RegistryAgent = z.infer<typeof registryAgentSchema>;
export type KnowledgeDocument = z.infer<typeof documentSchema>;
export type SearchResult = z.infer<typeof searchSchema>["results"][number];
export type Conversation = z.infer<typeof conversationSchema>;
export type ConversationDetail = z.infer<typeof conversationDetailSchema>;
export type Attachment = z.infer<typeof attachmentSchema>;
export type VisionNotice = z.infer<typeof visionNoticeSchema>;
export type Health = z.infer<typeof healthSchema>;
export type Readiness = z.infer<typeof readinessSchema>;
