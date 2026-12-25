"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MotionConfig } from "motion/react";
import { useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { Toaster } from "@/components/ui/toaster";
import { TooltipProvider } from "@/components/ui/tooltip";
import { useReducedMotion } from "@/hooks/use-reduced-motion";
import { setSignedOutHandler } from "@/lib/api/client";
import { shouldRetry } from "@/lib/api/queries";
import { useComposer } from "@/stores/composer";
import { useUi } from "@/stores/ui";

export function Providers({ children }: { children: ReactNode }) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: { retry: shouldRetry, retryDelay: (n) => Math.min(1_000 * 2 ** n, 8_000) },
          mutations: { retry: false },
        },
      }),
  );
  const router = useRouter();

  useEffect(() => {
    void useUi.persist.rehydrate();
  }, []);

  // The key stopped working: forget what was loaded with it and show the sign-in. The words of
  // the draft stay for whoever wrote them. What it pointed to belongs to that workspace, and goes.
  useEffect(() => {
    setSignedOutHandler(() => {
      client.clear();
      useUi.getState().setCurrentRun(undefined);
      const { objective, reset } = useComposer.getState();
      reset({ objective });
      router.refresh();
    });
    return () => setSignedOutHandler(() => {});
  }, [client, router]);

  return (
    <QueryClientProvider client={client}>
      <Motion>
        <TooltipProvider delayDuration={300}>
          {children}
          <Toaster />
        </TooltipProvider>
      </Motion>
    </QueryClientProvider>
  );
}

function Motion({ children }: { children: ReactNode }) {
  const reduced = useReducedMotion();
  useEffect(() => {
    document.documentElement.dataset.motion = reduced ? "reduce" : "full";
  }, [reduced]);
  return <MotionConfig reducedMotion={reduced ? "always" : "never"}>{children}</MotionConfig>;
}
