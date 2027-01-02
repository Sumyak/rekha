/** Place order: the use case, and the feature's entry point.
 *
 * Load data, call `logic`, save, call adapters, all with the `db` it is given. A flow across modules lives in this
 * feature's `workflow.ts` (`make new-workflow`), and this file calls it.
 */
import { eq } from "drizzle-orm";

import { type Db, Refused } from "#modules/core/api.ts";
import { startPayment } from "#modules/payments/api.ts";

import { customers, orderLines, orders, pickupSlots } from "../tables.ts";
import { type Line, totalCents } from "./logic.ts";

interface Wanted {
  customerId: number;
  slotId?: number | null | undefined;
  lines: Line[];
}

export async function place(db: Db, { customerId, slotId = null, lines }: Wanted): Promise<typeof orders.$inferSelect> {
  const total = totalCents(lines);
  if (typeof total !== "number") throw new Refused(422, total.refused);
  const [customer] = await db.select().from(customers).where(eq(customers.id, customerId));
  if (!customer) throw new Refused(422, "There is no such customer.");
  if (slotId !== null) {
    const [slot] = await db.select().from(pickupSlots).where(eq(pickupSlots.id, slotId));
    if (!slot) throw new Refused(422, "There is no such pickup slot.");
  }
  const paymentRef = await startPayment(db, total);
  const [order] = await db.insert(orders).values({ customerId, slotId, totalCents: total, paymentRef }).returning();
  await db.insert(orderLines).values(lines.map((line) => ({ ...line, orderId: order!.id })));
  return order!;
}
