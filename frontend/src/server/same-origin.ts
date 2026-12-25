/** Header every state-changing call of the Control Center carries. A page on another site cannot add it. */
export const REQUEST_HEADER = "x-startin-request";

/**
 * Whether a state-changing request comes from the Control Center itself. The
 * cookie is SameSite=Strict already; this also covers sibling subdomains,
 * which count as the same site.
 */
export function isSameOrigin(request: Request): boolean {
  if (request.headers.get(REQUEST_HEADER) !== "1") return false;
  const site = request.headers.get("sec-fetch-site");
  if (site) return site === "same-origin";
  const origin = request.headers.get("origin");
  if (!origin) return true; // Not a browser: it holds the cookie because it was given it.
  try {
    const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
    return new URL(origin).host === host;
  } catch {
    return false;
  }
}
