import type { ReactNode } from "react";

type EmptyStateProps = {
  title: string;
  children?: ReactNode;
  action?: ReactNode;
};

/** Nothing here yet: say so, and say what to do about it. */
export function EmptyState({ title, children, action }: EmptyStateProps) {
  return (
    <div
      data-state="empty"
      className="rounded-md border border-dashed border-line-strong bg-surface p-8 text-center"
    >
      <h2 className="text-lg font-medium text-ink">{title}</h2>
      {children ? <p className="mx-auto mt-2 max-w-prose text-ink-muted">{children}</p> : null}
      {action ? <div className="mt-4 flex justify-center">{action}</div> : null}
    </div>
  );
}
