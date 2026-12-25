import { z } from "zod";
import {
  approvalSchema,
  attachmentSchema,
  auditEventSchema,
  conversationDetailSchema,
  conversationSchema,
  documentSchema,
  healthSchema,
  operationSchema,
  readinessSchema,
  registryAgentSchema,
  runSchema,
  runSummarySchema,
  searchSchema,
  toolSchema,
  traceSchema,
  usageReportSchema,
  visionNoticeSchema,
  workspaceSchema,
} from "./schemas";

/** A call that did not succeed. `message` can be shown to the person as it is. */
export class ApiError extends Error {
  constructor(
    /** HTTP status, or 0 when there was no answer at all. */
    readonly status: number,
    message: string,
    /** Machine-readable reason, when the server gave one. */
    readonly code: string | null = null,
    readonly retryAfter: number | null = null,
  ) {
    super(message);
    this.name = "ApiError";
  }

  /** The backend is down or cannot be reached (and not: it refused). */
  get unavailable(): boolean {
    return this.status === 0 || [502, 503, 504].includes(this.status);
  }

  /** No usable answer came back, so a change may have been made or not. */
  get unanswered(): boolean {
    return [0, 502, 504].includes(this.status) || this.code === "bad_answer";
  }
}

const DEFAULT_MESSAGES: Record<number, string> = {
  401: "Your session has ended. Sign in again.",
  403: "Your role does not allow this.",
  404: "Not found.",
  409: "This changed in the meantime.",
  413: "The file is too large.",
  422: "The server did not accept these values.",
  429: "The limit has been reached. Try again shortly.",
  503: "The startIN backend is not accepting work right now.",
};

const problemSchema = z.object({
  detail: z.union([
    z.string(),
    // FastAPI's validation errors.
    z.array(z.object({ loc: z.array(z.union([z.string(), z.number()])), msg: z.string() })),
  ]),
  code: z.string().nullish(),
});

async function toError(response: Response): Promise<ApiError> {
  const problem = problemSchema.safeParse(await response.json().catch(() => null));
  const fallback = DEFAULT_MESSAGES[response.status] ?? `The server answered with HTTP ${response.status}.`;
  const retryAfter = Number(response.headers.get("retry-after")) || null;
  if (!problem.success) return new ApiError(response.status, fallback, null, retryAfter);
  const { detail, code } = problem.data;
  const message =
    typeof detail === "string"
      ? sentence(detail)
      : detail.map((d) => `${d.loc.filter((l) => l !== "body").join(".")}: ${d.msg}`).join(". ") || fallback;
  return new ApiError(response.status, message, code ?? null, retryAfter);
}

/** The backend writes errors in lower case without a full stop. */
function sentence(text: string): string {
  const trimmed = text.trim();
  if (!trimmed) return "The server gave no reason.";
  const capital = trimmed[0]!.toUpperCase() + trimmed.slice(1);
  return /[.!?]$/.test(capital) ? capital : `${capital}.`;
}

type Options = {
  method?: "GET" | "POST" | "DELETE";
  json?: unknown;
  body?: BodyInit;
  headers?: Record<string, string>;
  signal?: AbortSignal;
};

/** Called when the server says the session is over (see the Providers component). */
let onSignedOut: () => void = () => {};
export const setSignedOutHandler = (handler: () => void) => {
  onSignedOut = handler;
};

async function request(url: string, { method = "GET", json, body, headers, signal }: Options = {}) {
  let response: Response;
  try {
    response = await fetch(url, {
      method,
      signal,
      cache: "no-store",
      headers: {
        Accept: "application/json",
        ...(method === "GET" ? {} : { "X-StartIN-Request": "1" }),
        ...(json === undefined ? {} : { "Content-Type": "application/json" }),
        ...headers,
      },
      body: json === undefined ? body : JSON.stringify(json),
    });
  } catch (error) {
    throw lost(error);
  }
  if (!response.ok) {
    const error = await toError(response);
    if (error.status === 401 && error.code !== "key_refused") onSignedOut();
    throw error;
  }
  return response;
}

/** The body of an answer. Leaving the page can cut it off halfway, which says nothing of the server. */
async function read(response: Response): Promise<unknown> {
  let text: string;
  try {
    text = await response.text();
  } catch (error) {
    throw lost(error);
  }
  try {
    return JSON.parse(text);
  } catch {
    return undefined;
  }
}

/** A connection that broke. A call that was given up on purpose stays what it is. */
const lost = (error: unknown) =>
  (error as { name?: unknown } | null)?.name === "AbortError"
    ? error
    : new ApiError(0, "The Control Center server cannot be reached. Check your connection.");

async function call<T extends z.ZodType>(url: string, schema: T, options?: Options): Promise<z.output<T>> {
  const response = await request(url, options);
  const parsed = schema.safeParse(await read(response));
  if (!parsed.success) {
    console.error("Unexpected answer from", url, z.prettifyError(parsed.error));
    throw new ApiError(response.status, "The server answered in a way this version does not understand.", "bad_answer");
  }
  return parsed.data;
}

const running = new Map<string, Promise<unknown>>();

/** A change that is asked for again while it is being made is the same change: both get its one answer. */
function once<T>(name: string, make: () => Promise<T>): Promise<T> {
  const known = running.get(name) as Promise<T> | undefined;
  if (known) return known;
  const made = make().finally(() => running.delete(name));
  running.set(name, made);
  return made;
}

const enc = encodeURIComponent;

function query(params: Record<string, string | number | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

const B = "/api/backend";

export type NewRun = {
  objective: string;
  agent?: string;
  conversation_id?: string;
  attachments?: string[];
};

/** Every call the Control Center makes. One function per backend route. */
export const api = {
  signIn: (key: string, tenant?: string) =>
    request("/api/session", { method: "POST", json: { key, ...(tenant ? { tenant } : {}) } }).then(() => {}),
  signOut: () => request("/api/session", { method: "DELETE" }).then(() => {}),
  health: (signal?: AbortSignal) => call("/api/health", healthSchema, { signal }),
  ready: (signal?: AbortSignal) => call("/api/ready", readinessSchema, { signal }),

  workspace: (signal?: AbortSignal) => call(`${B}/workspace`, workspaceSchema, { signal }),

  runs: (limit: number, signal?: AbortSignal) =>
    call(`${B}/runs${query({ limit })}`, z.array(runSummarySchema), { signal }),
  run: (id: string, signal?: AbortSignal) => call(`${B}/runs/${enc(id)}`, runSchema, { signal }),
  trace: (id: string, signal?: AbortSignal) => call(`${B}/runs/${enc(id)}/trace`, traceSchema, { signal }),
  startRun: (body: NewRun, idempotencyKey: string) =>
    call(`${B}/runs`, runSchema, { method: "POST", json: body, headers: { "Idempotency-Key": idempotencyKey } }),
  cancelRun: (id: string) =>
    once(`cancel ${id}`, () => call(`${B}/runs/${enc(id)}/cancel`, runSchema, { method: "POST" })),
  resumeRun: (id: string) =>
    once(`resume ${id}`, () => call(`${B}/runs/${enc(id)}/resume`, runSchema, { method: "POST" })),

  tools: (signal?: AbortSignal) => call(`${B}/tools`, z.array(toolSchema), { signal }),
  approvals: (params: { status?: string; run_id?: string; limit?: number } = {}, signal?: AbortSignal) =>
    call(`${B}/approvals${query(params)}`, z.array(approvalSchema), { signal }),
  approval: (id: string, signal?: AbortSignal) => call(`${B}/approvals/${enc(id)}`, approvalSchema, { signal }),
  approve: (id: string) =>
    once(`approve ${id}`, () => call(`${B}/approvals/${enc(id)}/approve`, approvalSchema, { method: "POST" })),
  reject: (id: string, reason?: string) =>
    once(`reject ${id}`, () =>
      call(`${B}/approvals/${enc(id)}/reject`, approvalSchema, { method: "POST", json: reason ? { reason } : {} }),
    ),

  operations: (params: { status?: string; run_id?: string; limit?: number } = {}, signal?: AbortSignal) =>
    call(`${B}/operations${query(params)}`, z.array(operationSchema), { signal }),
  resolveOperation: (id: string, outcome: "done" | "not_done", note?: string) =>
    once(`resolve ${id} ${outcome}`, () =>
      call(`${B}/operations/${enc(id)}/resolve`, operationSchema, { method: "POST", json: { outcome, ...(note ? { note } : {}) } }),
    ),

  audit: (params: { action?: string; since?: string; limit?: number }, signal?: AbortSignal) =>
    call(`${B}/audit${query(params)}`, z.array(auditEventSchema), { signal }),
  usage: (params: { since?: string; until?: string; group_by: "model" | "day" | "run" }, signal?: AbortSignal) =>
    call(`${B}/usage${query(params)}`, usageReportSchema, { signal }),

  registry: (signal?: AbortSignal) => call(`${B}/agents`, z.array(registryAgentSchema), { signal }),
  suspendAgent: (name: string, reason: string) =>
    call(`${B}/agents/${enc(name)}/suspend`, registryAgentSchema, { method: "POST", json: { reason } }),
  reinstateAgent: (name: string) =>
    call(`${B}/agents/${enc(name)}/reinstate`, registryAgentSchema, { method: "POST" }),

  conversations: (signal?: AbortSignal) =>
    call(`${B}/conversations`, z.array(conversationSchema), { signal }),
  conversation: (id: string, signal?: AbortSignal) =>
    call(`${B}/conversations/${enc(id)}`, conversationDetailSchema, { signal }),
  newConversation: () => call(`${B}/conversations`, conversationSchema, { method: "POST" }),
  deleteConversation: (id: string) =>
    request(`${B}/conversations/${enc(id)}`, { method: "DELETE" }).then(() => {}),

  documents: (signal?: AbortSignal) =>
    call(`${B}/knowledge/documents${query({ limit: 200 })}`, z.array(documentSchema), { signal }),
  uploadDocument: (file: File) =>
    call(`${B}/knowledge/documents${query({ filename: file.name })}`, documentSchema, {
      method: "POST",
      body: file,
      headers: { "Content-Type": "application/pdf" },
    }),
  deleteDocument: (id: string) =>
    request(`${B}/knowledge/documents/${enc(id)}`, { method: "DELETE" }).then(() => {}),
  search: (text: string, topK: number, signal?: AbortSignal) =>
    call(`${B}/knowledge/search`, searchSchema, { method: "POST", json: { query: text, top_k: topK }, signal }),

  attachments: (signal?: AbortSignal) => call(`${B}/attachments`, z.array(attachmentSchema), { signal }),
  uploadImage: (file: File) => {
    const form = new FormData();
    form.set("file", file);
    return call(`${B}/attachments`, attachmentSchema, { method: "POST", body: form });
  },
  deleteAttachment: (id: string) =>
    request(`${B}/attachments/${enc(id)}`, { method: "DELETE" }).then(() => {}),
  attachmentUrl: (id: string) => `${B}/attachments/${enc(id)}/content`,

  visionNotice: (signal?: AbortSignal) => call(`${B}/vision/notice`, visionNoticeSchema, { signal }),
  acceptVision: (version: string) =>
    request(`${B}/vision/consent`, { method: "POST", json: { notice_version: version } }).then(() => {}),
};
