/** Billing's table: what was taken for an order. */
import { bigint, pgTable, text } from "drizzle-orm/pg-core";

import { id, inOrganisation, organisationId } from "#modules/core/api.ts";

/** One amount taken for an order: its charge, or its fee. */
export const charges = pgTable(
  "charges",
  {
    id: id(),
    organisationId: organisationId(),
    orderId: bigint({ mode: "number" }).notNull(),
    kind: text({ enum: ["charge", "fee"] }).notNull(),
  },
  (t) => [...inOrganisation(t)],
);
