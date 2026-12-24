import { cookies } from "next/headers";
import { getApiUrl } from "@/lib/config";
import { problem, UNREACHABLE } from "@/server/backend";
import { readSession } from "@/server/session";

export const dynamic = "force-dynamic";

/** The backend's readiness report. It answers 503 when it is not ready, with the same body. */
export async function GET() {
  if (!readSession(await cookies())) return problem(401, "Sign in to continue.", "signed_out");
  try {
    const answer = await fetch(`${getApiUrl()}/ready`, {
      cache: "no-store",
      signal: AbortSignal.timeout(8_000),
    });
    return Response.json(await answer.json(), { headers: { "Cache-Control": "no-store" } });
  } catch {
    return problem(502, UNREACHABLE.detail, UNREACHABLE.code);
  }
}
