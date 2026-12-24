"use client";

import { WifiOff } from "lucide-react";
import { usePathname } from "next/navigation";
import { Dialog as Radix } from "radix-ui";
import { useState, type ReactNode } from "react";
import { CommandPalette } from "@/features/palette/command-palette";
import { ShortcutsDialog } from "@/features/palette/shortcuts-dialog";
import { useShortcuts } from "@/features/palette/use-shortcuts";
import { ApiError } from "@/lib/api/client";
import { useRunAnnouncements } from "@/hooks/use-run-announcements";
import { useWorkspace } from "@/lib/api/queries";
import { cn } from "@/lib/utils";
import { useUi } from "@/stores/ui";
import { Sidebar } from "./sidebar";
import { TopBar } from "./topbar";

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const collapsed = useUi((s) => s.sidebarCollapsed);
  const mode = useUi((s) => s.mode);
  const [drawer, setDrawer] = useState(false);
  useShortcuts();
  useRunAnnouncements();

  // The Command Center can take the whole screen. No other page does.
  const bare = pathname === "/" && mode === "immersive";

  return (
    <div className="flex h-dvh overflow-hidden">
      <a
        href="#main"
        className="sr-only z-[80] rounded-lg bg-lime px-4 py-2 font-medium text-ink focus:not-sr-only focus:fixed focus:left-4 focus:top-4"
      >
        Skip to the content
      </a>
      {!bare && (
        <aside
          className={cn(
            "hidden shrink-0 transition-[width] duration-300 ease-orbit md:block",
            collapsed ? "w-[4.25rem]" : "w-[4.25rem] xl:w-[13.75rem]",
          )}
        >
          <Sidebar />
        </aside>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        {!bare && <TopBar onOpenNavigation={() => setDrawer(true)} />}
        <ConnectionBanner />
        {/* In the order of the keyboard: a page without a link or a button still has to be scrolled. */}
        <main id="main" tabIndex={0} className="relative min-h-0 flex-1 overflow-y-auto focus-visible:-outline-offset-2">
          {children}
        </main>
      </div>

      <Radix.Root open={drawer} onOpenChange={setDrawer}>
        <Radix.Portal>
          <Radix.Overlay className="fixed inset-0 z-40 bg-black/70" />
          <Radix.Content aria-describedby={undefined} className="fixed inset-y-0 left-0 z-50 w-72 shadow-lift">
            <Radix.Title className="sr-only">Navigation</Radix.Title>
            <Sidebar drawer onNavigate={() => setDrawer(false)} />
          </Radix.Content>
        </Radix.Portal>
      </Radix.Root>
      <CommandPalette />
      <ShortcutsDialog />
    </div>
  );
}

/** Says that what is on screen may be old. Without it, a stopped backend would look like a quiet one. */
function ConnectionBanner() {
  const { error, failureReason } = useWorkspace();
  const reason = error ?? failureReason;
  if (!(reason instanceof ApiError) || !reason.unavailable) return null;
  return (
    <div role="alert" className="flex items-center gap-2.5 border-b border-danger/40 bg-danger/10 px-6 py-2 text-sm">
      <WifiOff className="size-4 shrink-0 text-danger" aria-hidden="true" />
      <span>
        {reason.message} What you see may be out of date. It is tried again on its own.
      </span>
    </div>
  );
}
