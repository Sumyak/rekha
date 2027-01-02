/** Later actions: something that must happen after a change commits, reliably, and once.
 *
 *     // in modules/orders/cancel_order/workflow.ts
 *     export const refund = later("orders.cancel_order.refund", { outside: true }, async ({ key, orderId }: { key: string; orderId: number }) => {
 *       await Payments.build().refund(orderId, { idempotencyKey: key });
 *     });
 *     await refund.record(db, `order:${order.id}`, { orderId: order.id });   // in the change's own transaction
 *
 * The record (a `later_actions` row) is written in the caller's transaction with its job, so both commit with the change
 * or neither does. The row is the truth and the job only the nudge: a sweep every 10 minutes queues a job again for a
 * waiting action that has none.
 *
 * - A local handler is given `db`: its writes and the `done` mark commit together.
 * - An outside handler (`outside: true`) holds no transaction while the provider works: the runner claims the row for 2
 *   minutes, calls, and settles only while the claim is still its own. After a crash the call is made again with the
 *   same `key`, which the adapter passes on as the provider's idempotency key.
 * - A provider that takes no key (`idempotent: false`): any result but "returned", `Permanent` or `NotSent` may have gone
 *   through, so the action waits for a person (`outcome_unknown`) and nothing calls again.
 * - A failure waits 1, 5, 25, then 120 minutes before the next try; after the last one a person decides (`make later`).
 *   `throw new Permanent("card_declined")` fails it at once.
 * - `gaveUp` tells the feature when no more tries come by themselves, for what a customer or staff see then. Its writes
 *   commit with the action's mark; if it fails, they are rolled back, the mark stays and the error is logged.
 * - The `key` a handler is given is the action's whole address (`org7:orders.cancel_order.refund:order:12`), so two
 *   actions never reach a provider under one idempotency key.
 * - A worker without a handler for an action (an older release, while a new one goes out) leaves it to a person.
 */
import { randomUUID } from "node:crypto";

import { and, asc, eq, isNull, lt, lte, or, sql } from "drizzle-orm";

import { NotSent } from "#modules/core/adapters.ts";
import { now } from "#modules/core/clock.ts";
import { type Db, enter, organisationInScope, scoped, unscoped } from "#modules/core/db.ts";
import { job } from "#modules/core/jobs.ts";
import { log } from "#modules/core/logging.ts";
import { laterActions } from "#modules/core/tables.ts";

export type Action = typeof laterActions.$inferSelect;
/** Ids, numbers, yes or no, and short codes. Never a person's details or free text: pass the id of the row that has it. */
type Payload = Record<string, string | number | boolean>;
interface Common<P extends Payload> {
  tries?: number;
  gaveUp?: (db: Db, given: P & { key: string; error: string }) => Promise<void>;
}
interface Handler {
  name: string;
  tries: number;
  outside: boolean;
  idempotent: boolean;
  gaveUp: ((db: Db, given: never) => Promise<void>) | undefined;
  run: (...given: never[]) => Promise<void>;
}
export interface Later<P extends Payload> {
  name: string;
  /** Record it in the caller's transaction. The same key and payload again changes nothing and gives the same id. */
  record: (db: Db, key: string, payload: Omit<P, "key">) => Promise<number>;
}

const MINUTE = 60_000;
const WAITS = [1, 5, 25, 120].map((minutes) => minutes * MINUTE);
const CLAIM = 2 * MINUTE;
const QUIET = 10 * MINUTE; // the sweep leaves an action alone this long after it was touched
const NAME = /^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*\.[a-z][a-zA-Z0-9]*$/;
const KEY = /^[A-Za-z0-9_.:-]{1,128}$/;
const CODE = /^[A-Za-z0-9_.:-]{1,64}$/;
const handlers = new Map<string, Handler>();

/** The same name and key were recorded before with another payload. */
export class KeyConflict extends Error {}

/** Trying again can't help (a card declined, an order gone). Its code is kept, so it is a short code, never a sentence. */
export class Permanent extends Error {
  constructor(code: string) {
    if (!CODE.test(code)) throw new TypeError('Permanent() takes a short code, like new Permanent("card_declined").');
    super(code);
  }
}

/** Everything here is core's own work over every organisation's actions. */
const transaction = <T>(work: (db: Db) => Promise<T>) => unscoped("later actions of every organisation", work);

/** Declare a later action named `<module>.<feature>.<handler>`, in that feature's workflow.ts. */
export function later<P extends Payload>(
  name: string,
  options: Common<P> & { outside: true; idempotent?: boolean },
  run: (given: P) => Promise<void>,
): Later<P>;
export function later<P extends Payload>(
  name: string,
  options: Common<P> & { outside?: false },
  run: (db: Db, given: P) => Promise<void>,
): Later<P>;
export function later<P extends Payload>(
  name: string,
  { tries = 5, gaveUp, outside = false, idempotent = true }: Common<P> & { outside?: boolean; idempotent?: boolean },
  run: (...given: never[]) => Promise<void>,
): Later<P> {
  if (!NAME.test(name) || name.length > 100) {
    throw new TypeError(`A later action is named "<module>.<feature>.<handler>", not ${JSON.stringify(name)}.`);
  }
  if (handlers.has(name)) throw new TypeError(`Two later actions are named ${name}. Fix: rename one.`);
  handlers.set(name, { name, tries, outside, idempotent, gaveUp, run });
  return { name, record: (db, key, payload) => record(db, name, key, payload) };
}

async function record(db: Db, name: string, key: string, payload: Payload): Promise<number> {
  if (!KEY.test(key)) throw new TypeError(`The key of ${name} must be ids and short codes, like \`order:\${order.id}\`.`);
  for (const [argument, value] of Object.entries(payload)) {
    if (!(typeof value === "boolean" || Number.isFinite(value) || (typeof value === "string" && CODE.test(value)))) {
      throw new TypeError(
        `\`${argument}\` can't be kept by ${name}: a later action keeps ids, numbers, yes or no, and short codes, never a ` +
          "person's details or free text. Fix: pass the id of the row that holds it, and read the row in the handler.",
      );
    }
  }
  const organisationId = await organisationInScope(db);
  const same = and(
    eq(laterActions.name, name),
    eq(laterActions.key, key),
    organisationId === null ? isNull(laterActions.organisationId) : eq(laterActions.organisationId, organisationId),
  );
  const row = { organisationId, name, key, payload, nextTryAt: now(), createdAt: now(), updatedAt: now() };
  const [made] = await db.insert(laterActions).values(row).onConflictDoNothing().returning({ id: laterActions.id });
  if (made) {
    await nudge(db, made.id);
    return made.id;
  }
  const [found] = await db
    .select({ id: laterActions.id, same: sql<boolean>`${laterActions.payload} = ${JSON.stringify(payload)}::jsonb` })
    .from(laterActions)
    .where(same);
  if (!found?.same) {
    throw new KeyConflict(`${name} was recorded with the key ${key} and another payload. Fix: a key names one action.`);
  }
  return found.id;
}

const runner = job("core.run_later_action", { minutes: 5 }, ({ id }: { id: number }) => run(id));
const nudge = (db: Db, id: number, at?: Date) => runner.queue(db, { id }, { once: String(id), ...(at ? { at } : {}) });

/** What a handler is given: the payload, and the action's whole address as its key. */
const argumentsOf = (row: Action) => ({
  ...row.payload,
  key: `${row.organisationId === null ? "all" : `org${row.organisationId}`}:${row.name}:${row.key}`,
});

/** Run one action if it is waiting and due. */
export async function run(id: number): Promise<void> {
  const claimed = await transaction((db) => claim(db, id));
  if (!claimed) return;
  const { row, handler } = claimed;
  const given = argumentsOf(row);
  try {
    if (handler.outside) {
      await handler.run(given as never);
      await transaction((db) => settle(db, row, { status: "done", doneAt: now() }));
    } else {
      await inItsScope(row, async (db) => {
        await handler.run(db as never, given as never);
        await settle(db, row, { status: "done", doneAt: now() });
      });
    }
  } catch (error) {
    await failed(row, handler, error);
  }
}

/** In the organisation the action was recorded in. */
const inItsScope = <T>(row: Action, work: (db: Db) => Promise<T>) =>
  row.organisationId === null ? transaction(work) : scoped(row.organisationId, work);

/** Take the action for 2 minutes, or nothing if it isn't this worker's to run now. */
async function claim(db: Db, id: number): Promise<{ row: Action; handler: Handler } | undefined> {
  const [row] = await db.select().from(laterActions).where(eq(laterActions.id, id)).for("update", { skipLocked: true });
  const moment = now();
  if (!row || row.status !== "waiting" || (row.claimedUntil && row.claimedUntil > moment)) return undefined;
  const handler = handlers.get(row.name);
  const unsettled = row.claim !== ""; // a claim that ran out: its worker died, or the provider never answered
  if (!handler) {
    await person(db, row, unsettled ? "outcome_unknown" : "no_handler");
    return undefined;
  }
  if (unsettled && handler.outside && (!handler.idempotent || row.tries >= handler.tries)) {
    await person(db, row, handler.idempotent ? "claim_expired" : "outcome_unknown");
    await tell(db, handler, row, handler.idempotent ? "claim_expired" : "outcome_unknown");
    return undefined;
  }
  if (row.nextTryAt > moment) {
    await nudge(db, id, row.nextTryAt);
    return undefined;
  }
  const taken = {
    claim: randomUUID(),
    claimedUntil: new Date(moment.getTime() + CLAIM),
    tries: row.tries + 1,
    updatedAt: moment,
  };
  await db.update(laterActions).set(taken).where(eq(laterActions.id, id));
  return { row: { ...row, ...taken }, handler };
}

async function person(db: Db, row: Action, lastError: string): Promise<void> {
  log.error({ action: row.id, name: row.name, lastError }, "A later action needs a person: `make later`");
  await db
    .update(laterActions)
    .set({ status: "needs_person", lastError, claim: "", claimedUntil: null, updatedAt: now() })
    .where(eq(laterActions.id, row.id));
}

/** Write a try's result, only while the claim is still this worker's: if it ran out, another one settles it. */
async function settle(db: Db, row: Action, changes: Partial<typeof laterActions.$inferInsert>): Promise<void> {
  const mine = and(eq(laterActions.id, row.id), eq(laterActions.claim, row.claim), eq(laterActions.status, "waiting"));
  const settled = await db
    .update(laterActions)
    .set({ ...changes, claim: "", claimedUntil: null, updatedAt: now() })
    .where(mine)
    .returning({ id: laterActions.id });
  if (!settled.length) throw new ClaimLost();
}
class ClaimLost extends Error {}

async function failed(row: Action, handler: Handler, error: unknown): Promise<void> {
  if (error instanceof ClaimLost) return;
  const unsure = handler.outside && !handler.idempotent && !(error instanceof NotSent);
  const [status, lastError] =
    error instanceof Permanent
      ? (["failed", error.message] as const)
      : unsure
        ? (["needs_person", "outcome_unknown"] as const)
        : ([
            row.tries >= handler.tries ? "needs_person" : "waiting",
            error instanceof Error ? error.constructor.name : "error",
          ] as const);
  log[status === "waiting" ? "warn" : "error"](
    { err: error, action: row.id, name: row.name, try: row.tries },
    `A later action's try: ${status}`,
  );
  try {
    await transaction(async (db) => {
      const nextTryAt = new Date(now().getTime() + WAITS[Math.min(row.tries, WAITS.length) - 1]!);
      await settle(db, row, { status, lastError, ...(status === "waiting" ? { nextTryAt } : {}) });
      if (status === "waiting") await nudge(db, row.id, nextTryAt);
      else await tell(db, handler, row, lastError);
    });
  } catch (lost) {
    if (!(lost instanceof ClaimLost)) throw lost;
  }
}

/** Tell the feature that no more tries come, in the transaction of the action's mark. */
async function tell(db: Db, handler: Handler, row: Action, error: string): Promise<void> {
  if (!handler.gaveUp) return;
  try {
    await db.transaction(async (inner) => {
      await enter(inner, row.organisationId);
      await handler.gaveUp!(inner, { ...argumentsOf(row), error } as never);
      await inner.execute(sql`set constraints all immediate`); // a broken link found at the commit would undo the mark too
    });
  } catch (failure) {
    log.error({ err: failure, action: row.id, name: row.name }, "A later action's gaveUp failed too");
  }
  await enter(db, null);
}

/** Queue a job again for each waiting action that nothing has touched for 10 minutes. */
export async function sweep(): Promise<number> {
  return transaction(async (db) => {
    const quiet = await db
      .select({ id: laterActions.id, at: laterActions.nextTryAt })
      .from(laterActions)
      .where(
        and(
          eq(laterActions.status, "waiting"),
          lte(laterActions.updatedAt, new Date(now().getTime() - QUIET)),
          or(isNull(laterActions.claimedUntil), lt(laterActions.claimedUntil, now())),
        ),
      );
    for (const { id, at } of quiet) await nudge(db, id, at > now() ? at : undefined);
    return quiet.length;
  });
}

// --- a person's turn: `make later` (config/later.ts) --------------------------------------------------------------------

export const waitingOnAPerson = (): Promise<Action[]> =>
  transaction((db) =>
    db
      .select()
      .from(laterActions)
      .where(eq(laterActions.status, "needs_person"))
      .orderBy(asc(laterActions.updatedAt), asc(laterActions.id)),
  );

/** The actions recorded under a name, oldest first (for tests). */
export const actionsNamed = (name: string): Promise<Action[]> =>
  transaction((db) => db.select().from(laterActions).where(eq(laterActions.name, name)).orderBy(asc(laterActions.id)));

/** For tests: as if the worker had died after the handler ran and before it wrote that down, more than a claim ago. */
export const leaveAsACrash = (id: number): Promise<unknown> =>
  transaction((db) =>
    db
      .update(laterActions)
      .set({
        status: "waiting",
        claim: "a dead worker",
        claimedUntil: new Date(now().getTime() - 1),
        nextTryAt: now(),
        doneAt: null,
      })
      .where(eq(laterActions.id, id)),
  );

/** How many actions are in each state, and how many have waited for over a day. */
export async function countActions() {
  const since = new Date(now().getTime() - 24 * 60 * MINUTE).toISOString();
  const { rows } = await transaction((db) =>
    db.execute<Record<Action["status"] | "waitingOverADay", number>>(sql`
      select count(*) filter (where status = 'waiting')::int as waiting, count(*) filter (where status = 'done')::int as done,
        count(*) filter (where status = 'failed')::int as failed,
        count(*) filter (where status = 'needs_person')::int as needs_person,
        count(*) filter (where status = 'waiting' and created_at < ${since}::timestamptz)::int as "waitingOverADay"
      from later_actions`),
  );
  return rows[0]!;
}

/** A person's answer: try again (`checked`: they looked at the provider, and it did not happen), or it is done. */
export async function decide(id: number, answer: "retry" | "done", { checked = false } = {}): Promise<void> {
  await transaction(async (db) => {
    const [row] = await db.select().from(laterActions).where(eq(laterActions.id, id)).for("update");
    if (row?.status !== "needs_person")
      throw new Error(`Later action ${id} isn't waiting for a person. Fix: see the list, \`make later\`.`);
    if (answer === "retry" && row.lastError === "outcome_unknown" && !checked) {
      throw new Error(
        `Later action ${id} may have reached the provider already. Fix: check there first; then \`make later DONE=${id}\` if ` +
          `it happened, or \`make later RETRY=${id} CHECKED=1\` if it didn't.`,
      );
    }
    const done = answer === "done";
    await db
      .update(laterActions)
      .set({
        status: done ? "done" : "waiting",
        doneAt: done ? now() : null,
        nextTryAt: now(),
        tries: done ? row.tries : 0,
        lastError: "",
        updatedAt: now(),
      })
      .where(eq(laterActions.id, id));
    if (!done) await nudge(db, id);
  });
}
