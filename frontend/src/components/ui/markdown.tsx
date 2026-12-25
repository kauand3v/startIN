"use client";

import { memo } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Citation } from "@/lib/api/schemas";
import { cn } from "@/lib/utils";

/**
 * Text written by a model. It is not trusted: raw HTML is not rendered, no
 * image is loaded (its address could carry data to another server), and a
 * link opens apart from this page. A label such as [S1] becomes a button when
 * the answer cites that source.
 */
export const Markdown = memo(function Markdown({
  text,
  citations = [],
  onCite,
  className,
}: {
  text: string;
  citations?: Citation[];
  onCite?: (citation: Citation) => void;
  className?: string;
}) {
  const byLabel = new Map(citations.map((c) => [c.label, c]));
  const linked = onCite
    ? text.replace(/\[([A-Z]\d{1,3})\](?!\()/g, (whole, label: string) =>
        byLabel.has(label) ? `[${label}](#cite-${label})` : whole,
      )
    : text;

  const components: Components = {
    a({ href, children }) {
      const cited = href?.startsWith("#cite-") ? byLabel.get(href.slice(6)) : undefined;
      if (cited && onCite) {
        return (
          <button
            type="button"
            onClick={() => onCite(cited)}
            title={`${cited.filename}${cited.page ? `, page ${cited.page}` : ""}`}
            className="mx-0.5 rounded bg-ink-strong px-1.5 text-xs text-lime hover:bg-ivory/20"
          >
            {children}
          </button>
        );
      }
      return (
        <a href={href} title={href} target="_blank" rel="noreferrer noopener" className="text-lime underline underline-offset-2">
          {children}
        </a>
      );
    },
    img: ({ alt }) => <span className="text-ivory-mute">[Image not shown{alt ? `: ${alt}` : ""}]</span>,
    h1: ({ children }) => <h3 className="mb-2 mt-6 text-xl font-medium first:mt-0">{children}</h3>,
    h2: ({ children }) => <h3 className="mb-2 mt-6 text-lg font-medium first:mt-0">{children}</h3>,
    h3: ({ children }) => <h4 className="mb-1.5 mt-5 text-base font-semibold first:mt-0">{children}</h4>,
    h4: ({ children }) => <h5 className="mb-1.5 mt-4 text-base font-medium first:mt-0">{children}</h5>,
    p: ({ children }) => <p className="my-3 first:mt-0 last:mb-0">{children}</p>,
    ul: ({ children }) => <ul className="my-3 list-disc space-y-1.5 pl-5 marker:text-ivory-mute">{children}</ul>,
    ol: ({ children }) => <ol className="my-3 list-decimal space-y-1.5 pl-5 marker:text-ivory-mute">{children}</ol>,
    blockquote: ({ children }) => (
      <blockquote className="my-3 border-l-2 border-line-strong pl-4 text-ivory-soft">{children}</blockquote>
    ),
    code: ({ children }) => (
      <code className="rounded bg-ink-tile px-1 py-0.5 font-mono text-[0.86em]">{children}</code>
    ),
    pre: ({ children }) => (
      <pre
        tabIndex={0}
        className="my-3 overflow-x-auto rounded-lg border border-line bg-ink p-3 text-sm [&_code]:bg-transparent [&_code]:p-0"
      >
        {children}
      </pre>
    ),
    table: ({ children }) => (
      <div className="my-3 overflow-x-auto">
        <table className="w-full border-collapse text-left text-sm">{children}</table>
      </div>
    ),
    th: ({ children }) => <th className="border-b border-line-strong px-2 py-1.5 font-medium">{children}</th>,
    td: ({ children }) => <td className="border-b border-line px-2 py-1.5 align-top">{children}</td>,
    hr: () => <hr className="my-5 border-line" />,
  };

  return (
    <div className={cn("max-w-[72ch] break-words text-base leading-relaxed", className)}>
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {linked}
      </ReactMarkdown>
    </div>
  );
});
