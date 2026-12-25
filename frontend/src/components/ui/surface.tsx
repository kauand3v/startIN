"use client";

import { Check, Copy } from "lucide-react";
import { Tabs as RadixTabs } from "radix-ui";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { formatJson } from "@/lib/format";
import { cn } from "@/lib/utils";
import { Tooltip } from "./tooltip";

/** A named part of a page. Parts are told apart by space and a line, not by boxes. */
export function Section({
  title,
  description,
  action,
  children,
  className,
}: {
  title: string;
  description?: ReactNode;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  const id = useId();
  return (
    <section aria-labelledby={id} className={cn("border-t border-line pt-6", className)}>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div className="max-w-2xl">
          <h2 id={id} className="text-lg font-medium">{title}</h2>
          {description && <div className="mt-0.5 text-sm text-ivory-mute">{description}</div>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}

/** Facts as name and value. */
export function Facts({ items, className }: { items: [name: string, value: ReactNode][]; className?: string }) {
  return (
    <dl className={cn("grid grid-cols-[minmax(7rem,auto)_1fr] gap-x-6 gap-y-2.5 text-sm", className)}>
      {items.map(([name, value]) => (
        <div key={name} className="contents">
          <dt className="text-ivory-mute">{name}</dt>
          <dd className="min-w-0 break-words text-ivory">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Kbd({ children }: { children: ReactNode }) {
  return (
    <kbd className="inline-grid h-5 min-w-5 place-items-center rounded border border-line-strong bg-ink-tile px-1 font-sans text-2xs text-ivory-soft">
      {children}
    </kbd>
  );
}

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  return (
    <Tooltip text={copied ? "Copied" : label}>
      <button
        type="button"
        aria-label={copied ? "Copied" : label}
        className="inline-grid size-7 place-items-center rounded-md text-ivory-mute hover:bg-ivory/[0.07] hover:text-ivory"
        onClick={async () => {
          await navigator.clipboard.writeText(text);
          setCopied(true);
          clearTimeout(timer.current);
          timer.current = setTimeout(() => setCopied(false), 1500);
        }}
      >
        {copied ? <Check className="size-3.5 text-lime" /> : <Copy className="size-3.5" />}
      </button>
    </Tooltip>
  );
}

/** Arguments, results and other data, as the backend sent it. Always text, never markup. */
export function Data({ value, className }: { value: unknown; className?: string }) {
  const text = formatJson(value);
  return (
    <div className={cn("group relative rounded-lg border border-line bg-ink", className)}>
      <pre tabIndex={0} className="max-h-80 overflow-auto whitespace-pre-wrap break-words p-3 pr-10 font-mono text-xs text-ivory-soft">
        {text}
      </pre>
      <span className="absolute right-1.5 top-1.5">
        <CopyButton text={text} />
      </span>
    </div>
  );
}

export function Tabs({
  tabs,
  value,
  onChange,
  label,
}: {
  tabs: { value: string; label: string; count?: number; content: ReactNode }[];
  value: string;
  onChange: (value: string) => void;
  label: string;
}) {
  return (
    <RadixTabs.Root value={value} onValueChange={onChange}>
      <RadixTabs.List aria-label={label} className="flex gap-6 overflow-x-auto border-b border-line">
        {tabs.map((tab) => (
          <RadixTabs.Trigger
            key={tab.value}
            value={tab.value}
            className="-mb-px flex shrink-0 items-center gap-2 border-b-2 border-transparent pb-3 pt-1 text-base text-ivory-mute transition-colors hover:text-ivory data-[state=active]:border-lime data-[state=active]:text-ivory"
          >
            {tab.label}
            {tab.count !== undefined && tab.count > 0 && (
              <span className="tabular rounded-full bg-ink-strong px-1.5 text-xs text-ivory">{tab.count}</span>
            )}
          </RadixTabs.Trigger>
        ))}
      </RadixTabs.List>
      {tabs.map((tab) => (
        <RadixTabs.Content key={tab.value} value={tab.value} className="pt-6 focus-visible:outline-none">
          {tab.content}
        </RadixTabs.Content>
      ))}
    </RadixTabs.Root>
  );
}
