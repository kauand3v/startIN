import { cookies } from "next/headers";
import type { ReactNode } from "react";
import { AppShell } from "@/components/shell/app-shell";
import { SignIn } from "@/features/session/sign-in";
import { readSession } from "@/server/session";

/**
 * Everything of the product is behind a session. Signed out, the same address
 * shows the sign-in, so a shared link still leads to its page afterwards.
 *
 * Reading the cookie also makes every page here dynamic. Do not wrap a page in
 * <Suspense>: it would hydrate after the shell, whose queries may have answered
 * by then, and the server's HTML would no longer match.
 */
export default async function AppLayout({ children }: { children: ReactNode }) {
  if (!readSession(await cookies())) return <SignIn />;
  return <AppShell>{children}</AppShell>;
}
