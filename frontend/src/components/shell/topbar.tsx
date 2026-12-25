"use client";

import { Bell, ChevronDown, Keyboard, Layers, LogOut, Menu as MenuIcon, Search, SlidersHorizontal } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useNow } from "@/hooks/use-now";
import { useSystemStatus } from "@/hooks/use-system-status";
import { api } from "@/lib/api/client";
import { useApprovals, useDoubts, useRuns, useWorkspace } from "@/lib/api/queries";
import { isWaiting } from "@/lib/execution";
import { formatAgo, humanize } from "@/lib/format";
import { cn } from "@/lib/utils";
import { toast } from "@/stores/toasts";
import { useSignOut } from "@/hooks/use-sign-out";
import { useUi } from "@/stores/ui";
import { AgentGlyph } from "../agents/glyph";
import { Menu, MenuDivider, MenuItem, MenuLabel } from "../ui/overlay";
import { StatusMark, TONE_TEXT } from "../ui/status";
import { Tooltip } from "../ui/tooltip";
import { Skeleton } from "../ui/feedback";

export function TopBar({ onOpenNavigation }: { onOpenNavigation: () => void }) {
  const setPalette = useUi((s) => s.setPaletteOpen);
  return (
    <header className="relative z-20 flex h-[4.5rem] shrink-0 items-center gap-1.5 border-b sm:gap-3 border-line px-4 sm:px-6">
      <button
        type="button"
        onClick={onOpenNavigation}
        aria-label="Open the navigation"
        className="grid size-10 place-items-center rounded-lg text-ivory-soft hover:bg-ivory/[0.06] md:hidden"
      >
        <MenuIcon className="size-5" />
      </button>
      <WorkspaceMenu />
      <button
        type="button"
        onClick={() => setPalette(true)}
        aria-keyshortcuts="Control+K Meta+K"
        className="flex h-10 items-center gap-2.5 rounded-lg px-3 text-sm text-ivory-mute hover:bg-ivory/[0.05] hover:text-ivory"
      >
        <Search className="size-4" aria-hidden="true" />
        <span className="whitespace-nowrap max-lg:sr-only">Search or run a command</span>
        <span aria-hidden="true" className="hidden whitespace-nowrap rounded border border-line-strong px-1.5 text-2xs lg:inline">Ctrl K</span>
      </button>
      <div className="ml-auto flex items-center gap-1 sm:gap-3">
        <SystemStatusLink />
        <span aria-hidden="true" className="mx-1 hidden h-5 w-px bg-line-strong sm:block" />
        <Notifications />
        <Account />
      </div>
    </header>
  );
}

function WorkspaceMenu() {
  const { data } = useWorkspace();
  const signOut = useSignOut();
  return (
    <Menu
      align="start"
      trigger={
        <button
          type="button"
          className="flex h-11 min-w-0 max-w-64 items-center gap-2 rounded-lg border border-line bg-ink-raised px-3 sm:gap-3 sm:px-3.5 text-base hover:border-line-strong sm:min-w-56"
        >
          <Layers className="size-4 shrink-0 text-ivory-soft max-sm:hidden" aria-hidden="true" />
          <span className="min-w-0 flex-1 truncate text-left">
            {data ? (data.principal.tenant_id ?? "Workspace") : <Skeleton className="h-4 w-24" />}
          </span>
          <ChevronDown className="size-4 shrink-0 text-ivory-mute" aria-hidden="true" />
        </button>
      }
    >
      <MenuLabel>Workspace</MenuLabel>
      <div className="px-2.5 pb-2 text-sm">
        <p className="font-medium">{data?.principal.tenant_id ?? "–"}</p>
        <p className="text-ivory-mute">
          {data ? `${humanize(data.environment)} server, version ${data.version}` : "Loading"}
        </p>
      </div>
      <MenuDivider />
      <MenuItem asChild>
        <Link href="/workspace">
          <Layers className="size-4 text-ivory-mute" />
          Conversations and images
        </Link>
      </MenuItem>
      <MenuItem onSelect={signOut}>
        <LogOut className="size-4 text-ivory-mute" />
        Open another workspace
      </MenuItem>
    </Menu>
  );
}

function SystemStatusLink() {
  const status = useSystemStatus();
  return (
    <Tooltip text={status.detail ?? "Database, cache, vectors and models"} side="bottom">
      <Link
        href="/system"
        aria-label={`${status.label}. Open System`}
        className="flex h-10 items-center gap-2.5 rounded-lg px-2 text-sm hover:bg-ivory/[0.05]"
      >
        <span className={cn("contents", TONE_TEXT[status.tone])}>
          <StatusMark icon={status.tone === "good" ? "dot" : status.tone === "bad" ? "cross" : status.tone === "quiet" ? "dot" : "warning"} />
        </span>
        <span className="hidden whitespace-nowrap lg:inline">{status.label}</span>
      </Link>
    </Tooltip>
  );
}

const RECENT_MS = 24 * 3_600_000;

/** What needs somebody: requests waiting for a decision, and executions that failed in the last day. */
function Notifications() {
  const router = useRouter();
  const now = useNow(30_000);
  const waiting = (useApprovals().data ?? []).filter((a) => isWaiting(a, now || undefined));
  const doubts = useDoubts();
  const needed = waiting.length + doubts.length;
  const failed = (useRuns().data ?? [])
    .filter((run) => run.status === "failed" && now - new Date(run.finished_at ?? run.created_at).getTime() < RECENT_MS)
    .slice(0, 5);
  const label =
    needed > 0 ? `Notifications, ${needed} waiting for a decision` : "Notifications";
  return (
    <Menu
      className="w-80"
      trigger={
        <button
          type="button"
          aria-label={label}
          className="relative grid size-10 place-items-center rounded-lg text-ivory-soft hover:bg-ivory/[0.06] hover:text-ivory"
        >
          <Bell className="size-5" strokeWidth={1.7} />
          {needed > 0 && <span className="absolute right-2 top-2 size-2.5 rounded-full border-2 border-ink bg-coral" />}
        </button>
      }
    >
      <MenuLabel>Waiting for a decision</MenuLabel>
      {needed === 0 && <p className="px-2.5 pb-2 text-sm text-ivory-soft">Nothing is waiting.</p>}
      {waiting.slice(0, 6).map((approval) => (
        <MenuItem key={approval.id} onSelect={() => router.push(`/governance?approval=${approval.id}`)}>
          <AgentGlyph name={approval.agent ?? "system"} />
          <span className="min-w-0 flex-1">
            <span className="block truncate">{approval.tool}</span>
            <span className="block text-xs text-ivory-mute">
              {humanize(approval.agent ?? "An agent")}, {formatAgo(approval.created_at, now)}
            </span>
          </span>
        </MenuItem>
      ))}
      {doubts.slice(0, 6).map((doubt) => (
        <MenuItem key={doubt.id} onSelect={() => router.push(doubt.run_id ? `/executions/${doubt.run_id}` : "/governance")}>
          <AgentGlyph name={doubt.agent ?? "system"} />
          <span className="min-w-0 flex-1">
            <span className="block truncate">Did {doubt.tool} happen?</span>
            <span className="block text-xs text-ivory-mute">Needs checking, {formatAgo(doubt.started_at ?? doubt.created_at, now)}</span>
          </span>
        </MenuItem>
      ))}
      <MenuDivider />
      <MenuLabel>Failed in the last day</MenuLabel>
      {failed.length === 0 && <p className="px-2.5 pb-2 text-sm text-ivory-soft">No execution failed.</p>}
      {failed.map((run) => (
        <MenuItem key={run.id} onSelect={() => router.push(`/executions/${run.id}`)}>
          <StatusMark icon="cross" className="text-danger" />
          <span className="min-w-0 flex-1">
            <span className="block truncate">{run.objective}</span>
            <span className="block text-xs text-ivory-mute">{formatAgo(run.finished_at, now)}</span>
          </span>
        </MenuItem>
      ))}
    </Menu>
  );
}

function Account() {
  const { data } = useWorkspace();
  const setShortcuts = useUi((s) => s.setShortcutsOpen);
  const signOut = useSignOut();
  const name = data?.principal.name ?? "";
  const initials = name
    .split(/[\s._-]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((word) => word[0]!.toUpperCase())
    .join("");
  return (
    <Menu
      trigger={
        <button
          type="button"
          className="flex items-center gap-2 rounded-full p-0.5 hover:bg-ivory/[0.06] sm:pr-2"
        >
          <span aria-hidden="true" className="grid size-9 place-items-center rounded-full bg-ivory text-sm font-semibold text-ink">
            {initials || "–"}
          </span>
          <span className="sr-only">Account{name && `: ${name}`}</span>
          <ChevronDown className="hidden size-4 text-ivory-mute sm:block" aria-hidden="true" />
        </button>
      }
    >
      <div className="px-2.5 pb-2 pt-1.5 text-sm">
        <p className="font-medium">{name || "Loading"}</p>
        {data && <p className="text-ivory-mute">{humanize(data.principal.role)} of {data.principal.tenant_id}</p>}
      </div>
      <MenuDivider />
      <MenuItem asChild>
        <Link href="/settings">
          <SlidersHorizontal className="size-4 text-ivory-mute" />
          Settings
        </Link>
      </MenuItem>
      <MenuItem onSelect={() => setShortcuts(true)}>
        <Keyboard className="size-4 text-ivory-mute" />
        Keyboard shortcuts
      </MenuItem>
      <MenuDivider />
      <MenuItem onSelect={signOut}>
        <LogOut className="size-4 text-ivory-mute" />
        Sign out
      </MenuItem>
    </Menu>
  );
}
