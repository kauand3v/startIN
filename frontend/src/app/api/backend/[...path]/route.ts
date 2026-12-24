import { cookies } from "next/headers";
import type { NextRequest } from "next/server";
import { forward, isAllowed, problem } from "@/server/backend";
import { isSameOrigin } from "@/server/same-origin";
import { clearSession, readSession } from "@/server/session";

export const dynamic = "force-dynamic";

async function handle(request: NextRequest, { params }: RouteContext<"/api/backend/[...path]">) {
  const path = (await params).path.join("/");
  if (!isAllowed(request.method, path)) {
    return problem(404, "The Control Center does not offer this route.", "route_not_offered");
  }
  if (request.method !== "GET" && !isSameOrigin(request)) {
    return problem(403, "This request did not come from the Control Center.", "cross_origin");
  }
  const jar = await cookies();
  const session = readSession(jar);
  if (!session) return problem(401, "Sign in to continue.", "signed_out");

  const answer = await forward(request, path, session);
  // The key was revoked or has expired: the session is worth nothing now.
  if (answer.status === 401) clearSession(jar);
  return answer;
}

export { handle as DELETE, handle as GET, handle as POST };
