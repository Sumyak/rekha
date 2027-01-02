/** The database, and the only ways to it.
 *
 *     await scoped(user.organisationId, async (db) => { ... });      // one organisation's rows
 *     await unscoped("the nightly summary", async (db) => { ... });  // every organisation's: say why
 *
 * Each is one transaction: it commits when `work` ends and rolls back when it throws. Every function that reads or
 * writes takes the `db` it gives as its first argument, so what it does is part of its caller's transaction. A block
 * inside one, `db.transaction(...)`, is a savepoint.
 *
 * Postgres itself keeps organisations apart: inside `scoped` the app is a role that row level security holds to the
 * rows of the organisation in scope (modules/core/organisations.ts), so a query that forgets its `where`, and raw SQL
 * too, can't show or change another organisation's.
 *
 * While the app answers somebody who is signed in, it opens that person's organisation and no other, whichever way the
 * code goes there. Only a route with `across: true` in its `config` may, and the owner decides which
 * (docs/decisions/README.md). Nothing holds what a variable or a cache keeps from one request to the next: put the
 * organisation in its key.
 */
import { AsyncLocalStorage } from "node:async_hooks";

import { sql } from "drizzle-orm";
import { drizzle } from "drizzle-orm/node-postgres";
import pg from "pg";

import { settings } from "#config/env.ts";
import { log } from "#modules/core/logging.ts";

const pool = new pg.Pool({ connectionString: settings.databaseUrl, max: settings.poolSize, connectionTimeoutMillis: 10_000 });
pool.on("error", (error) => log.error({ err: error }, "A database connection that was waiting was lost"));

const database = drizzle({ client: pool, casing: "snake_case" });
type Begin = typeof database.transaction;
/** A transaction on the database. Only `scoped` and `unscoped` hand one out. */
export type Db = Parameters<Parameters<Begin>[0]>[0];
type Work<T> = (db: Db) => Promise<T>;
interface Options {
  /** Postgres refuses every change inside (for code that only looks, such as a tool an AI model calls). */
  readOnly?: boolean;
}

const inside = new AsyncLocalStorage<true>();
let begin: Begin = database.transaction.bind(database);

async function run<T>(work: Work<T>, { readOnly = false }: Options, prepare?: (db: Db) => Promise<unknown>): Promise<T> {
  if (inside.getStore()) {
    throw new Error(
      "A transaction was started inside another one. It would use a second connection and commit on its own. " +
        "Fix: pass the `db` you already have, or use `db.transaction(...)` for a part that may fail alone.",
    );
  }
  const all = (db: Db) =>
    inside.run(true, async () => {
      await prepare?.(db);
      if (readOnly) await db.execute("set transaction read only");
      return work(db);
    });
  return readOnly ? undone(all) : begin(all);
}

/** What `work` gives, with its transaction rolled back: nothing to keep. */
async function undone<T>(work: Work<T>): Promise<T> {
  const over = new Error("done");
  let found!: T;
  await begin(async (db) => {
    found = await work(db);
    throw over;
  }).catch((error: unknown) => {
    if (error !== over) throw error;
  });
  return found;
}

/** The role the app is inside `scoped` (the first migration makes it): it owns no table, so row level security holds it. */
const SCOPED_ROLE = "app_scoped";

/** From here on in this transaction: one organisation's rows, or (null) every organisation's. For core's own use. */
export const enter = (db: Db, organisationId: number | null): Promise<unknown> =>
  db.execute(
    sql`select set_config('role', ${organisationId === null ? "none" : SCOPED_ROLE}, true),
      set_config('app.organisation', ${organisationId === null ? "" : String(organisationId)}, true)`,
  );

/** Whom the app is answering. */
interface Answering {
  organisationId: number | null;
  across: boolean;
}
const answering = new AsyncLocalStorage<Answering>();
/** Until `work` and all it starts have ended, only `who`'s organisation opens. For accounts' guard (guard.ts). */
export const answerFor = (who: Answering, work: () => void): void => answering.run(who, work);

function allowed(organisationId: number | null): void {
  const who = answering.getStore();
  if (!who || who.across || (organisationId !== null && organisationId === who.organisationId)) return;
  const what = organisationId === null ? "every organisation's rows were" : "another organisation than theirs was";
  throw new Error(
    `R-TENANT broken: ${what} opened while answering somebody who is signed in. ` +
      "Fix: use `inMyOrganisation(request, ...)`. Is this page meant to read across organisations, like a head office's " +
      "totals? Ask the owner; on a yes, `across: true` in the route's `config` and a decision (docs/decisions/README.md). " +
      "Why: docs/rules.md#r-tenant",
  );
}

/** One transaction that sees and changes the rows of one organisation only. */
export async function scoped<T>(organisationId: number, work: Work<T>, options: Options = {}): Promise<T> {
  if (!Number.isSafeInteger(organisationId)) throw new TypeError("scoped() needs an organisation's id.");
  allowed(organisationId);
  return run(work, options, (db) => enter(db, organisationId));
}

/** One transaction over every organisation's rows, for work that belongs to none. `why` says so in the code. A row it
 * adds needs its `organisationId` written out. */
export async function unscoped<T>(why: string, work: Work<T>, options: Options = {}): Promise<T> {
  if (!why.trim()) throw new TypeError("unscoped() needs a reason.");
  allowed(null);
  return run(work, options, (db) => enter(db, null));
}

/** `unscoped` whoever is being answered, for what belongs to no organisation and is shown to nobody else: what AI cost
 * today, somebody's own sessions. For Rekha's own modules and accounts. */
export const wholeProduct = <T>(why: string, work: Work<T>): Promise<T> => answering.exit(() => unscoped(why, work));

/** The organisation in scope, or null inside `unscoped`. */
export async function organisationInScope(db: Db): Promise<number | null> {
  const { rows } = await db.execute<{ id: string | null }>(
    sql`select nullif(current_setting('app.organisation', true), '') as id`,
  );
  return rows[0]?.id ? Number(rows[0].id) : null;
}

/** One statement on a connection of its own, in no transaction. For jobs.ts, which looks its queues up. */
export const statement = (text: string, values?: unknown[]) => pool.query(text, values);

/** Whether the database answers (`/api/health`). */
export async function databaseAnswers(): Promise<boolean> {
  try {
    await begin((db) => db.execute("select 1"));
    return true;
  } catch {
    return false;
  }
}

/** For the process that ends: lets go of every connection. */
export const closeDatabase = (): Promise<void> => pool.end();

/** For tests only (tests/setup.ts): every transaction becomes a part of one that is rolled back after the test. */
let whole: Promise<{ db: Db; undo: () => Promise<void> }> | undefined;
let committing = false;
export const forTests = {
  /** From now on, until `release`. The first transaction waits for `ready`; they run one at a time. */
  hold(ready: () => Promise<void>): void {
    let last: Promise<unknown> = Promise.resolve();
    begin = (async (work: Work<unknown>) => {
      if (committing) return ready().then(() => database.transaction(work));
      whole ??= ready().then(openEnded);
      const next = Promise.all([whole, last]).then(([{ db }]) => db.transaction(work));
      last = next.catch(() => undefined);
      return next;
    }) as Begin;
  },
  /** This test's transactions really commit. */
  commit(): void {
    if (whole) throw new Error("Call commits() before the test touches the database.");
    committing = true;
  },
  /** Undo what the test did. True: it really committed, so its database is to be thrown away. */
  async release(): Promise<boolean> {
    begin = database.transaction.bind(database);
    await (await whole)?.undo();
    whole = undefined;
    const used = committing;
    committing = false;
    return used;
  },
};
/** A transaction that stays open until it is undone. */
function openEnded(): Promise<{ db: Db; undo: () => Promise<void> }> {
  const over = new Error("the test is over");
  return new Promise((resolve, reject) => {
    const end = Promise.withResolvers<never>();
    const closed = database
      .transaction((db) => {
        const undo = () => (end.reject(over), closed);
        resolve({ db, undo });
        return end.promise;
      })
      .catch((error: unknown) => {
        if (error !== over) reject(error instanceof Error ? error : new Error(String(error)));
      });
  });
}
