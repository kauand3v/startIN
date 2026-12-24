"use client";

import { Page } from "@/components/shell/page";
import { Tabs } from "@/components/ui/surface";
import { useQueryState } from "@/hooks/use-query-state";
import { Documents } from "./documents";
import { Memory } from "./memory";
import { SearchDocuments } from "./search";

export function Knowledge() {
  const [tab, setTab] = useQueryState("tab", "documents");
  return (
    <Page title="Knowledge" lead="What agents can read from, and what they remember.">
      <Tabs
        label="Knowledge"
        value={tab}
        onChange={setTab}
        tabs={[
          { value: "documents", label: "Documents", content: <Documents /> },
          { value: "search", label: "Search", content: <SearchDocuments /> },
          { value: "memory", label: "Memory", content: <Memory /> },
        ]}
      />
    </Page>
  );
}
