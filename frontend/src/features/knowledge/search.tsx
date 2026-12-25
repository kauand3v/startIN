"use client";

import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Empty, Loaded } from "@/components/ui/feedback";
import { Input } from "@/components/ui/field";
import { api } from "@/lib/api/client";
import { useDocuments, useWorkspace } from "@/lib/api/queries";
import { KnowledgeOff } from "./documents";

const TOP = 8;

/** The same search the agents use, to see what they would find. */
export function SearchDocuments() {
  const { data: workspace } = useWorkspace();
  const documents = useDocuments();
  const [text, setText] = useState("");
  const [asked, setAsked] = useState("");
  const results = useQuery({
    queryKey: ["search", asked],
    queryFn: ({ signal }) => api.search(asked, TOP, signal),
    enabled: asked !== "",
    staleTime: 60_000,
  });
  if (workspace && !workspace.features.knowledge) return <KnowledgeOff />;
  const ready = documents.data?.filter((d) => d.status === "ready").length;
  return (
    <div className="max-w-3xl">
      <form
        role="search"
        className="flex gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          setAsked(text.trim());
        }}
      >
        <label className="relative flex-1">
          <span className="sr-only">What to look for</span>
          <Search className="pointer-events-none absolute left-3 top-3 size-4 text-ivory-mute" aria-hidden="true" />
          <Input type="search" value={text} maxLength={2000} onChange={(e) => setText(e.target.value)} placeholder="Ask in your own words" className="pl-9" />
        </label>
        <Button type="submit" variant="ivory" busy={results.isFetching} disabled={!text.trim()}>
          Search
        </Button>
      </form>
      {asked === "" ? (
        <p className="py-6 text-ivory-soft">
          {ready === 0
            ? "No document is ready to be searched."
            : "Agents search your documents this way. Results are passages, ranked by how close their meaning is to your words."}
        </p>
      ) : (
        <Loaded query={results} isEmpty={(r) => r.results.length === 0} empty={<Empty title="Nothing was found">No passage is close enough to these words.</Empty>}>
          {({ results: found }) => (
            <ol className="mt-6" aria-label="Passages">
              {found.map((result) => (
                <li key={result.chunk_id} className="border-t border-line py-5">
                  <p className="flex flex-wrap items-baseline justify-between gap-x-4 text-sm">
                    <span className="min-w-0 break-words">
                      {result.filename}
                      {result.page !== null && <span className="text-ivory-mute">, page {result.page}</span>}
                    </span>
                    <span className="tabular text-ivory-mute" title="Closeness of meaning, as the index scores it. 1 is the closest.">
                      Match {result.score.toFixed(2)}
                    </span>
                  </p>
                  <p className="mt-2 whitespace-pre-line break-words text-ivory-soft">{result.text}</p>
                </li>
              ))}
            </ol>
          )}
        </Loaded>
      )}
    </div>
  );
}
