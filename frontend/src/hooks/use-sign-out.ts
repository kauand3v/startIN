"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api/client";
import { useComposer } from "@/stores/composer";
import { toast } from "@/stores/toasts";
import { useUi } from "@/stores/ui";

/** Ends the session and forgets everything the page had loaded with it, and the draft. The next person may be another. */
export function useSignOut() {
  const client = useQueryClient();
  const router = useRouter();
  return async () => {
    try {
      await api.signOut();
      client.clear();
      useUi.getState().setCurrentRun(undefined);
      useComposer.getState().reset();
      router.refresh();
    } catch (error) {
      toast.bad("You are still signed in", error);
    }
  };
}
