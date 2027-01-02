import { useQuery } from "@tanstack/react-query";

import { statusOf, type Entry } from "./logic";

/**
 * The screen's state and data, looked up again every half minute while the screen is open
 * (`app/queryClient.ts`), so never let new data overwrite what somebody is typing. For now it
 * returns an empty list: once this screen has an endpoint in the backend and `make api` has
 * generated its client, call that client here instead of the placeholder.
 */
export function usePlaceOrder() {
  const query = useQuery({
    queryKey: ["place_order", "entries"],
    queryFn: () => Promise.resolve<Entry[]>([]),
  });
  const entries = query.data ?? [];
  return {
    status: statusOf({
      loading: query.isPending,
      failed: query.isLoadingError, // not `isError`: a failed refresh keeps what is on the screen
      count: entries.length,
    }),
    entries,
    onRetry: () => void query.refetch(),
  };
}
