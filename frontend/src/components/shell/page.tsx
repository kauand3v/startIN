import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

/** The frame of every page but the Command Center: a title, one line about it, and what can be done. */
export function Page({
  title,
  lead,
  actions,
  children,
  wide = false,
}: {
  title: ReactNode;
  lead?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  wide?: boolean;
}) {
  return (
    <div className="relative isolate min-h-full overflow-x-clip">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute right-0 top-0 -z-10 h-80 w-[30rem] max-w-[60%] bg-contain bg-right-top bg-no-repeat opacity-45 [mask-image:linear-gradient(to_bottom_left,black_20%,transparent_72%)]"
        style={{ backgroundImage: "url(/scene/disc.webp)" }}
      />
      <div className={cn("mx-auto w-full px-5 pb-20 pt-10 sm:px-10", wide ? "max-w-[100rem]" : "max-w-6xl")}>
        <header className="mb-10 flex flex-wrap items-end justify-between gap-5">
          <div className="max-w-2xl">
            <h1 className="text-3xl font-normal">{title}</h1>
            {lead && <div className="mt-2 text-lg text-ivory-soft">{lead}</div>}
          </div>
          {actions}
        </header>
        {children}
      </div>
    </div>
  );
}
