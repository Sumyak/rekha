// An open screen keeps itself up to date, and a failed look-up never takes away what was shown.
import { QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { createQueryClient, REFRESH_MS } from "./queryClient";
import { StaleNote } from "./shell/StaleNote";

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
});

it("asks again by itself, says when it couldn't, and recovers", async () => {
  const ask = vi.fn<() => Promise<string>>().mockResolvedValue("Placed");
  function Order() {
    const query = useQuery({ queryKey: ["order"], queryFn: ask });
    return <p>{query.isLoadingError ? "Nothing to show" : query.data}</p>;
  }
  render(
    <QueryClientProvider client={createQueryClient()}>
      <StaleNote />
      <Order />
    </QueryClientProvider>,
  );
  const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
  await pass(10);
  expect(screen.getByText("Placed")).toBeInTheDocument();
  expect(screen.queryByRole("status")).not.toBeInTheDocument();

  ask.mockResolvedValue("Packed");
  await pass(REFRESH_MS);
  expect(screen.getByText("Packed")).toBeInTheDocument();

  ask.mockRejectedValue(new Error("no connection"));
  await pass(REFRESH_MS + 5_000); // and the one retry
  expect(screen.getByText("Packed")).toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent("may be out of date");

  ask.mockResolvedValue("Cancelled");
  await pass(REFRESH_MS);
  expect(screen.getByText("Cancelled")).toBeInTheDocument();
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
});
