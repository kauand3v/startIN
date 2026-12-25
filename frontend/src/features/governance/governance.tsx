"use client";

import { Page } from "@/components/shell/page";
import { Tabs } from "@/components/ui/surface";
import { useQueryState } from "@/hooks/use-query-state";
import { useDoubts, usePendingApprovals } from "@/lib/api/queries";
import { Approvals } from "./approvals";
import { Audit } from "./audit";
import { Permissions } from "./permissions";

export function Governance() {
  const [tab, setTab] = useQueryState("tab", "approvals");
  const waiting = usePendingApprovals().length + useDoubts().length;
  return (
    <Page title="Governance" lead="What needs a person, who may do what, and a record of what was done.">
      <Tabs
        label="Governance"
        value={tab}
        onChange={setTab}
        tabs={[
          { value: "approvals", label: "Approvals", count: waiting, content: <Approvals /> },
          { value: "permissions", label: "Permissions", content: <Permissions /> },
          { value: "audit", label: "Audit log", content: <Audit /> },
        ]}
      />
    </Page>
  );
}
