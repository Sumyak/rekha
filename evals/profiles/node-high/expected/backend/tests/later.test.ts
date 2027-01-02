/** Later actions and jobs: recorded with the change, done once, tried again, and handed to a person in the end. */
import { sql } from "drizzle-orm";
import { expect, test, vi } from "vitest";

import {
  type Db,
  job,
  KeyConflict,
  later,
  NotSent,
  now,
  Permanent,
  scoped,
  storedFiles,
  storeFile,
  unscoped,
} from "#modules/core/api.ts";
import { declaredJobs, dueAt, troubleWithJobs, work } from "#modules/core/jobs.ts";
import { decide, run, sweep, waitingOnAPerson } from "#modules/core/later.ts";
import { commits, laterActions, organisation, runJob, runLater } from "#tests/setup.ts";

const MINUTE = 60_000;
const shop = () => organisation();
const at = <T>(id: number, work: (db: Db) => Promise<T>) => scoped(id, work);
const all = <T>(work: (db: Db) => Promise<T>) => unscoped("a test", work);
const address = (id: number, rest: string) => `org${id}:${rest}`;
const count = (own: number) => at(own, async (db) => (await db.select({ id: storedFiles.id }).from(storedFiles)).length);
const state = async (name: string) =>
  (await laterActions(name)).map(({ status, tries, lastError }) => [status, tries, lastError]);

let fail: Error | undefined;
const sent: string[] = [];
const local = later("tests.flow.store", {}, async (db, { text }: { text: string }) => {
  await storeFile(db, Buffer.from(text));
  if (fail) throw fail;
});
const gaveUp = vi.fn((db: Db, { error }: { error: string }) => storeFile(db, Buffer.from(error)).then(() => undefined));
const outside = later("tests.flow.send", { outside: true, tries: 2, gaveUp }, ({ key }: { key: string; id: number }) => {
  sent.push(key);
  return fail ? Promise.reject(fail) : Promise.resolve();
});
const unsafe = later("tests.flow.charge", { outside: true, idempotent: false }, () =>
  fail ? Promise.reject(fail) : Promise.resolve(),
);

test("it is recorded with the change or not at all, once for each key", async () => {
  const own = await shop();
  await expect(
    at(own, (db) => local.record(db, "file:1", { text: "a" }).then(() => Promise.reject(new Error("no")))),
  ).rejects.toThrow("no");
  expect(await laterActions(local.name)).toEqual([]);
  const ids = [
    await at(own, (db) => local.record(db, "file:1", { text: "a" })),
    await at(own, (db) => local.record(db, "file:1", { text: "a" })),
  ];
  expect(ids[0]).toBe(ids[1]);
  await expect(at(own, (db) => local.record(db, "file:1", { text: "b" }))).rejects.toThrow(KeyConflict);
  await expect(at(own, (db) => local.record(db, "file:2", { text: "ann@example.test" }))).rejects.toThrow(
    "never a person's details",
  );
  fail = undefined;
  await runLater(local.name);
  await runLater(local.name);
  expect(await state(local.name)).toEqual([["done", 1, ""]]);
  expect(await count(own)).toBe(1);
});

test("a failed try keeps nothing, waits, and is tried again", async () => {
  const own = await shop();
  await at(own, (db) => local.record(db, "file:1", { text: "a" }));
  fail = new Error("busy");
  await runLater(local.name);
  await runLater(local.name); // not due yet
  expect(await state(local.name)).toEqual([["waiting", 1, "Error"]]);
  expect(await count(own)).toBe(0);
  fail = undefined;
  vi.setSystemTime(now().getTime() + 2 * MINUTE);
  await runLater(local.name);
  expect(await state(local.name)).toEqual([["done", 2, "Error"]]);
  expect(await count(own)).toBe(1);
});

test("an outside call is made again with the same key, and after the last try a person decides", async () => {
  const own = await shop();
  sent.length = 0;
  await at(own, (db) => outside.record(db, "order:7", { id: 7 }));
  fail = new Error("timeout");
  await runLater(outside.name);
  vi.setSystemTime(now().getTime() + 2 * MINUTE);
  await runLater(outside.name);
  expect(sent).toEqual(Array(2).fill(address(own, "tests.flow.send:order:7")));
  expect(await state(outside.name)).toEqual([["needs_person", 2, "Error"]]);
  expect(gaveUp.mock.lastCall?.[1]).toMatchObject({ id: 7, error: "Error", key: sent[0] });
  expect(await count(own)).toBe(1); // what gaveUp wrote, in the action's own organisation
  const [action] = await waitingOnAPerson();
  fail = undefined;
  await decide(action!.id, "retry");
  await runLater(outside.name);
  expect(await state(outside.name)).toEqual([["done", 1, ""]]);
});

test("Permanent fails at once", async () => {
  const own = await shop();
  await at(own, (db) => outside.record(db, "order:7", { id: 7 }));
  fail = new Permanent("card_declined");
  await runLater(outside.name);
  expect(await state(outside.name)).toEqual([["failed", 1, "card_declined"]]);
});

test("a provider that takes no key is never called twice by itself", async () => {
  const own = await shop();
  const id = await at(own, (db) => unsafe.record(db, "order:7", {}));
  fail = new NotSent("no line");
  await run(id);
  expect(await state(unsafe.name)).toEqual([["waiting", 1, "NotSent"]]);
  fail = new Error("timeout");
  vi.setSystemTime(now().getTime() + 2 * MINUTE);
  await run(id);
  expect(await state(unsafe.name)).toEqual([["needs_person", 2, "outcome_unknown"]]);
  await expect(decide(id, "retry")).rejects.toThrow("check there first");
  await decide(id, "done");
  expect(await state(unsafe.name)).toEqual([["done", 2, ""]]);
});

test("the sweep finds an action whose job was lost", async () => {
  const own = await shop();
  await at(own, (db) => local.record(db, "file:1", { text: "a" }));
  expect(await sweep()).toBe(0);
  vi.setSystemTime(now().getTime() + 11 * MINUTE);
  expect(await sweep()).toBe(1);
  await runJob("core.sweep_later_actions");
  await runJob("core.delete_unused_files");
});

test.each([
  ["0 6 * * *", 10],
  ["0 6 1 1 *", 300 * 24],
])("a run of %s that starts %i hours late is given the time it was due", (cron, hours) => {
  const due = dueAt(cron, new Date("2026-03-04T23:30:00Z"));
  expect(dueAt(cron, due)).toEqual(due);
  expect(dueAt(cron, new Date(due.getTime() + hours * 60 * MINUTE))).toEqual(due);
});

const seen: number[] = [];
const counting = job("tests.count", {}, ({ n }: { n: number }) => Promise.resolve(void seen.push(n)));
const failing = job("tests.fail", {}, () => Promise.reject(new TypeError("no letter for jane@example.test")));
test("the worker does what a change queued, and nothing of a change that failed", { timeout: 40_000 }, async () => {
  commits();
  fail = undefined;
  const own = await shop();
  expect(await troubleWithJobs()).toBe("no worker");
  const { prepareQueues } = await import("#modules/core/jobs.ts");
  await prepareQueues();
  const stop = await work();
  try {
    await expect(at(own, (db) => counting.queue(db, { n: 1 }).then(() => Promise.reject(new Error("no"))))).rejects.toThrow("no");
    await at(own, async (db) => {
      await counting.queue(db, { n: 2 });
      expect(await counting.queue(db, { n: 3 }, { once: "same" })).toBe(true);
      expect(await counting.queue(db, { n: 4 }, { once: "same" })).toBe(false);
      await local.record(db, "file:1", { text: "a" });
    });
    await vi.waitFor(async () => expect([seen.toSorted(), await state(local.name)]).toEqual([[2, 3], [["done", 1, ""]]]), {
      timeout: 15_000,
      interval: 200,
    });
    expect(await troubleWithJobs()).toBe("");

    // Many at once don't wait for each other, and of an error only its kind is kept.
    seen.length = 0;
    await at(own, async (db) => {
      for (let n = 0; n < 30; n++) await counting.queue(db, { n });
      await failing.queue(db, {});
    });
    const kept = () =>
      all((db) =>
        db.execute<{ it: string }>(
          sql`select output::text as it from pgboss.job where name = ${failing.name} and state = 'failed'`,
        ),
      );
    await vi.waitFor(async () => expect([seen.length, (await kept()).rows.length]).toEqual([30, 1]), {
      timeout: 15_000,
      interval: 200,
    });
    expect((await kept()).rows[0]!.it).toContain("TypeError");
    expect((await kept()).rows[0]!.it).not.toContain("jane");
  } finally {
    await stop();
  }
  expect(declaredJobs().map(({ name }) => name)).toContain("core.run_later_action");
  expect(await all((db) => db.select().from(storedFiles))).toHaveLength(1);
});
