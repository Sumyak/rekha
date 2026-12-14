import type { QueryClient } from "@tanstack/react-query";

/** What every route's `beforeLoad` can reach. */
export type RouterContext = { queryClient: QueryClient };
