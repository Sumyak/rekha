/** The columns every table has, and core's own tables. Written by Rekha; yours are in each module's tables.ts. */
import { sql } from "drizzle-orm";
import {
  type AnyPgColumn,
  bigint,
  customType,
  foreignKey,
  index,
  integer,
  jsonb,
  pgPolicy,
  pgTable,
  text,
  timestamp,
  unique,
} from "drizzle-orm/pg-core";

/** A row's id, counted up by the database. */
export const id = () => bigint({ mode: "number" }).primaryKey().generatedAlwaysAsIdentity();
/** A moment, always with its time zone. */
export const moment = () => timestamp({ withTimezone: true, mode: "date" });
const bytes = customType<{ data: Buffer }>({ dataType: () => "bytea" });

/** One customer organisation. Its people see only its own rows. */
export const organisations = pgTable(
  "organisations",
  { id: id(), name: text().notNull(), createdAt: moment().notNull().defaultNow() },
  (t) => [pgPolicy("in_organisation", { using: sql`${t.id} = (select app_organisation())` })],
);

/** Whose row it is: filled in by the database with the organisation in scope. Every table of a module has it, and
 * `inOrganisation` with it:
 *
 *     export const orders = pgTable(
 *       "orders",
 *       { id: id(), organisationId: organisationId(), customerId: bigint({ mode: "number" }).notNull(), ... },
 *       (t) => [...inOrganisation(t), sameOrganisation(t, t.customerId, customers)],
 *     );
 */
export const organisationId = () =>
  bigint({ mode: "number" })
    .notNull()
    .default(sql`app_organisation()`)
    .references(() => organisations.id);

interface Owned {
  id: AnyPgColumn;
  organisationId: AnyPgColumn;
}

/** Postgres shows and changes only the rows of the organisation in scope (db.ts). */
export const inOrganisation = (t: Owned) => [
  pgPolicy("in_organisation", { using: sql`${t.organisationId} = (select app_organisation())` }),
  unique().on(t.organisationId, t.id), // what sameOrganisation points at, and the index of every list
];

/** A link to another table's row, which Postgres accepts only when that row is the same organisation's. */
export const sameOrganisation = (t: Owned, column: AnyPgColumn, target: Owned) =>
  foreignKey({ columns: [t.organisationId, column], foreignColumns: [target.organisationId, target.id] });

/** Uploaded files (files.ts). */
export const storedFiles = pgTable(
  "stored_files",
  {
    id: id(),
    organisationId: organisationId(),
    data: bytes().notNull(),
    size: integer().notNull(),
    createdAt: moment().notNull().defaultNow(),
  },
  (t) => [...inOrganisation(t), index().on(t.createdAt)],
);

/** Later actions (later.ts): what must still happen after a change that committed. */
export const laterActions = pgTable(
  "later_actions",
  {
    id: id(),
    organisationId: bigint({ mode: "number" }).references(() => organisations.id), // empty: recorded in unscoped()
    name: text().notNull(),
    key: text().notNull(),
    payload: jsonb().$type<Record<string, unknown>>().notNull(),
    status: text({ enum: ["waiting", "done", "failed", "needs_person"] })
      .notNull()
      .default("waiting"),
    tries: integer().notNull().default(0),
    nextTryAt: moment().notNull(),
    claim: text().notNull().default(""),
    claimedUntil: moment(),
    lastError: text().notNull().default(""),
    createdAt: moment().notNull(),
    updatedAt: moment().notNull(),
    doneAt: moment(),
  },
  (t) => [
    pgPolicy("in_organisation", { using: sql`${t.organisationId} = (select app_organisation())` }),
    unique().on(t.organisationId, t.name, t.key).nullsNotDistinct(),
    index().on(t.status, t.updatedAt),
  ],
);
