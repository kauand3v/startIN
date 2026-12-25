import { getApiUrl } from "@/lib/config";
import type { Session } from "./session";

/** The backend routes the browser may reach through /api/backend. Everything else is refused here. */
const ID = "[A-Za-z0-9_-][A-Za-z0-9._-]{0,127}";
const ROUTES: ReadonlyArray<readonly [method: string, path: RegExp]> = [
  ["GET", /^workspace$/],
  ["GET", /^runs$/],
  ["POST", /^runs$/],
  ["GET", new RegExp(`^runs/${ID}(/trace)?$`)],
  ["POST", new RegExp(`^runs/${ID}/(cancel|resume)$`)],
  ["GET", /^tools$/],
  ["GET", new RegExp(`^approvals(/${ID})?$`)],
  ["POST", new RegExp(`^approvals/${ID}/(approve|reject)$`)],
  ["GET", /^operations$/],
  ["POST", new RegExp(`^operations/${ID}/resolve$`)],
  ["GET", /^audit$/],
  ["GET", /^usage$/],
  ["GET", new RegExp(`^agents(/${ID})?$`)],
  ["POST", new RegExp(`^agents/${ID}/(suspend|reinstate)$`)],
  ["GET", new RegExp(`^conversations(/${ID})?$`)],
  ["POST", /^conversations$/],
  ["DELETE", new RegExp(`^conversations/${ID}$`)],
  ["GET", new RegExp(`^knowledge/documents(/${ID})?$`)],
  ["POST", /^knowledge\/(documents|search)$/],
  ["DELETE", new RegExp(`^knowledge/documents/${ID}$`)],
  ["GET", new RegExp(`^attachments(/${ID}(/content)?)?$`)],
  ["POST", /^attachments$/],
  ["DELETE", new RegExp(`^attachments/${ID}$`)],
  ["GET", /^vision\/notice$/],
  ["POST", /^vision\/consent$/],
  ["DELETE", /^vision\/consent$/],
];

export function isAllowed(method: string, path: string): boolean {
  return ROUTES.some(([m, pattern]) => m === method && pattern.test(path));
}

export function authHeaders(session: Pick<Session, "key" | "tenant">): Record<string, string> {
  return {
    Authorization: `Bearer ${session.key}`,
    ...(session.tenant ? { "X-Tenant-ID": session.tenant } : {}),
  };
}

const REQUEST_HEADERS = ["accept", "content-type", "idempotency-key"];
const RESPONSE_HEADERS = ["content-type", "content-disposition", "retry-after", "x-request-id"];

const TIMEOUT_MS = 30_000;
const UPLOAD_TIMEOUT_MS = 180_000;

export const problem = (status: number, detail: string, code: string) =>
  Response.json({ detail, code }, { status, headers: { "Cache-Control": "no-store" } });

export const UNREACHABLE = { detail: "The startIN backend cannot be reached.", code: "backend_unreachable" };

/**
 * Sends the request to the backend as the session's key and streams the answer
 * back. The backend decides whether the key may do it: nothing here grants
 * anything, it only narrows what can be asked.
 */
export async function forward(
  request: Request,
  path: string,
  session: Session,
  { fetchImpl = fetch, apiUrl = getApiUrl() }: { fetchImpl?: typeof fetch; apiUrl?: string } = {},
): Promise<Response> {
  const headers = new Headers(authHeaders(session));
  for (const name of REQUEST_HEADERS) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  const hasBody = request.method !== "GET" && request.body !== null;
  const upload = hasBody && !headers.get("content-type")?.startsWith("application/json");
  const init: RequestInit & { duplex?: "half" } = {
    method: request.method,
    headers,
    cache: "no-store",
    redirect: "manual",
    signal: AbortSignal.any([
      request.signal,
      AbortSignal.timeout(upload ? UPLOAD_TIMEOUT_MS : TIMEOUT_MS),
    ]),
    ...(hasBody ? { body: request.body, duplex: "half" } : {}),
  };

  let answer: Response;
  try {
    answer = await fetchImpl(`${apiUrl}/api/v1/${path}${new URL(request.url).search}`, init);
  } catch (error) {
    if (error instanceof Error && error.name === "TimeoutError") {
      return problem(504, "The startIN backend did not answer in time.", "backend_timeout");
    }
    return problem(502, UNREACHABLE.detail, UNREACHABLE.code);
  }

  const out = new Headers({ "Cache-Control": "no-store" });
  for (const name of RESPONSE_HEADERS) {
    const value = answer.headers.get(name);
    if (value) out.set(name, value);
  }
  // A file from a user is shown in an <img> and never as a page of this origin.
  if (path.endsWith("/content")) {
    out.set("Content-Security-Policy", "default-src 'none'; sandbox");
  }
  return new Response(answer.body, { status: answer.status, headers: out });
}
