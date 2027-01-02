/** Cancel order: the use case, and the feature's entry point. */
import { eq } from "drizzle-orm";

import { type Db, Refused } from "#modules/core/api.ts";

import { orders } from "../tables.ts";
import { whyNot } from "./logic.ts";

export async function cancel(db: Db, orderId: number): Promise<typeof orders.$inferSelect> {
  const [order] = await db.select().from(orders).where(eq(orders.id, orderId)).for("update");
  if (!order) throw new Refused(404, "There is no such order.");
  const why = whyNot(order.status);
  if (why) throw new Refused(422, why);
  const [cancelled] = await db.update(orders).set({ status: "cancelled" }).where(eq(orders.id, orderId)).returning();
  return cancelled!;
}
