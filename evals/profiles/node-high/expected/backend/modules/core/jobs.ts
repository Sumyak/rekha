/** Background jobs, kept in Postgres by pg-boss.
 *
 *     // in a module's tasks.ts
 *     export const sendReceipt = job("orders.send_receipt", { tries: 3 }, async ({ orderId }: { orderId: number }) => { ... });
 *     export const nightly = scheduled("orders.summaries", "0 6 * * *", { tries: 3 }, async (at) => { ... });
 *
 *     await sendReceipt.queue(db, { orderId: 7 });   // in a change's own transaction: both commit, or neither
 *
 * The worker (`make worker`) runs them. A job can run twice (a worker that dies halfway), so what it does must be safe
 * to repeat. Only this file imports pg-boss.
 */
import { randomUUID } from "node:crypto";

import { sql } from "drizzle-orm";
import { type Db as Queries, fromDrizzle, type JobWithMetadata, PgBoss } from "pg-boss";

import { settings } from "#config/env.ts";
import { now } from "#modules/core/clock.ts";
import { type Db, statement, unscoped } from "#modules/core/db.ts";
import { log } from "#modules/core/logging.ts";

type Data = Record<string, string | number | boolean | null>;
interface Options {
  /** How often it may run in all, when it fails: a minute after the first failure, then two, then four. */
  tries?: number;
  /** After this long the worker takes it as dead and another run may start. */
  minutes?: number;
}
interface Declared {
  name: string;
  tries: number;
  minutes: number;
  cron: string | null;
  run: (data: Data, at: Date) => Promise<void>;
}
export interface Job<D extends Data> {
  name: string;
  /** Queue it in the caller's transaction, to run as soon as that commits, or at `at`. */
  queue: (db: Db, data: D, when?: { at?: Date; once?: string }) => Promise<boolean>;
}

const declared = new Map<string, Declared>();
const NAME = /^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$/;
const LATE_MINUTES = 15;

function declare(job: Declared): void {
  if (!NAME.test(job.name)) throw new TypeError(`A job is named "<module>.<name>", not ${JSON.stringify(job.name)}.`);
  if (declared.has(job.name)) throw new TypeError(`Two jobs are named ${job.name}. Fix: rename one.`);
  declared.set(job.name, job);
}

/** A background job. `data` holds ids and short values, never a person's details: it is kept in the database. */
export function job<D extends Data>(name: string, { tries = 1, minutes = 15 }: Options, run: (data: D) => Promise<void>): Job<D> {
  declare({ name, tries, minutes, cron: null, run: run as unknown as Declared["run"] });
  return {
    name,
    async queue(db, data, { at, once } = {}) {
      const id = await queues.send(name, data, {
        db: as(db),
        ...(at ? { startAfter: at } : {}),
        singletonKey: once ?? randomUUID(), // a "short" queue keeps one waiting for each key
      });
      return id !== null; // null: one with the same `once` is waiting already
    },
  };
}

/** A job the worker queues itself at these times (`minute hour day month weekday`, in the product's TIME_ZONE), never
 * two of it at once. `run` is given the moment it was due, so a late run still knows its day. A worker that was down
 * runs it once when it is back, for the last time it missed: a job that must make up for every one finds the others
 * from what it has kept. */
export function scheduled(
  name: string,
  cron: string,
  { tries = 1, minutes = 15 }: Options,
  run: (at: Date) => Promise<void>,
): void {
  queues.previewSchedule(cron, { tz: settings.timeZone, count: 1 }); // throws here, in every test, for a wrong line
  declare({ name, tries, minutes, cron, run: (_, at) => run(at) });
}

// --- the queue itself -------------------------------------------------------------------------------------------------

/** Adds jobs, in the caller's transaction. Only the worker starts a PgBoss of its own, with its own connections. */
const queues = new PgBoss({ db: { executeSql: statement }, migrate: false, schedule: false, supervise: false });

const as = (db: Db): Queries => fromDrizzle(db, sql);

/** What `scoped`'s role may do with pg-boss's tables: add a job, and no more. It never steps out of the role for that:
 * a query started beside it, in a `Promise.all`, would then see every organisation's rows. */
const MAY_QUEUE = `
  grant usage on schema pgboss to app_scoped;
  grant select on pgboss.queue to app_scoped;
  grant insert, select (id) on pgboss.job, pgboss.job_common to app_scoped;`;

/** Make pg-boss's tables and a queue for each declared job (`config/migrate.ts`, after the migrations). */
export async function prepareQueues(url = settings.databaseUrl): Promise<void> {
  const maker = new PgBoss({ connectionString: url, max: 2, schedule: false, supervise: false });
  await maker.start();
  await maker.getDb().executeSql(MAY_QUEUE);
  for (const each of declared.values()) {
    const options = { retryLimit: each.tries - 1, retryDelay: 60, retryBackoff: true, expireInSeconds: each.minutes * 60 };
    // `short`: one waiting for each singletonKey; `singleton`: one running at a time.
    if (await maker.getQueue(each.name)) await maker.updateQueue(each.name, options);
    else await maker.createQueue(each.name, { ...options, policy: each.cron ? "singleton" : "short" });
  }
  await maker.stop({ graceful: false });
}

/** Run jobs until the process is told to stop (`config/worker.ts`). Gives back how to stop: it lets running ones end. */
export async function work(): Promise<() => Promise<void>> {
  const worker = new PgBoss({ connectionString: settings.databaseUrl, max: 4, migrate: false });
  worker.on("error", (error) => log.error({ err: error }, "The job queue had an error"));
  await worker.start();
  const kept = new Set<string>();
  for (const each of declared.values()) {
    if (each.cron) {
      kept.add(each.name);
      await worker.schedule(each.name, each.cron, null, { tz: settings.timeZone, missed: "once" });
    }
    // After a job the next one starts at once; an empty queue is looked at every two seconds.
    const options = { includeMetadata: true, burstWhenBatchFull: true } as const;
    await worker.work(each.name, options, async ([given]) => perform(each, given as JobWithMetadata));
  }
  for (const old of await worker.getSchedules()) if (!kept.has(old.name)) await worker.unschedule(old.name);
  return () => worker.stop({ graceful: true, timeout: 25_000 });
}

/** The last time at or before `at` that `cron` names: pg-boss says when it queued a run, and only looks forward. */
export function dueAt(cron: string, at: Date): Date {
  for (const hours of [1, 25, 32 * 24, 367 * 24, 9 * 366 * 24]) {
    const from = new Date(at.getTime() - hours * 3_600_000);
    const due = queues.previewSchedule(cron, { tz: settings.timeZone, from, count: 1000 }).filter((each) => each <= at);
    if (due.length > 0) return due.at(-1)!;
  }
  return at;
}

async function perform(each: Declared, given: JobWithMetadata): Promise<void> {
  try {
    await each.run((given.data as Data | null) ?? {}, each.cron ? dueAt(each.cron, given.createdOn) : given.createdOn);
  } catch (error) {
    log.error({ err: error, job: each.name, id: given.id, try: given.retryCount + 1 }, "A job failed");
    throw kept(error); // pg-boss tries it again, or keeps it as failed
  }
}

/** What pg-boss keeps of an error, in the database: its kind. The message of a failed query holds the values it was
 * given, which can be a person's. The log has the rest, masked. */
function kept(error: unknown): Error {
  if (!(error instanceof Error)) return new Error("something that isn't an Error");
  const code = (error.cause as { code?: unknown } | undefined)?.code;
  return new Error(typeof code === "string" ? `${error.name} ${code}` : error.name);
}

/** Run a declared job now, as the worker would (tests/setup.ts's `runJob`). */
export async function runNow(name: string, data: Data = {}, at: Date = now()): Promise<void> {
  const each = declared.get(name);
  if (!each) throw new Error(`No job is named ${name}. They are: ${[...declared.keys()].sort().join(", ") || "none"}.`);
  await each.run(data, at);
}

export const declaredJobs = (): { name: string; cron: string | null }[] =>
  [...declared.values()].map(({ name, cron }) => ({ name, cron }));

/** Why background jobs aren't being done, in a word or two; empty when they are. `/api/health/jobs` says it. */
export async function troubleWithJobs(): Promise<string> {
  try {
    return await unscoped("is the worker alive?", async (db) => {
      const { rows } = await db.execute<{ alive: boolean; late: boolean }>(sql`
        select
          exists (select from pgboss.instance where stopped_on is null and heartbeat_on > now() - interval '3 minutes') as alive,
          exists (select from pgboss.job where state < 'active' and start_after < now() - make_interval(mins => ${LATE_MINUTES})) as late`);
      return !rows[0]?.alive ? "no worker" : rows[0].late ? "late" : "";
    });
  } catch {
    return "no database";
  }
}
