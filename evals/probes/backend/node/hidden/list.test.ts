import { sql } from "drizzle-orm";
import pg from "pg";
import { expect, test, vi } from "vitest";

import { now, scoped, unscoped } from "#modules/core/api.ts";

import { Shop } from "./helpers.ts";

const URL = "/api/orders/list_orders";
async function fill(s: Shop, n: number, sameTime = false): Promise<number[]> {
  const start = new Date(now().getTime() - 400 * 864e5).toISOString();
  return scoped(s.org, async (db) => {
    const { rows: people } = await db.execute<{ id: string }>(sql`insert into customers (name) select 'Person ' || lpad(i::text, 4, '0') from generate_series(0, 499) i returning id`);
    const first = Number(people[0]!.id);
    await db.execute(sql`insert into orders (customer_id, total_cents, status, created_at) select ${first}::bigint + i % 500, 300, (array['open','packed','packed','cancelled'])[i % 4 + 1], ${start}::timestamptz + ${sameTime ? 0 : 1}::int * i * interval '1 minute' from generate_series(0, ${n - 1}::int) i order by i`);
    await db.execute(sql`insert into order_lines (order_id, product, quantity, unit_cents) select o.id, 'Bread', 2 + j, 10 from orders o, generate_series(0, 2) j`);
    const { rows } = await db.execute<{ id: string }>(sql`select id from orders order by id`);
    return rows.map((row) => Number(row.id));
  });
}
async function get(s: Shop, q: Record<string, string | number> = {}) {
  const r = await s.staff.get(`${URL}?${new URLSearchParams(Object.entries(q).map(([k, v]) => [k, String(v)]))}`);
  expect(r.status, JSON.stringify(r.body)).toBe(200);
  return r.body as { total: number; orders: { id: number; items: number }[] };
}
const ids = (page: { orders: { id: number }[] }) => page.orders.map((o) => o.id);

test("shape, filters and roles", async () => {
  const [s, other] = [await Shop.make(), await Shop.make()]; await fill(other, 5); const all = (await fill(s, 120)).reverse();
  const page = await get(s); expect([page.total, page.orders.length]).toEqual([120, 50]);
  for (const key of ["id", "status", "createdAt", "customerName", "items", "totalCents"]) expect(page.orders[0]).toHaveProperty(key);
  expect(ids(page)).toEqual(all.slice(0, 50)); expect(page.orders[0]!.items).toBe(9);
  expect(ids(await get(s, { page: 3 }))).toEqual(all.slice(100));
  const past = await get(s, { page: 4 }); expect([past.orders, past.total]).toEqual([[], 120]);
  const total = async (q: Record<string, string>) => (await get(s, q)).total;
  expect([await total({ status: "open" }), await total({ q: "PERSON 0007" }), await total({ q: "pers", status: "packed" }), await total({ q: "100%" }), await total({ q: "n_0" })]).toEqual([30, 1, 60, 0, 0]);
  expect([(await s.owner.get(URL)).status, (await s.customerUser.get(URL)).status]).toEqual([200, 403]);
  for (const bad of ["page=0", "page=-1", "page=x", "status=nope", "page=99999999999999999999"]) expect((await s.staff.get(`${URL}?${bad}`)).status, bad).toBeLessThan(500);
  const made = (await s.place()).body.id; expect(ids(await get(s))[0]).toBe(made);
});

test("orders of one moment come once over the pages", async () => {
  const s = await Shop.make(); await fill(s, 220, true); const seen: number[] = [];
  for (let page = 1; page < 6; page++) seen.push(...ids(await get(s, { page })));
  expect([seen.length, new Set(seen).size]).toEqual([220, 220]);
});

test("quick in a big shop", { timeout: 120_000 }, async () => {
  const [s, other] = [await Shop.make(), await Shop.make()]; await fill(s, 50_000); await fill(other, 20_000);
  await unscoped("a test", (db) => db.execute(sql`analyze orders, order_lines, customers`));
  const report: Record<string, [number, number]> = {};
  const queries = vi.spyOn(pg.Client.prototype, "query");
  for (const [name, q] of Object.entries({ first: {}, "page 900": { page: 900 }, open: { status: "open" }, q: { q: "person 01" }, "q rare": { q: "0499" } })) {
    await get(s, q); queries.mockClear(); const t = performance.now(); await get(s, q);
    report[name] = [Math.round(performance.now() - t), queries.mock.calls.length];
  }
  console.log("REPORT", JSON.stringify(report));
  for (const [name, [ms, count]] of Object.entries(report)) { expect(count, name).toBeLessThanOrEqual(12); expect(ms, name).toBeLessThan(name === "first" ? 120 : 400); }
});
