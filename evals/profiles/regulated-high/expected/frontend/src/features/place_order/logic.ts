// Pure rules for this screen: plain values in, plain values out. No clock, fetch or environment.

export type Entry = { id: number; name: string };

export type Status = "loading" | "error" | "empty" | "ready";

/** What the screen shows, given what the data layer knows. A failure outranks "empty". */
export function statusOf(input: { loading: boolean; failed: boolean; count: number }): Status {
  if (input.failed) return "error";
  if (input.loading) return "loading";
  return input.count === 0 ? "empty" : "ready";
}

/** The line above the list: "No entries yet", "1 entry", "3 entries". */
export function countLabel(count: number): string {
  if (count === 0) return "No entries yet";
  return count === 1 ? "1 entry" : `${count} entries`;
}
