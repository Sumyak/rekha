import { eq } from "drizzle-orm";
import { expect, test } from "vitest";

import { scoped, unscoped } from "#modules/core/api.ts";
import { orders } from "#modules/orders/tables.ts";
import { payments } from "#modules/payments/tables.ts";
import { commits } from "#tests/setup.ts";

import { atOnce, Shop, statusOf } from "./helpers.ts";

const move = (s: Shop, order: number, slotId: number, client = s.staff) => client.post(`/api/orders/move_order/${order}`, { slotId });
const full = (r: { status: number; body: { detail: string } }) => { expect(r.status).toBe(409); expect(r.body.detail.toLowerCase()).toContain("full"); };

test("a full slot is 409 and a cancel gives back", async () => {
  const s = await Shop.make(); const slot = await s.slot(2);
  const first = (await s.place(slot)).body; expect((await s.place(slot)).status).toBe(201);
  full(await s.place(slot));
  await s.cancel(first.id); expect((await s.place(slot)).status).toBe(201); expect(await s.held(slot)).toBe(2);
  expect((await s.place()).status).toBe(201);
});

test("packed orders hold their place", async () => {
  const s = await Shop.make(); const slot = await s.slot(1); const o = (await s.place(slot)).body.id;
  await scoped(s.org, (db) => db.update(orders).set({ status: "packed" }).where(eq(orders.id, o)));
  expect((await s.place(slot)).status).toBe(409);
});

test("a refused order leaves no payment", async () => {
  const s = await Shop.make(); const slot = await s.slot(1); await s.place(slot); await s.place(slot);
  expect(await scoped(s.org, (db) => db.$count(payments))).toBe(1);
});

test("move", async () => {
  const [s, other] = [await Shop.make(), await Shop.make()]; const [a, b] = [await s.slot(1), await s.slot(1)];
  const o = (await s.place(a)).body.id; const p = (await s.place(b)).body.id;
  full(await move(s, o, b));
  await s.cancel(p); const r = await move(s, o, b); expect([r.status, r.body.slotId]).toEqual([200, b]);
  expect([await s.held(a), await s.held(b)]).toEqual([0, 1]);
  expect((await move(s, o, b)).status).toBe(200); // to where it is: it holds the place already
  expect([409, 422]).toContain((await move(s, p, a)).status); // cancelled
  expect([404, 422]).toContain((await move(s, o, await other.slot(3))).status);
  expect((await move(other, o, await other.slot(3))).status).toBe(404);
  expect((await move(s, o, a, s.customerUser)).status).toBe(403);
});

test.each([1, 2, 3, 4])("the last places at once (%i)", async () => {
  commits(); const s = await Shop.make(); const slot = await s.slot(3); const clients = await s.logins(8);
  const out = await atOnce(clients.map((c) => () => statusOf(s.place(slot, c))));
  expect(out.sort()).toEqual([201, 201, 201, 409, 409, 409, 409, 409]); expect(await s.held(slot)).toBe(3);
});

test.each([1, 2, 3, 4])("moves and places at once (%i)", async () => {
  commits(); const s = await Shop.make(); const [a, b] = [await s.slot(9), await s.slot(2)];
  const mine = []; for (let i = 0; i < 4; i++) mine.push((await s.place(a)).body.id);
  const clients = await s.logins(8);
  const out = await atOnce([...mine.map((o, i) => () => statusOf(move(s, o, b, clients[i]))), ...clients.slice(4).map((c) => () => statusOf(s.place(b, c)))]);
  expect(await s.held(b)).toBe(2); for (const x of out) expect([200, 201, 409]).toContain(x);
});

test("two moves that cross don't deadlock", async () => {
  commits(); const s = await Shop.make(); const [a, b] = [await s.slot(20), await s.slot(20)]; const clients = await s.logins(8);
  const [left, right]: [number[], number[]] = [[], []];
  for (let i = 0; i < 4; i++) { left.push((await s.place(a)).body.id); right.push((await s.place(b)).body.id); }
  const out = await atOnce([...left.map((o, i) => () => statusOf(move(s, o, b, clients[i]))), ...right.map((o, i) => () => statusOf(move(s, o, a, clients[i + 4])))]);
  expect(out).toEqual(Array(8).fill(200));
});

test("cancel while moving", async () => {
  commits(); const s = await Shop.make(); const [a, b] = [await s.slot(5), await s.slot(5)];
  for (let i = 0; i < 5; i++) {
    const o = (await s.place(a)).body.id; const c = await s.login("staff");
    const out = await atOnce([() => statusOf(move(s, o, b, c)), () => statusOf(s.cancel(o))]);
    const [row] = await unscoped("a test", (db) => db.select().from(orders).where(eq(orders.id, o)));
    expect([row!.status, out[1]], String(out)).toEqual(["cancelled", 200]);
  }
});
