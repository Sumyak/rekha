/** Start payment: the use case, and the feature's entry point. */
import { randomBytes } from "node:crypto";

import type { Db } from "#modules/core/api.ts";

import { payments } from "../tables.ts";

/** Record a payment that is still to come, and return the reference the provider will use for it. */
export async function startPayment(db: Db, amountCents: number): Promise<string> {
  const ref = `pay_${randomBytes(12).toString("hex")}`;
  await db.insert(payments).values({ ref, amountCents });
  return ref;
}
