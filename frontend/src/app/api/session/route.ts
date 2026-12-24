import { cookies } from "next/headers";
import type { NextRequest } from "next/server";
import { z } from "zod";
import { workspaceSchema } from "@/lib/api/schemas";
import { getApiUrl } from "@/lib/config";
import { authHeaders, problem, UNREACHABLE } from "@/server/backend";
import { isSameOrigin } from "@/server/same-origin";
import { clearSession, isSecure, seal, SESSION_HOURS, sessionCookie } from "@/server/session";

export const dynamic = "force-dynamic";

const signInSchema = z.object({
  // Anything else cannot be sent in a header.
  key: z.string().trim().min(1).max(512).regex(/^[\x21-\x7e]+$/),
  tenant: z.string().trim().max(64).regex(/^[A-Za-z0-9._-]*$/).optional(),
});

/** Signs in: checks the key with the backend and keeps it, encrypted, in an HttpOnly cookie. */
export async function POST(request: NextRequest) {
  if (!isSameOrigin(request)) {
    return problem(403, "This request did not come from the Control Center.", "cross_origin");
  }
  const body = signInSchema.safeParse(await request.json().catch(() => null));
  if (!body.success) return problem(422, "Enter a valid API key.", "invalid_input");
  const { key, tenant } = body.data;
  const credentials = { key, ...(tenant ? { tenant } : {}) };

  let answer: Response;
  try {
    answer = await fetch(`${getApiUrl()}/api/v1/workspace`, {
      headers: { ...authHeaders(credentials), Accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(10_000),
    });
  } catch {
    return problem(502, UNREACHABLE.detail, UNREACHABLE.code);
  }
  if (answer.status === 401) {
    return problem(401, "The backend did not accept this key. It may be wrong, revoked or expired.", "key_refused");
  }
  if (answer.status === 403) {
    return problem(403, "This key cannot act for that workspace.", "tenant_refused");
  }
  if (answer.status === 404) {
    return problem(
      409,
      "The backend is running, but its runs API is off. An operator turns it on with RUNS_API_ENABLED.",
      "runs_api_off",
    );
  }
  const workspace = workspaceSchema.safeParse(await answer.json().catch(() => null));
  if (!answer.ok || !workspace.success) {
    return problem(502, "The backend answered in a way this version does not understand.", "bad_answer");
  }
  if (!workspace.data.principal.tenant_id) {
    return problem(422, "This server uses a shared key. Name the workspace to open.", "tenant_required");
  }

  const secure = isSecure(request);
  const exp = Date.now() + SESSION_HOURS * 3_600_000;
  (await cookies()).set(
    sessionCookie(seal({ v: 1, ...credentials, exp }), { secure, maxAge: SESSION_HOURS * 3600 }),
  );
  return Response.json({ ok: true }, { headers: { "Cache-Control": "no-store" } });
}

/** Signs out. */
export async function DELETE(request: NextRequest) {
  if (!isSameOrigin(request)) {
    return problem(403, "This request did not come from the Control Center.", "cross_origin");
  }
  clearSession(await cookies());
  return new Response(null, { status: 204 });
}
