"use client";

import { ArrowUpRight, PanelLeftClose, PanelLeftOpen } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useMediaQuery } from "@/hooks/use-media-query";
import { useDoubts, usePendingApprovals, useWorkspace } from "@/lib/api/queries";
import { cn } from "@/lib/utils";
import { useUi } from "@/stores/ui";
import { Tooltip } from "../ui/tooltip";
import { Logo } from "./logo";
import { DESTINATIONS, isCurrent } from "./navigation";

/** The navigation of the product. `drawer`: inside the panel that small screens open. */
export function Sidebar({ drawer = false, onNavigate }: { drawer?: boolean; onNavigate?: () => void }) {
  const pathname = usePathname();
  const roomy = useMediaQuery("(min-width: 1280px)", true);
  const collapsed = (useUi((s) => s.sidebarCollapsed) || !roomy) && !drawer;
  const toggle = useUi((s) => s.toggleSidebar);
  const pending = usePendingApprovals().length + useDoubts().length;
  const version = useWorkspace().data?.version;

  return (
    <div className={cn("flex h-full flex-col bg-ink-side", drawer ? "w-full" : "border-r border-line")}>
      <div className={cn("flex h-[4.5rem] shrink-0 items-center", collapsed ? "justify-center" : "px-6")}>
        <Link href="/" onClick={onNavigate} aria-label="startIN, overview" className="rounded-md">
          <Logo compact={collapsed} />
        </Link>
      </div>

      <nav aria-label="Main" className="min-h-0 flex-1 overflow-y-auto py-3">
        <ul className="space-y-0.5">
          {DESTINATIONS.map(({ href, label, icon: Icon }) => {
            const current = isCurrent(href, pathname);
            const count = href === "/governance" ? pending : 0;
            return (
              <li key={href} className={cn(collapsed ? "px-2" : "pl-0 pr-2")}>
                <Tooltip text={label} side="right" disabled={!collapsed}>
                  <Link
                    href={href}
                    onClick={onNavigate}
                    aria-current={current ? "page" : undefined}
                    className={cn(
                      "group relative flex h-11 items-center gap-4 text-base transition-colors focus-visible:-outline-offset-2",
                      collapsed ? "justify-center rounded-tile" : "rounded-r-tile pl-7 pr-3",
                      current ? "bg-ink-tile text-ivory" : "text-ivory-soft hover:bg-ivory/[0.04] hover:text-ivory",
                    )}
                  >
                    <span
                      aria-hidden="true"
                      className={cn(
                        "absolute left-0 top-1/2 w-[3px] -translate-y-1/2 rounded-r bg-lime transition-[height] duration-300 ease-orbit",
                        current ? "h-full" : "h-0",
                      )}
                    />
                    <Icon className="size-5 shrink-0" strokeWidth={1.6} aria-hidden="true" />
                    <span className={collapsed ? "sr-only" : "flex-1 truncate"}>{label}</span>
                    {count > 0 && <span className="sr-only">, {count} waiting</span>}
                    {count > 0 && (
                      <span
                        aria-hidden="true"
                        className={cn(
                          "tabular grid h-5 min-w-5 place-items-center rounded-full bg-amber px-1 text-xs font-semibold text-ink",
                          collapsed && "absolute right-1 top-1 h-4 min-w-4 text-2xs",
                        )}
                      >
                        {count}
                      </span>
                    )}
                  </Link>
                </Tooltip>
              </li>
            );
          })}
        </ul>
      </nav>

      {!collapsed && <ImmersiveCard onNavigate={onNavigate} />}

      <div className={cn("flex items-center border-t border-line py-2.5", collapsed ? "justify-center" : "justify-between pl-6 pr-3")}>
        {!collapsed && <span className="text-xs text-ivory-mute">{version ? `startIN ${version}` : "startIN"}</span>}
        {!drawer && roomy && (
          <Tooltip text={collapsed ? "Expand the navigation" : "Collapse the navigation"} side="right">
            <button
              type="button"
              onClick={toggle}
              aria-label={collapsed ? "Expand the navigation" : "Collapse the navigation"}
              aria-expanded={!collapsed}
              className="grid size-8 place-items-center rounded-md text-ivory-mute hover:bg-ivory/[0.06] hover:text-ivory"
            >
              {collapsed ? <PanelLeftOpen className="size-4" /> : <PanelLeftClose className="size-4" />}
            </button>
          </Tooltip>
        )}
      </div>
    </div>
  );
}

function ImmersiveCard({ onNavigate }: { onNavigate?: () => void }) {
  const router = useRouter();
  const pathname = usePathname();
  const setMode = useUi((s) => s.setMode);
  return (
    <button
      type="button"
      onClick={() => {
        setMode("immersive");
        if (pathname !== "/") router.push("/");
        onNavigate?.();
      }}
      className="group mx-5 mb-5 hidden shrink-0 text-left [@media(min-height:820px)]:block"
    >
      <span
        aria-hidden="true"
        className="block aspect-[400/250] rounded-lg bg-cover bg-center grayscale transition duration-500 group-hover:brightness-110"
        style={{ backgroundImage: "url(/scene/monolith.webp)" }}
      />
      <span className="mt-3 flex items-end justify-between px-1 text-lg leading-snug">
        <span>
          Intelligence
          <br />
          in Motion.
          <span className="sr-only"> Open the immersive view</span>
        </span>
        <ArrowUpRight
          className="mb-1 size-4 text-ivory-soft transition-transform group-hover:-translate-y-0.5 group-hover:translate-x-0.5"
          aria-hidden="true"
        />
      </span>
    </button>
  );
}
