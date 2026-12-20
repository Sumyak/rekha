import { TriangleAlert } from "lucide-react";

import { Button } from "./Button";

type ErrorStateProps = {
  title?: string;
  message?: string;
  onRetry?: () => void;
};

/** Something failed: say what, and offer another go. Announced to screen readers at once. */
export function ErrorState({
  title = "Something went wrong",
  message = "Try again. If it keeps happening, tell the team.",
  onRetry,
}: ErrorStateProps) {
  return (
    <div
      role="alert"
      data-state="error"
      className="rounded-md border-2 border-danger bg-danger-soft p-6"
    >
      <h2 className="flex items-center gap-2 text-lg font-medium text-danger">
        <TriangleAlert aria-hidden="true" className="size-5" />
        {title}
      </h2>
      <p className="mt-2 text-ink">{message}</p>
      {onRetry ? (
        <div className="mt-4">
          <Button variant="secondary" onClick={onRetry}>
            Try again
          </Button>
        </div>
      ) : null}
    </div>
  );
}
