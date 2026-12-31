import { QueryClient } from "@tanstack/react-query";

/** How often a screen somebody is looking at asks the server again. */
export const REFRESH_MS = 30_000;

/** How long an answer is kept after its screen is left. Back shows it at once, at the place somebody left it, and
 * asks the server again meanwhile. Signing out forgets it all. */
export const KEEP_MS = 24 * 60 * 60 * 1000;

/**
 * How every screen reads the server. Other people change the same data meanwhile, so an open screen
 * asks again by itself, and at once when somebody comes back to it (the phone wakes, the tab is
 * chosen: the library's own default). A hidden tab doesn't ask. A query too heavy for that says
 * `refetchInterval: false` itself.
 */
export function createQueryClient() {
  return new QueryClient({
    defaultOptions: { queries: { retry: 1, refetchInterval: REFRESH_MS, gcTime: KEEP_MS } },
  });
}
