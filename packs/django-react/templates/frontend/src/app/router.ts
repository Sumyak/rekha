import type { QueryClient } from "@tanstack/react-query";
import { createRouter, type RouterHistory } from "@tanstack/react-router";

import { routeTree } from "./routeTree.gen";

export function createAppRouter(queryClient: QueryClient, history?: RouterHistory) {
  return createRouter({
    routeTree,
    context: { queryClient },
    defaultPreload: "intent",
    ...(history ? { history } : {}),
  });
}

declare module "@tanstack/react-router" {
  interface HistoryState {
    /** On the sign-in page: the address to open once signed in (`signInLink`). */
    next?: string | undefined;
  }
  interface Register {
    router: ReturnType<typeof createAppRouter>;
  }
}
