"use client";

import { X } from "lucide-react";
import { ContextMenu, Dialog as Radix, DropdownMenu } from "radix-ui";
import { useState, type ComponentProps, type ReactNode } from "react";
import { cn } from "@/lib/utils";
import { Button, type ButtonProps } from "./button";

const SCRIM =
  "fixed inset-0 z-50 bg-black/70";

type DialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: ReactNode;
  children?: ReactNode;
  className?: string;
};

export function Dialog({ open, onOpenChange, title, description, children, className, role }: DialogProps & { role?: "alertdialog" }) {
  return (
    <Radix.Root open={open} onOpenChange={onOpenChange}>
      <Radix.Portal>
        <Radix.Overlay className={SCRIM} />
        <Radix.Content
          {...(role ? { role } : {})}
          {...(description ? {} : { "aria-describedby": undefined })}
          className={cn(
            "fixed left-1/2 top-1/2 z-50 max-h-[88dvh] w-[calc(100vw-2rem)] max-w-lg -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-panel border border-line bg-ink-raised p-6 shadow-lift",
            className,
          )}
        >
          <div className="flex items-start justify-between gap-4">
            <Radix.Title className="text-xl font-medium">{title}</Radix.Title>
            <Radix.Close asChild>
              <Button variant="ghost" size="icon" aria-label="Close" className="-mr-2 -mt-1.5">
                <X className="size-4" />
              </Button>
            </Radix.Close>
          </div>
          {description && (
            <Radix.Description asChild>
              <div className="mt-2 text-base text-ivory-soft">{description}</div>
            </Radix.Description>
          )}
          {children}
        </Radix.Content>
      </Radix.Portal>
    </Radix.Root>
  );
}

/** Asks before something that cannot be taken back. Stays open until the server has answered. */
export function ConfirmDialog({
  confirm,
  variant = "danger",
  busy,
  onConfirm,
  error,
  children,
  ...props
}: DialogProps & {
  confirm: string;
  variant?: ButtonProps["variant"];
  busy?: boolean;
  onConfirm: () => void;
  error?: string | null;
}) {
  return (
    <Dialog {...props} role="alertdialog" onOpenChange={(open) => !busy && props.onOpenChange(open)}>
      {children}
      {error && (
        <p role="alert" className="mt-4 text-sm text-danger">
          {error}
        </p>
      )}
      <div className="mt-6 flex justify-end gap-2">
        <Button onClick={() => props.onOpenChange(false)} disabled={busy}>
          Keep it as it is
        </Button>
        <Button variant={variant} busy={busy} onClick={onConfirm}>
          {confirm}
        </Button>
      </div>
    </Dialog>
  );
}

/**
 * A panel from the right edge, for the details of something. `beside` leaves
 * the page behind it in sight and in use, such as a graph whose nodes are being read.
 */
export function Sheet({ open, onOpenChange, title, description, children, className, beside = false }: DialogProps & { beside?: boolean }) {
  return (
    <Radix.Root open={open} onOpenChange={onOpenChange} modal={!beside}>
      <Radix.Portal>
        <Radix.Overlay className={SCRIM} />
        <Radix.Content
          onInteractOutside={(event) => beside && event.preventDefault()}
          {...(description ? {} : { "aria-describedby": undefined })}
          className={cn(
            "fixed inset-y-0 right-0 z-50 flex w-full max-w-xl flex-col border-l border-line bg-ink-panel shadow-lift",
            className,
          )}
        >
          <div className="flex items-start justify-between gap-4 border-b border-line px-6 py-5">
            <div className="min-w-0">
              <Radix.Title className="break-words text-xl font-medium">{title}</Radix.Title>
              {description && (
                <Radix.Description asChild>
                  <div className="mt-1 text-sm text-ivory-soft">{description}</div>
                </Radix.Description>
              )}
            </div>
            <Radix.Close asChild>
              <Button variant="ghost" size="icon" aria-label="Close" className="-mr-2 -mt-1.5">
                <X className="size-4" />
              </Button>
            </Radix.Close>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto px-6 py-5">{children}</div>
        </Radix.Content>
      </Radix.Portal>
    </Radix.Root>
  );
}

const MENU = "z-50 max-h-[70dvh] min-w-56 overflow-y-auto rounded-panel border border-line bg-ink-raised p-1.5 shadow-lift";
const MENU_ITEM =
  "flex cursor-pointer select-none items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm text-ivory outline-none data-[disabled]:cursor-not-allowed data-[highlighted]:bg-ivory/[0.08] data-[disabled]:text-ivory-mute";

export function Menu({
  trigger,
  children,
  align = "end",
  className,
}: {
  trigger: ReactNode;
  children: ReactNode;
  align?: "start" | "end";
  className?: string;
}) {
  return (
    <DropdownMenu.Root modal={false}>
      <DropdownMenu.Trigger asChild>{trigger}</DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          align={align}
          sideOffset={8}
          collisionPadding={12}
          className={cn(MENU, className)}
        >
          {children}
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}

export function MenuItem({ className, ...props }: ComponentProps<typeof DropdownMenu.Item>) {
  return (
    <DropdownMenu.Item
      className={cn(MENU_ITEM, className)}
      {...props}
    />
  );
}

export const MenuLabel = ({ children }: { children: ReactNode }) => (
  <DropdownMenu.Label className="px-2.5 pb-1 pt-2 text-xs text-ivory-mute">{children}</DropdownMenu.Label>
);

export const MenuDivider = () => <DropdownMenu.Separator className="my-1.5 h-px bg-line" />;

export type MenuAction = { label: string; icon?: ReactNode; disabled?: boolean; onSelect: () => void };

/** The same actions on a right click over the children as in the menu beside them. */
export function WithContextMenu({ actions, children }: { actions: MenuAction[]; children: ReactNode }) {
  return (
    <ContextMenu.Root modal={false}>
      <ContextMenu.Trigger asChild>{children}</ContextMenu.Trigger>
      <ContextMenu.Portal>
        <ContextMenu.Content collisionPadding={12} className={cn(MENU, "min-w-52")}>
          {actions.map((action) => (
            <ContextMenu.Item key={action.label} disabled={action.disabled} onSelect={action.onSelect} className={MENU_ITEM}>
              {action.icon}
              {action.label}
            </ContextMenu.Item>
          ))}
        </ContextMenu.Content>
      </ContextMenu.Portal>
    </ContextMenu.Root>
  );
}

/** Open state for a dialog that also remembers what it is about while it closes. */
export function useDialogFor<T>() {
  const [subject, setSubject] = useState<T | null>(null);
  const [open, setOpen] = useState(false);
  return {
    subject,
    open,
    show: (value: T) => {
      setSubject(value);
      setOpen(true);
    },
    setOpen,
  };
}
