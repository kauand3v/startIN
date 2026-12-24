"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState, useTransition, type FormEvent } from "react";
import { Backdrop } from "@/components/shell/backdrop";
import { Logo } from "@/components/shell/logo";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { api, ApiError } from "@/lib/api/client";

export function SignIn() {
  const router = useRouter();
  const client = useQueryClient();
  const [key, setKey] = useState("");
  const [tenant, setTenant] = useState("");
  const [needsTenant, setNeedsTenant] = useState(false);
  const [error, setError] = useState<{ field: "key" | "tenant"; message: string } | null>(null);
  const [sending, setSending] = useState(false);
  const [opening, open] = useTransition();

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!key.trim()) {
      setError({ field: "key", message: "Enter the API key you were given." });
      return;
    }
    if (needsTenant && !tenant.trim()) {
      setError({ field: "tenant", message: "Name the workspace to open." });
      return;
    }
    setSending(true);
    setError(null);
    try {
      await api.signIn(key.trim(), tenant.trim() || undefined);
      // Over plain HTTP a browser drops a Secure cookie without a word.
      await api.workspace().catch((failure) => {
        if (failure instanceof ApiError && failure.status === 401) {
          throw new Error("The key is right, but the browser did not keep the session. Open the Control Center over HTTPS, and allow its cookies.");
        }
      });
      setKey("");
      client.clear();
      open(() => router.refresh());
    } catch (failure) {
      const code = failure instanceof ApiError ? failure.code : null;
      if (code === "tenant_required") setNeedsTenant(true);
      setError({
        field: code === "tenant_required" || code === "tenant_refused" ? "tenant" : "key",
        message: failure instanceof Error ? failure.message : "The sign-in did not work.",
      });
      if (code === "tenant_refused") setNeedsTenant(true);
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="relative isolate flex min-h-dvh overflow-hidden">
      <Backdrop left={false} />
      <main className="flex w-full max-w-xl flex-col justify-between gap-12 px-6 py-8 sm:px-14 sm:py-12">
        <Logo />
        <div>
          <h1 className="text-display font-normal">
            Your objectives.
            <br />
            Our multi-agent{" "}
            <span className="block font-serif text-[1.08em] italic text-lime">intelligence.</span>
          </h1>
          <form onSubmit={submit} noValidate className="mt-10 max-w-sm space-y-4">
            <Field
              id="key"
              label="API key"
              error={error?.field === "key" ? error.message : null}
              hint="It says which workspace you open and what you may do there."
            >
              {(field) => (
                <Input
                  {...field}
                  type="password"
                  autoComplete="current-password"
                  autoFocus
                  spellCheck={false}
                  value={key}
                  onChange={(event) => setKey(event.target.value)}
                  className="h-12 bg-ink/80"
                />
              )}
            </Field>
            {needsTenant && (
              <Field
                id="tenant"
                label="Workspace"
                error={error?.field === "tenant" ? error.message : null}
                hint="This server shares one key between workspaces."
              >
                {(field) => (
                  <Input
                    {...field}
                    autoComplete="organization"
                    spellCheck={false}
                    value={tenant}
                    onChange={(event) => setTenant(event.target.value)}
                    className="h-12 bg-ink/80"
                  />
                )}
              </Field>
            )}
            <Button type="submit" variant="lime" busy={sending || opening} className="h-12 w-full rounded-full text-lg">
              Sign in
            </Button>
          </form>
        </div>
        <p className="max-w-sm text-sm text-ivory-mute">
          The key is encrypted and kept by this server for 12 hours. Your browser does not store it. An operator
          creates keys on the command line of the backend.
        </p>
      </main>
    </div>
  );
}
