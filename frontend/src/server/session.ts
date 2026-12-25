import { createCipheriv, createDecipheriv, createHash, randomBytes } from "node:crypto";
import { readFileSync } from "node:fs";
import { z } from "zod";

/**
 * The signed-in session. The backend authenticates with API keys only, so the
 * Control Center exchanges the key for a cookie: the key is encrypted with
 * AES-256-GCM, the cookie is HttpOnly, and only this server can open it. The
 * browser never sees the key again after signing in.
 */
export const sessionSchema = z.object({
  v: z.literal(1),
  /** The backend API key. Never sent to the browser. */
  key: z.string().min(1),
  /** Sent as X-Tenant-ID. Only for the shared-key mode, where the caller names the tenant. */
  tenant: z.string().optional(),
  /** When the session ends, in milliseconds since the epoch. */
  exp: z.number(),
});

export type Session = z.infer<typeof sessionSchema>;

export const SESSION_HOURS = 12;
const MIN_SECRET_LENGTH = 32;

type SecretHolder = typeof globalThis & { __startinSessionKey?: Buffer };

/**
 * The encryption key. From SESSION_SECRET or SESSION_SECRET_FILE. Without
 * either, a random one that lasts as long as the process: a restart signs
 * everybody out, and several instances cannot share sessions.
 */
export function encryptionKey(env: NodeJS.ProcessEnv = process.env): Buffer {
  const secret = env.SESSION_SECRET_FILE
    ? readFileSync(env.SESSION_SECRET_FILE, "utf8").trim()
    : (env.SESSION_SECRET ?? "").trim();
  if (secret) {
    if (secret.length < MIN_SECRET_LENGTH) {
      throw new Error(`SESSION_SECRET must have at least ${MIN_SECRET_LENGTH} characters`);
    }
    return createHash("sha256").update("startin-session-v1\0").update(secret).digest();
  }
  const holder = globalThis as SecretHolder;
  holder.__startinSessionKey ??= randomBytes(32);
  return holder.__startinSessionKey;
}

export function seal(session: Session, key: Buffer = encryptionKey()): string {
  const iv = randomBytes(12);
  const cipher = createCipheriv("aes-256-gcm", key, iv);
  const body = Buffer.concat([cipher.update(JSON.stringify(session), "utf8"), cipher.final()]);
  return Buffer.concat([iv, cipher.getAuthTag(), body]).toString("base64url");
}

/** The session in a cookie value, or null when it is missing, altered or over. */
export function open(
  value: string | undefined,
  { key = encryptionKey(), now = Date.now() }: { key?: Buffer; now?: number } = {},
): Session | null {
  if (!value) return null;
  try {
    const raw = Buffer.from(value, "base64url");
    const decipher = createDecipheriv("aes-256-gcm", key, raw.subarray(0, 12), { authTagLength: 16 });
    decipher.setAuthTag(raw.subarray(12, 28));
    const text = Buffer.concat([decipher.update(raw.subarray(28)), decipher.final()]).toString("utf8");
    const session = sessionSchema.parse(JSON.parse(text));
    return session.exp > now ? session : null;
  } catch {
    return null;
  }
}

/**
 * Whether the cookie must be Secure. Follows how the browser reached us;
 * SESSION_COOKIE_SECURE overrides it, for a TLS proxy that does not say so.
 */
export function isSecure(request: Request, env: NodeJS.ProcessEnv = process.env): boolean {
  if (env.SESSION_COOKIE_SECURE) return env.SESSION_COOKIE_SECURE === "true";
  const forwarded = request.headers.get("x-forwarded-proto")?.split(",")[0]?.trim();
  return (forwarded ?? new URL(request.url).protocol.replace(":", "")) === "https";
}

/** The __Host- prefix makes browsers refuse the cookie unless it is Secure and bound to this host. */
export const cookieName = (secure: boolean) =>
  secure ? "__Host-startin_session" : "startin_session";

export function sessionCookie(value: string, { secure, maxAge }: { secure: boolean; maxAge: number }) {
  return {
    name: cookieName(secure),
    value,
    httpOnly: true,
    secure,
    sameSite: "strict" as const,
    path: "/",
    maxAge,
  };
}

type CookieReader = { get(name: string): { value: string } | undefined };

export function readSession(cookies: CookieReader): Session | null {
  return open(cookies.get(cookieName(true))?.value) ?? open(cookies.get(cookieName(false))?.value);
}

type CookieJar = CookieReader & {
  has(name: string): boolean;
  set(cookie: ReturnType<typeof sessionCookie>): unknown;
};

/** Signs out. The expired cookie keeps its attributes: browsers refuse a __Host- one without Secure. */
export function clearSession(cookies: CookieJar): void {
  for (const secure of [true, false]) {
    if (cookies.has(cookieName(secure))) cookies.set(sessionCookie("", { secure, maxAge: 0 }));
  }
}
