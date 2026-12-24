"use client";

import { CloudOff, RotateCw } from "lucide-react";
import type { ReactNode } from "react";
import { ApiError } from "@/lib/api/client";
import { cn } from "@/lib/utils";
import { Button } from "./button";

/** What a place looks like before it has anything, and what to do about it. */
export function Empty({
  title,
  children,
  action,
  className,
}: {
  title: string;
  children?: ReactNode;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("flex max-w-md flex-col items-start gap-2 py-8", className)}>
      <p className="text-lg font-medium">{title}</p>
      {children && <div className="text-base text-ivory-soft">{children}</div>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

/** A capability the operator has not turned on. Never shown as if it were broken or empty. */
export function FeatureOff({ name, setting, children }: { name: string; setting: string; children?: ReactNode }) {
  return (
    <Empty title={`${name} is turned off on this server`}>
      {children}
      <p className="mt-2">
        An operator turns it on with <code className="font-mono text-sm text-ivory">{setting}</code>.
      </p>
    </Empty>
  );
}

export function NotAllowed({ children }: { children: ReactNode }) {
  return <Empty title="Your role cannot see this">{children}</Empty>;
}

export function ErrorNote({
  error,
  retry,
  title,
  className,
}: {
  error: unknown;
  retry?: () => void;
  title?: string;
  className?: string;
}) {
  const down = error instanceof ApiError && error.unavailable;
  return (
    <div role="alert" className={cn("flex max-w-lg flex-col items-start gap-3 py-8", className)}>
      <p className="flex items-center gap-2 text-lg font-medium">
        <CloudOff className="size-5 text-danger" aria-hidden="true" />
        {title ?? (down ? "The backend is not answering" : "This could not be loaded")}
      </p>
      <p className="text-base text-ivory-soft">
        {error instanceof Error ? error.message : "Something went wrong."}
        {down && " It is tried again on its own."}
      </p>
      {retry && (
        <Button size="sm" onClick={retry}>
          <RotateCw className="size-3.5" aria-hidden="true" />
          Try again
        </Button>
      )}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return (
    <div
      className={cn(
        "animate-sheen rounded-md bg-[linear-gradient(100deg,rgb(var(--ivory)/0.05)_40%,rgb(var(--ivory)/0.11)_50%,rgb(var(--ivory)/0.05)_60%)] bg-[length:200%_100%]",
        className,
      )}
    />
  );
}

export function SkeletonRows({ rows = 5, className }: { rows?: number; className?: string }) {
  return (
    <div role="status" className={cn("space-y-3 py-4", className)}>
      <span className="sr-only">Loading</span>
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className="h-11 w-full" />
      ))}
    </div>
  );
}

type Loadable<T> = { data: T | undefined; error: unknown; isPending: boolean; refetch: () => unknown };

/**
 * The four states of anything loaded: waiting, failed, empty and there. Data
 * that is already on screen stays when a later refresh fails.
 */
export function Loaded<T>({
  query,
  children,
  rows,
  isEmpty,
  empty,
}: {
  query: Loadable<T>;
  children: (data: T) => ReactNode;
  rows?: number;
  isEmpty?: (data: T) => boolean;
  empty?: ReactNode;
}) {
  if (query.data === undefined) {
    if (query.error) return <ErrorNote error={query.error} retry={() => void query.refetch()} />;
    return <SkeletonRows rows={rows} />;
  }
  if (isEmpty?.(query.data)) return empty;
  return children(query.data);
}
