import type { ComponentProps } from "react";

import { cn } from "./cn";

/** A data table. The wrapper scrolls sideways on a phone and can be reached with the keyboard. */
export function Table({
  caption,
  className,
  children,
  ...props
}: ComponentProps<"table"> & { caption: string }) {
  return (
    <div
      className="overflow-x-auto rounded-md border border-line bg-surface"
      role="region"
      aria-label={caption}
      tabIndex={0}
    >
      <table className={cn("w-full text-left text-sm", className)} {...props}>
        <caption className="sr-only">{caption}</caption>
        {children}
      </table>
    </div>
  );
}

export function Th({ className, ...props }: ComponentProps<"th">) {
  return (
    <th
      scope="col"
      className={cn("border-b border-line px-4 py-3 text-xs font-medium text-ink-muted", className)}
      {...props}
    />
  );
}

export function Td({ className, ...props }: ComponentProps<"td">) {
  return <td className={cn("border-b border-line px-4 py-3 text-ink", className)} {...props} />;
}
