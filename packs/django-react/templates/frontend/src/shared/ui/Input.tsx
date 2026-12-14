import type { ComponentProps } from "react";

import { cn } from "./cn";

export function Input({ className, ...props }: ComponentProps<"input">) {
  return (
    <input
      className={cn(
        "min-h-11 w-full rounded-md border border-line-strong bg-surface px-3 text-base text-ink",
        "placeholder:text-ink-muted aria-[invalid=true]:border-danger aria-[invalid=true]:border-2",
        className,
      )}
      {...props}
    />
  );
}
