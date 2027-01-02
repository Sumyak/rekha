/** The orders module's tables. Only this module reads or writes them; others go through `api.ts`. */
import { bigint, pgTable, text } from "drizzle-orm/pg-core";

import { id, inOrganisation, moment, organisationId } from "#modules/core/api.ts";

/** What a customer signed, as they signed it. */
export const signedAgreements = pgTable(
  "signed_agreements",
  {
    id: id(),
    organisationId: organisationId(),
    orderId: bigint({ mode: "number" }).notNull(),
    text: text().notNull(),
    signedAt: moment().notNull().defaultNow(),
  },
  (t) => [...inOrganisation(t)],
);
