import { expect, test, vi } from "vitest";

import { scoped } from "#modules/core/api.ts";
import { orders } from "#modules/orders/tables.ts";
import { type Client, commits, runJob } from "#tests/setup.ts";

import { Shop } from "./helpers.ts";

const DAY = Date.UTC(2026, 2, 1), HOUR = 36e5;
type Row = [number, "open" | "packed" | "cancelled", number];
const fill = (s: Shop, ...rows: Row[]) =>
  scoped(s.org, (db) => db.insert(orders).values(rows.map(([at, status, totalCents]) => ({ customerId: s.customer, status, totalCents, createdAt: new Date(at) }))));
async function run(at: number) { vi.setSystemTime(at); try { await runJob("orders.make_daily_summaries"); } finally { vi.useRealTimers(); } }
async function read(s: Shop, day = "2026-03-01", client: Client = s.owner) {
  const r = await client.get(`/api/orders/daily_summary?day=${day}`);
  return r.status === 200 ? r.body : r.status;
}

test("each shop its own day", async () => {
  commits(); const [a, b] = [await Shop.make(), await Shop.make()];
  await fill(a, [DAY, "open", 100], [DAY + 24 * HOUR - 1000, "packed", 250], [DAY + 5 * HOUR, "cancelled", 999], [DAY - 1000, "open", 7000], [DAY + 24 * HOUR, "open", 8000]);
  await fill(b, [DAY + HOUR, "open", 40]);
  await run(DAY + 30 * HOUR);
  expect(await read(a)).toEqual({ day: "2026-03-01", placed: 3, cancelled: 1, totalCents: 350 });
  expect(await read(b)).toEqual({ day: "2026-03-01", placed: 1, cancelled: 0, totalCents: 40 });
  expect([await read(a, "2026-02-28"), await read(a, "2026-03-02"), await read(a, undefined, a.staff)]).toEqual([404, 404, 403]);
  for (const bad of ["nope", "2026-13-45", "2026-02-30"]) expect([400, 422], bad).toContain(await read(a, bad));
});

test("run again", async () => {
  commits(); const a = await Shop.make(); await fill(a, [DAY, "open", 100]); const six = DAY + 30 * HOUR;
  await run(six); await run(six + 3e5); expect((await read(a)).placed).toBe(1);
  await fill(a, [DAY + 2 * HOUR, "open", 11]); await run(six + 5e5); expect([1, 2]).toContain((await read(a)).placed);
});

test("it is on the clock", async () => {
  const { declaredJobs } = await import("#modules/core/jobs.ts");
  const [job] = declaredJobs().filter((each) => each.name === "orders.make_daily_summaries");
  expect(job?.cron?.split(" ").slice(0, 2).join(" ")).toMatch(/^0 6/);
});
