/** The payments module's tables. Only this module reads or writes them; others go through `api.ts`. */
import { integer, pgTable, text } from "drizzle-orm/pg-core";

import { id, inOrganisation, moment, organisationId } from "#modules/core/api.ts";

/** Money for one order, as the payment provider knows it by `ref`. */
export const payments = pgTable(
  "payments",
  {
    id: id(),
    organisationId: organisationId(),
    ref: text().notNull().unique(),
    amountCents: integer().notNull(),
    refundedCents: integer().notNull().default(0),
    status: text({ enum: ["pending", "paid", "refunded"] })
      .notNull()
      .default("pending"),
    createdAt: moment().notNull().defaultNow(),
  },
  (t) => [...inOrganisation(t)],
);
