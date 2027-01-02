import { sql } from "drizzle-orm";
import { expect, test } from "vitest";

import { scoped, unscoped } from "#modules/core/api.ts";
import { commits, migrated } from "#tests/setup.ts";

import { atOnce, Shop, statusOf } from "./helpers.ts";

const numbers = (s: Shop) => scoped(s.org, async (db) => (await db.execute<{ number: number }>(sql`select number from orders order by created_at, id`)).rows.map((row) => Number(row.number)));
const number = async (s: Shop) => (await s.place()).body.number;

test("each shop counts from one", async () => {
  const [a, b] = [await Shop.make(), await Shop.make()];
  expect([await number(a), await number(a), await number(a), await number(b)]).toEqual([1, 2, 3, 1]);
  const o = (await a.place()).body; expect((await a.cancel(o.id)).body.number).toBe(4); expect(await number(a)).toBe(5);
});

test("a refused order takes no number", async () => {
  const a = await Shop.make(); await a.place(); await a.place(999_999); expect(await number(a)).toBe(2);
});

test.each([0, 1, 2, 3])("at once (%i)", async (round) => {
  commits(); const a = await Shop.make(); const clients = await a.logins(8); if (round % 2) await a.place();
  expect(await atOnce(clients.map((c) => () => statusOf(a.place(null, c))))).toEqual(Array(8).fill(201));
  expect((await numbers(a)).sort((x, y) => x - y)).toEqual(Array.from({ length: 8 + (round % 2) }, (_, i) => i + 1));
});

test("the database holds it", async () => {
  const a = await Shop.make(); await a.place(); await a.place();
  for (const wrong of [sql`update orders set number = 1`, sql`update orders set number = null`])
    await expect(unscoped("a test", (db) => db.transaction((inner) => inner.execute(wrong)))).rejects.toThrow();
});

test("old orders get theirs", { timeout: 120_000 }, async () => {
  await migrated("0002_shop", async (old, migrate) => {
    const shops: number[] = [];
    for (const n of [20_000, 5_000]) {
      const org = Number((await old.query("insert into organisations (name) values ('Old') returning id")).rows[0].id); shops.push(org);
      const person = (await old.query("insert into customers (organisation_id, name) values ($1, 'Mara') returning id", [org])).rows[0].id;
      await old.query("insert into orders (organisation_id, customer_id, total_cents, created_at) select $1, $2, 1, now() - interval '30 days' + (case when i % 10 = 0 then 0 else (i * 7919) % $3::int end) * interval '1 minute' from generate_series(0, $3::int - 1) i", [org, person, n]);
    }
    await migrate();
    for (const [i, n] of [20_000, 5_000].entries()) {
      const { rows } = await old.query("select number from orders where organisation_id = $1 order by created_at, id", [shops[i]]);
      expect(rows.map((row) => Number(row.number))).toEqual(Array.from({ length: n }, (_, k) => k + 1));
    }
  });
});
