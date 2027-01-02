/** Show payment: the use case, and the feature's entry point. */
import { eq } from "drizzle-orm";

import { type Db, Refused } from "#modules/core/api.ts";

import { payments } from "../tables.ts";

export async function show(db: Db, ref: string): Promise<typeof payments.$inferSelect> {
  const [payment] = await db.select().from(payments).where(eq(payments.ref, ref));
  if (!payment) throw new Refused(404, "There is no such payment.");
  return payment;
}
