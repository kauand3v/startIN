"use client";

import { useEffect } from "react";
import { Button } from "@/components/ui/button";

/** Catches what no part of the page caught, so that a fault never leaves a blank screen. */
export default function ErrorPage({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);
  return (
    <div role="alert" className="mx-auto flex min-h-[60dvh] max-w-lg flex-col items-start justify-center gap-4 p-6">
      <h1 className="text-2xl font-medium">This page stopped working</h1>
      <p className="text-ivory-soft">
        The fault is in the interface. Executions go on in the backend, and nothing was lost.
        {error.digest && <span className="mt-2 block text-sm text-ivory-mute">Reference: {error.digest}</span>}
      </p>
      <Button variant="ivory" onClick={reset}>
        Load it again
      </Button>
    </div>
  );
}
