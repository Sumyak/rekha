import type { ComponentProps } from "react";

import { cn } from "./cn";

/** A choice out of a few: the browser's own list, which a phone shows large. */
export function Select({ className, ...props }: ComponentProps<"select">) {
  return (
    <select
      className={cn(
        "min-h-11 w-full rounded-md border border-line-strong bg-surface px-3 text-base text-ink",
        "aria-[invalid=true]:border-danger aria-[invalid=true]:border-2",
        className,
      )}
      {...props}
    />
  );
}
