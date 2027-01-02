/** The billing module's public functions: the only file other modules import from `billing`. */
import type { Db } from "#modules/core/api.ts";

import { CardGateway } from "./adapters.ts";
import { charges } from "./tables.ts";

export { CardGateway, FakeCardGateway } from "./adapters.ts";

/** Take the order's amount (a local write). */
export async function charge(db: Db, orderId: number): Promise<void> {
  await db.insert(charges).values({ orderId, kind: "charge" });
}

/** Take the order's fee (a local write). */
export async function fee(db: Db, orderId: number): Promise<void> {
  await db.insert(charges).values({ orderId, kind: "fee" });
}

/** Give the order's amount back at the card gateway; the key makes a call made again act once. */
export async function refund(orderId: number, { idempotencyKey }: { idempotencyKey: string }): Promise<void> {
  await CardGateway.build().send(orderId, { idempotencyKey });
}

/** Every charge in the organisation in scope, oldest first. */
export const allCharges = (db: Db) =>
  db.select({ orderId: charges.orderId, kind: charges.kind }).from(charges).orderBy(charges.id);
