import type { QueryClient } from "@tanstack/react-query";
import { createRouter, type RouterHistory } from "@tanstack/react-router";

import { routeTree } from "./routeTree.gen";

export function createAppRouter(queryClient: QueryClient, history?: RouterHistory) {
  return createRouter({
    routeTree,
    context: { queryClient },
    defaultPreload: "intent",
    scrollRestoration: true, // Back returns to the place in a list, not to its top
    caseSensitive: true, // `/Orders/1` is no page: the screen map wouldn't know it either
    // Another order is another page: nothing typed or chosen on the first one stays on the second.
    defaultRemountDeps: ({ params }) => params,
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
