"use client";

import { useState } from "react";
import type { Citation, Run } from "@/lib/api/schemas";
import { humanize, plural } from "@/lib/format";
import { cn } from "@/lib/utils";
import { Markdown } from "../ui/markdown";
import { StatusMark } from "../ui/status";
import { CopyButton } from "../ui/surface";

/** The answer of an execution, what the Reviewer said of it, and where it comes from. */
export function RunResult({ run }: { run: Run }) {
  const [cited, setCited] = useState<string | null>(null);
  return (
    <div className="space-y-6">
      {run.error && (
        <div role="alert" className="flex gap-3 rounded-tile border border-danger/40 bg-danger/10 p-4">
          <StatusMark icon="cross" className="mt-0.5 text-danger" />
          <div className="min-w-0">
            <p className="font-medium">{run.status === "cancelled" ? "Cancelled" : "The execution failed"}</p>
            <p className="mt-0.5 break-words text-sm text-ivory-soft">{run.error}</p>
          </div>
        </div>
      )}
      {run.guardian_findings.length > 0 && (
        <div className="rounded-tile border border-danger/40 p-4">
          <p className="font-medium">What the Guardian blocked</p>
          <ul className="mt-2 space-y-1.5 text-sm text-ivory-soft">
            {run.guardian_findings.map((finding, i) => (
              <li key={i}>
                <span className="text-ivory">{humanize(finding.rule)}</span>
                {finding.target && ` in the ${finding.target}`}
                {finding.detail && `: ${finding.detail}`}
              </li>
            ))}
          </ul>
        </div>
      )}
      {run.output && (
        <div className="relative pr-9">
          <span className="absolute right-0 top-0">
            <CopyButton text={run.output} label="Copy the result" />
          </span>
          <Markdown text={run.output} citations={run.citations} onCite={(c) => setCited(c.label)} />
        </div>
      )}
      {!run.output && !run.error && <p className="text-ivory-soft">There is no result yet.</p>}
      <ReviewNote run={run} />
      {run.citations.length > 0 && <Citations citations={run.citations} highlighted={cited} />}
    </div>
  );
}

export function ReviewNote({ run }: { run: Run }) {
  if (!run.review) return null;
  const { verdict, image_content_checked } = run.review;
  return (
    <div className={cn("border-l-2 pl-4", verdict.approved ? "border-lime" : "border-amber")}>
      <p className="font-medium">
        {verdict.approved ? "The Reviewer accepted this result" : "The Reviewer raised issues with this result"}
      </p>
      {verdict.summary && <p className="mt-1 text-sm text-ivory-soft">{verdict.summary}</p>}
      {verdict.issues.length > 0 && (
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-ivory-soft">
          {verdict.issues.map((issue, i) => (
            <li key={i}>{issue}</li>
          ))}
        </ul>
      )}
      {image_content_checked === false && (
        <p className="mt-2 text-sm text-amber">The Reviewer did not see the images. What the result says about them was not checked.</p>
      )}
    </div>
  );
}

export function Citations({ citations, highlighted }: { citations: Citation[]; highlighted?: string | null }) {
  return (
    <div>
      <h3 className="mb-2 text-sm font-medium text-ivory-soft">{plural(citations.length, "source")}</h3>
      <ul className="space-y-2">
        {citations.map((citation) => (
          <li
            key={citation.label}
            ref={(node) => {
              if (node && citation.label === highlighted) node.scrollIntoView({ block: "nearest", behavior: "smooth" });
            }}
            className={cn(
              "rounded-tile border p-3 text-sm transition-colors",
              citation.label === highlighted ? "border-lime bg-lime/[0.06]" : "border-line",
            )}
          >
            <p className="flex flex-wrap items-baseline gap-x-2">
              <span className="font-medium text-lime">{citation.label}</span>
              <span className="break-all">{citation.filename}</span>
              {citation.page !== null && <span className="text-ivory-mute">page {citation.page}</span>}
            </p>
            {citation.excerpt && <p className="mt-1 text-ivory-soft">{citation.excerpt}</p>}
          </li>
        ))}
      </ul>
    </div>
  );
}

