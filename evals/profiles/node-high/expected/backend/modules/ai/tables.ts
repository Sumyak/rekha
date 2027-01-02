/** The AI module's two tables: a row for each time a job was asked, and what each day cost.
 *
 * A row never holds what was sent: only a keyed fingerprint of it (so the same question isn't paid for twice) and the
 * checked answer, which is emptied after live.toml's `keep_answers_days`. Written by Rekha.
 */
import { sql } from "drizzle-orm";
import { bigint, date, doublePrecision, index, integer, jsonb, pgTable, text, uniqueIndex } from "drizzle-orm/pg-core";

import { id, inOrganisation, moment, organisationId } from "#modules/core/api.ts";

const tokens = () => bigint({ mode: "number" }).notNull().default(0);

export const aiRuns = pgTable(
  "ai_runs",
  {
    id: id(),
    organisationId: organisationId(),
    job: text().notNull(),
    version: integer().notNull(),
    fingerprint: text().notNull(),
    about: text().notNull().default(""), // the record it was for, like orders:12
    status: text({ enum: ["asking", "answered", "failed"] })
      .notNull()
      .default("asking"),
    reason: text().notNull().default(""), // why it failed: a short code
    model: text().notNull().default(""), // the model that answered, or was asked last
    asked: integer().notNull().default(0), // how many requests it took, tools included
    tokensIn: tokens(),
    tokensOut: tokens(),
    usd: doublePrecision().notNull().default(0),
    answer: jsonb(),
    startedAt: moment().notNull().defaultNow(),
    finishedAt: moment(),
  },
  (t) => [
    ...inOrganisation(t),
    // The same question is asked by one worker at a time.
    uniqueIndex("ai_runs_one_at_a_time")
      .on(t.organisationId, t.fingerprint)
      .where(sql`status = 'asking'`),
    index().on(t.fingerprint, t.startedAt),
  ],
);

/** What AI cost on one day, over the whole product: a total with nobody's data in it, so every organisation shares it
 * (tools/checks/scoped_data.toml lists it). */
export const aiSpend = pgTable("ai_spend", {
  day: date().primaryKey(),
  usd: doublePrecision().notNull().default(0),
  requests: integer().notNull().default(0),
});
