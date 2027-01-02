import { describe, expect, it } from "vitest";

import { countLabel, statusOf } from "./logic";

describe("statusOf", () => {
  const rows = [
    { loading: true, failed: false, count: 0, status: "loading" },
    { loading: false, failed: false, count: 0, status: "empty" },
    { loading: false, failed: false, count: 3, status: "ready" },
    { loading: false, failed: true, count: 0, status: "error" },
    { loading: true, failed: true, count: 0, status: "error" },
  ] as const;
  it.each(rows)("loading=$loading failed=$failed count=$count -> $status", (row) => {
    expect(statusOf(row)).toBe(row.status);
  });
});

describe("countLabel", () => {
  it.each([
    [0, "No entries yet"],
    [1, "1 entry"],
    [2, "2 entries"],
    [12, "12 entries"],
  ])("%i -> %s", (count, label) => {
    expect(countLabel(count)).toBe(label);
  });
});
