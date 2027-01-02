import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { render } from "../../test/render";
import type { Entry } from "./logic";
import { PlaceOrderView as View } from "./View";

const entries: Entry[] = [
  { id: 1, name: "First" },
  { id: 2, name: "Second" },
];

describe("PlaceOrderView", () => {
  it("says it is loading", () => {
    render(<View title="Things" status="loading" entries={[]} onRetry={vi.fn()} />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
  });

  it("says nothing is here yet", () => {
    render(<View title="Things" status="empty" entries={[]} onRetry={vi.fn()} />);
    expect(screen.getByRole("heading", { name: "Nothing here yet" })).toBeInTheDocument();
  });

  it("shows the error and lets the person try again", async () => {
    const onRetry = vi.fn();
    render(<View title="Things" status="error" entries={[]} onRetry={onRetry} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Something went wrong");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledOnce();
  });

  it("lists the entries with a count", () => {
    render(<View title="Things" status="ready" entries={entries} onRetry={vi.fn()} />);
    expect(screen.getByText("2 entries")).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "Second" })).toBeInTheDocument();
  });
});
