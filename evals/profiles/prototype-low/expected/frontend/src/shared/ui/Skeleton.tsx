import type { ComponentProps } from "react";

import { cn } from "./cn";

/** A grey block that stands in for content that is loading. The pulse stops under reduced motion. */
export function Skeleton({ className, ...props }: ComponentProps<"div">) {
  return (
    <div
      aria-hidden="true"
      className={cn("h-4 rounded-sm bg-line motion-safe:animate-pulse", className)}
      {...props}
    />
  );
}

/** The loading state of a screen: a few blocks, announced once as "Loading". */
export function LoadingState({ label = "Loading" }: { label?: string }) {
  return (
    <div role="status" data-state="loading" className="flex flex-col gap-3">
      <span className="sr-only">{label}</span>
      <Skeleton className="h-6 w-1/3" />
      <Skeleton className="h-12 w-full" />
      <Skeleton className="h-12 w-full" />
    </div>
  );
}
