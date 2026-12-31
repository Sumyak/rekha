import { useQueryClient } from "@tanstack/react-query";
import { useSyncExternalStore } from "react";

/** Says so when the page's data couldn't be looked up again: what was shown stays, and may be old. */
export function StaleNote() {
  const cache = useQueryClient().getQueryCache();
  const stale = useSyncExternalStore(
    (changed) => cache.subscribe(changed),
    () =>
      cache
        .findAll({ type: "active" })
        .some(({ state }) => state.status === "error" && state.data !== undefined),
  );
  if (!stale) return null;
  return (
    <p role="status" className="mb-4 rounded-md border border-line bg-surface p-3 text-sm text-ink">
      Couldn't get the latest. What you see may be out of date.
    </p>
  );
}
