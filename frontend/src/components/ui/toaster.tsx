"use client";

import { CircleCheck, CircleX, Info, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";
import { useEffect } from "react";
import { useToasts, type Toast } from "@/stores/toasts";

const ICON = {
  good: <CircleCheck className="mt-0.5 size-4 shrink-0 text-lime" aria-hidden="true" />,
  bad: <CircleX className="mt-0.5 size-4 shrink-0 text-danger" aria-hidden="true" />,
  neutral: <Info className="mt-0.5 size-4 shrink-0 text-ivory-soft" aria-hidden="true" />,
};

export function Toaster() {
  const toasts = useToasts((s) => s.toasts);
  return (
    <div className="pointer-events-none fixed inset-x-4 top-20 z-[60] flex flex-col items-end gap-2 sm:left-auto sm:w-96">
      <AnimatePresence>
        {toasts.map((toast) => (
          <ToastRow key={toast.id} toast={toast} />
        ))}
      </AnimatePresence>
    </div>
  );
}

function ToastRow({ toast }: { toast: Toast }) {
  const dismiss = useToasts((s) => s.dismiss);
  useEffect(() => {
    // An error stays longer: it has to be read.
    const timer = setTimeout(() => dismiss(toast.id), toast.tone === "bad" ? 10_000 : 5_000);
    return () => clearTimeout(timer);
  }, [toast, dismiss]);
  return (
    <motion.div
      layout
      initial={{ opacity: 0, y: -12 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, transition: { duration: 0.12 } }}
      role={toast.tone === "bad" ? "alert" : "status"}
      className="pointer-events-auto flex w-full gap-3 rounded-tile border border-line-strong bg-ink-raised p-3.5 shadow-lift"
    >
      {ICON[toast.tone]}
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium">{toast.title}</p>
        {toast.detail && <p className="mt-0.5 break-words text-sm text-ivory-soft">{toast.detail}</p>}
        {toast.href && (
          <Link
            href={toast.href}
            onClick={() => dismiss(toast.id)}
            className="mt-1.5 inline-block text-sm text-lime underline underline-offset-2"
          >
            Open it
          </Link>
        )}
      </div>
      <button
        type="button"
        aria-label="Dismiss"
        onClick={() => dismiss(toast.id)}
        className="-m-1 h-6 p-1 text-ivory-mute hover:text-ivory"
      >
        <X className="size-4" />
      </button>
    </motion.div>
  );
}
