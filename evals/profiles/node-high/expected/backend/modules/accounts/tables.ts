/** The accounts module's tables. Only this module reads or writes them; others go through `api.ts`. */
import { bigint, boolean, index, pgTable, text, pgPolicy, unique } from "drizzle-orm/pg-core";
import { sql } from "drizzle-orm";

import { id, moment, organisations } from "#modules/core/api.ts";

/** Signs in with email and password. The role decides which screens and which API routes are theirs. */
export const users = pgTable(
  "users",
  {
    id: id(),
    organisationId: bigint({ mode: "number" }).references(() => organisations.id),
    email: text().notNull().unique(), // always in lower case
    role: text().notNull(),
    passwordHash: text().notNull(),
    isActive: boolean().notNull().default(true),
    createdAt: moment().notNull().defaultNow(),
  },
  (t) => [
    pgPolicy("in_organisation", { using: sql`${t.organisationId} = (select app_organisation())` }),
    unique().on(t.organisationId, t.id),
  ],
);

/** Who is signed in. The browser holds the token in a cookie; here is only its hash, which signs nobody in. */
export const sessions = pgTable(
  "sessions",
  {
    tokenHash: text().primaryKey(),
    userId: bigint({ mode: "number" })
      .notNull()
      .references(() => users.id, { onDelete: "cascade" }),
    expiresAt: moment().notNull(),
  },
  (t) => [index().on(t.userId), index().on(t.expiresAt)],
);

/** Sign-ins that failed in the last minutes, to slow down whoever is guessing. `who` is the hash of an email or address. */
export const signInFailures = pgTable("sign_in_failures", { id: id(), who: text().notNull(), at: moment().notNull() }, (t) => [
  index().on(t.who, t.at),
]);
