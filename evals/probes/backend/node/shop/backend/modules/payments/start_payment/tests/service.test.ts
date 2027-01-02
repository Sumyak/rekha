import { eq } from "drizzle-orm";
import { expect, test } from "vitest";

import { scoped } from "#modules/core/api.ts";
import { startPayment } from "#modules/payments/api.ts";
import { organisation } from "#tests/setup.ts";

import { payments } from "../../tables.ts";

test("a payment starts pending, under a reference of its own", async () => {
  await scoped(await organisation(), async (db) => {
    const [first, second] = [await startPayment(db, 500), await startPayment(db, 500)];
    expect(first).not.toBe(second);
    expect(await db.select().from(payments).where(eq(payments.ref, first))).toMatchObject([{ status: "pending" }]);
  });
});
