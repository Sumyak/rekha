/** The orders module's tables. Only this module reads or writes them; others go through `api.ts`. */
import { bigint, integer, pgTable, text } from "drizzle-orm/pg-core";

import { id, inOrganisation, moment, organisationId, sameOrganisation } from "#modules/core/api.ts";

/** Someone who orders from one shop. */
export const customers = pgTable(
  "customers",
  { id: id(), organisationId: organisationId(), name: text().notNull(), email: text().notNull().default("") },
  (t) => [...inOrganisation(t)],
);

/** A time at which orders are picked up. */
export const pickupSlots = pgTable(
  "pickup_slots",
  {
    id: id(),
    organisationId: organisationId(),
    startsAt: moment().notNull(),
    capacity: integer().notNull().default(10),
  },
  (t) => [...inOrganisation(t)],
);

export const orders = pgTable(
  "orders",
  {
    id: id(),
    organisationId: organisationId(),
    customerId: bigint({ mode: "number" }).notNull(),
    slotId: bigint({ mode: "number" }),
    status: text({ enum: ["open", "packed", "cancelled"] })
      .notNull()
      .default("open"),
    totalCents: integer().notNull().default(0),
    paymentRef: text().notNull().default(""),
    createdAt: moment().notNull().defaultNow(),
  },
  (t) => [...inOrganisation(t), sameOrganisation(t, t.customerId, customers), sameOrganisation(t, t.slotId, pickupSlots)],
);

export const orderLines = pgTable(
  "order_lines",
  {
    id: id(),
    organisationId: organisationId(),
    orderId: bigint({ mode: "number" }).notNull(),
    product: text().notNull(),
    quantity: integer().notNull(),
    unitCents: integer().notNull(),
  },
  (t) => [...inOrganisation(t), sameOrganisation(t, t.orderId, orders)],
);
