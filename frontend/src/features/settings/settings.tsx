"use client";

import Link from "next/link";
import { useState } from "react";
import { Page } from "@/components/shell/page";
import { Button } from "@/components/ui/button";
import { Loaded } from "@/components/ui/feedback";
import { Segmented } from "@/components/ui/field";
import { Facts, Section } from "@/components/ui/surface";
import { useReducedMotion } from "@/hooks/use-reduced-motion";
import { useSignOut } from "@/hooks/use-sign-out";
import { useWorkspace } from "@/lib/api/queries";
import { humanize } from "@/lib/format";
import { PANEL, useUi } from "@/stores/ui";

export function Settings() {
  const ui = useUi();
  const still = useReducedMotion();
  const workspace = useWorkspace();
  const signOut = useSignOut();
  const [leaving, setLeaving] = useState(false);
  const changed = ui.motion !== "system" || ui.sidebarCollapsed || ui.panelWidth !== PANEL.initial || ui.mode !== "command";
  return (
    <Page title="Settings" lead="How the Control Center looks and behaves for you. These are kept in this browser only.">
      <div className="space-y-12">
        <Section title="Interface">
          <div className="divide-y divide-line">
            <Setting title="Motion" about={ui.motion === "system" ? `Follows your device, which asks for ${still ? "less" : "full"} motion.` : ui.motion === "reduce" ? "Agents stand still, and changes appear at once." : "Agents move, whatever your device asks for."}>
              <Segmented
                label="Motion"
                value={ui.motion}
                onChange={ui.setMotion}
                options={[
                  { value: "system", label: "As my device" },
                  { value: "reduce", label: "Reduced" },
                  { value: "full", label: "Full" },
                ]}
              />
            </Setting>
            <Setting title="Navigation" about="With names, or icons only. The [ key switches it too.">
              <Segmented
                label="Navigation"
                value={ui.sidebarCollapsed ? "icons" : "names"}
                onChange={(value) => (value === "icons") !== ui.sidebarCollapsed && ui.toggleSidebar()}
                options={[
                  { value: "names", label: "Names" },
                  { value: "icons", label: "Icons" },
                ]}
              />
            </Setting>
            <Setting title="Command Center opens in" about="Immersive is chosen from the Command Center each time, because it hides the navigation.">
              <Segmented
                label="Command Center opens in"
                value={ui.mode === "focus" ? "focus" : "command"}
                onChange={ui.setMode}
                options={[
                  { value: "command", label: "Command" },
                  { value: "focus", label: "Focus" },
                ]}
              />
            </Setting>
            <Setting title="Start again" about="Puts these choices and the width of the activity panel back to how they came.">
              <Button
                disabled={!changed}
                onClick={() => {
                  ui.setMotion("system");
                  ui.setPanelWidth(PANEL.initial);
                  ui.setMode("command");
                  if (ui.sidebarCollapsed) ui.toggleSidebar();
                }}
              >
                Reset
              </Button>
            </Setting>
            <Setting title="Keyboard" about="Most places and actions have a shortcut.">
              <Button onClick={() => ui.setShortcutsOpen(true)}>See the shortcuts</Button>
            </Setting>
          </div>
        </Section>
        <Section title="Session" description="Your key is encrypted in a cookie that scripts on this page cannot read. It is never kept in this browser in the clear.">
          <Loaded query={workspace} rows={3}>
            {({ principal }) => (
              <Facts
                items={[
                  ["Key", principal.name],
                  ["Role", humanize(principal.role)],
                  ["Workspace", principal.tenant_id ?? "None chosen"],
                ]}
              />
            )}
          </Loaded>
          <div className="mt-6 flex flex-wrap gap-2">
            <Button
              busy={leaving}
              onClick={async () => {
                setLeaving(true);
                await signOut();
                setLeaving(false);
              }}
            >
              Sign out
            </Button>
            <Button asChild variant="ghost">
              <Link href="/governance?tab=permissions">What my role allows</Link>
            </Button>
          </div>
        </Section>
        <Section title="Set on the server">
          <p className="max-w-2xl text-ivory-soft">
            Models, tools, limits, keys and roles belong to whoever runs this server, and cannot be changed from the browser. You can read them in{" "}
            <Link href="/integrations" className="text-lime underline underline-offset-2">
              Integrations
            </Link>
            ,{" "}
            <Link href="/system" className="text-lime underline underline-offset-2">
              System
            </Link>{" "}
            and{" "}
            <Link href="/governance?tab=permissions" className="text-lime underline underline-offset-2">
              Governance
            </Link>
            .
          </p>
        </Section>
      </div>
    </Page>
  );
}

function Setting({ title, about, children }: { title: string; about: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-10 gap-y-3 py-5 first:pt-0">
      <div className="max-w-md">
        <p>{title}</p>
        <p className="mt-0.5 text-sm text-ivory-mute">{about}</p>
      </div>
      {children}
    </div>
  );
}
