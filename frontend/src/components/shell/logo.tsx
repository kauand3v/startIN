/** The startIN mark: two folded planes, one lime and one ivory. Same drawing as public/icon.svg. */
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 35 33" className={className} aria-hidden="true">
      <path
        d="M1.2 12.8 14.7 1.3l2.2 1.6v13.4L10.1 22.8 1.2 14z"
        fill="rgb(var(--lime))"
        stroke="rgb(var(--lime))"
        strokeLinejoin="round"
      />
      <path
        d="M17.6 13.2 23.6 8.6l9.9 9.4v2.3L19.6 32 17.6 30.4z"
        fill="rgb(var(--ivory))"
        stroke="rgb(var(--ivory))"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <span className="flex items-center gap-3">
      <LogoMark className="h-8 w-[2.125rem] shrink-0" />
      {!compact && <span className="text-[1.5rem] font-semibold tracking-[-0.03em]">startIN</span>}
      {compact && <span className="sr-only">startIN</span>}
    </span>
  );
}
