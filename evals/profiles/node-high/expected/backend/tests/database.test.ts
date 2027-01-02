/** What the database itself promises: whole transactions, organisations kept apart, records that never change, migrations. */
import { readFileSync } from "node:fs";

import { sql } from "drizzle-orm";
import { expect, test, vi } from "vitest";

import { migrateDatabase } from "#config/migrate.ts";
import { localDatabase, settings } from "#config/env.ts";
import {
  type Db,
  job,
  notify,
  now,
  organisations,
  readFile,
  scoped,
  storedFiles,
  storeFile,
  subscribe,
  unscoped,
} from "#modules/core/api.ts";
import { deleteUnusedFiles } from "#modules/core/files.ts";
import { isolated } from "#modules/core/events.ts";
import { prepareQueues } from "#modules/core/jobs.ts";
import { commits, migrated, organisation } from "#tests/setup.ts";

const all = <T>(work: (db: Db) => Promise<T>, options = {}) => unscoped("a test", work, options);
const shop = () => organisation("A shop");
const at = <T>(id: number, work: (db: Db) => Promise<T>, options = {}) => scoped(id, work, options);
const files = (db: Db) => db.select({ id: storedFiles.id }).from(storedFiles);

test("a transaction that fails keeps nothing, and one inside another is refused", async () => {
  const own = await shop();
  await expect(
    at(own, async (db) => {
      await storeFile(db, Buffer.from("x"));
      throw new Error("no");
    }),
  ).rejects.toThrow("no");
  expect(await at(own, files)).toEqual([]);
  await expect(at(own, () => at(own, files))).rejects.toThrow("inside another one");
});

test("readOnly refuses a change, in this transaction only", async () => {
  const own = await shop();
  await expect(at(own, (db) => storeFile(db, Buffer.from("x")), { readOnly: true })).rejects.toMatchObject({
    cause: { code: "25006" },
  });
  expect(await at(own, files, { readOnly: true })).toEqual([]);
  await at(own, (db) => storeFile(db, Buffer.from("x")));
});

test("with commits(), two transactions run at once", async () => {
  commits();
  const own = await shop();
  const lock = (db: Db) => db.execute<{ free: boolean }>(sql`select pg_try_advisory_xact_lock(7) as free`);
  await at(own, async (db) => {
    expect((await lock(db)).rows[0]?.free).toBe(true);
    // Another connection, as another request has: it isn't inside this one.
    const other = await new Promise<boolean>((resolve, reject) => {
      queue.push(() => at(own, lock).then(({ rows }) => resolve(rows[0]!.free), reject));
    });
    expect(other).toBe(false);
  });
});
const queue: (() => unknown)[] = [];
setInterval(() => queue.shift()?.(), 5).unref(); // started outside any transaction

test("an organisation sees and changes only its own rows, whatever the query forgets", async () => {
  const [ours, theirs] = [await organisation("Ours"), await organisation("Theirs")];
  const file = await scoped(theirs, (db) => storeFile(db, Buffer.from("theirs")));
  await scoped(ours, async (db) => {
    expect(await files(db)).toEqual([]);
    expect((await db.execute(sql`select * from stored_files`)).rows).toEqual([]);
    await expect(readFile(db, file)).rejects.toThrow("no such file");
    expect((await db.delete(storedFiles)).rowCount).toBe(0);
    expect((await db.update(storedFiles).set({ size: 0 })).rowCount).toBe(0);
    expect((await db.select().from(organisations)).map(({ name }) => name)).toEqual(["Ours"]);
  });
  const sneak = (db: Db) => db.insert(storedFiles).values({ organisationId: theirs, data: Buffer.from(""), size: 0 });
  await expect(scoped(ours, sneak)).rejects.toMatchObject({ cause: { code: "42501" } });
  expect(await all(files)).toHaveLength(1);
  await expect(scoped(ours, (db) => db.execute(sql`select * from sessions`))).rejects.toMatchObject({ cause: { code: "42501" } });
});

const noted = job("tests.noted", {}, () => Promise.resolve());
test("a query beside a job that is queued still sees only its own organisation", async () => {
  commits();
  await prepareQueues();
  const [ours, theirs] = [await organisation("Ours"), await organisation("Theirs")];
  await scoped(theirs, (db) => storeFile(db, Buffer.from("theirs")));
  await scoped(ours, async (db) => {
    const wait = async (times: number) => {
      for (let n = 0; n < times; n++) await db.execute(sql`select 1`);
    };
    const beside = [0, 1, 2, 3, 4].map(async (times) => {
      await wait(times);
      await noted.queue(db, { times });
      return files(db);
    });
    expect(await Promise.all([files(db), ...beside])).toEqual([[], [], [], [], [], []]);
    await expect(db.transaction((part) => part.execute(sql`select data from pgboss.job`))).rejects.toMatchObject({
      cause: { code: "42501" },
    });
  });
});

test("a row written in unscoped() says whose it is", async () => {
  await expect(all((db) => storeFile(db, Buffer.from("x")))).rejects.toMatchObject({
    cause: { message: expect.stringContaining("No organisation is in scope") },
  });
});

test("every table with rows of an organisation is held to it", async () => {
  const { rows } = await all((db) =>
    db.execute<{ name: string }>(sql`
      select c.relname as name from pg_class c join pg_attribute a on a.attrelid = c.oid and a.attname = 'organisation_id'
      where c.relkind in ('r', 'p') and c.relnamespace = 'public'::regnamespace
        and (not c.relrowsecurity or array['in_organisation']::name[] <> array(select p.polname from pg_policy p where p.polrelid = c.oid))`),
  );
  expect(rows).toEqual([]);
});

test("an append-only table refuses every change", async () => {
  const change = (statement: string) =>
    all(async (db) => {
      await db.execute(sql`create table receipts (id int)`);
      await db.execute(sql`select app_append_only('receipts')`);
      await db.execute(sql`insert into receipts values (1)`);
      await db.execute(statement);
    });
  for (const statement of ["update receipts set id = 2", "delete from receipts", "truncate receipts"]) {
    await expect(change(statement)).rejects.toMatchObject({ cause: { message: expect.stringContaining("R-APPEND") } });
  }
});

test("a file no row links to goes after a day", async () => {
  const own = await shop();
  const file = await at(own, (db) => storeFile(db, Buffer.from("a photo")));
  expect((await at(own, (db) => readFile(db, file))).toString()).toBe("a photo");
  expect(await all(deleteUnusedFiles)).toBe(0);
  vi.setSystemTime(now().getTime() + 25 * 60 * 60 * 1000);
  await all((db) => db.execute(sql`create table receipts (photo_id bigint references stored_files (id))`));
  await all((db) => db.execute(sql`insert into receipts values (${file})`));
  expect(await all(deleteUnusedFiles)).toBe(0);
  await all((db) => db.execute(sql`delete from receipts`));
  expect(await all(deleteUnusedFiles)).toBe(1);
  await expect(at(own, (db) => storeFile(db, Buffer.alloc(settings.fileMaxBytes + 1)))).rejects.toThrow("larger than 20 MB");
});

test("an event's handlers run in the change's own transaction", async () => {
  const own = await shop();
  await isolated(async () => {
    subscribe<{ text: string }>("file.wanted", async (db, { text }) => {
      await storeFile(db, Buffer.from(text));
    });
    await at(own, (db) => notify(db, "file.wanted", { text: "x" }));
    expect(await at(own, files)).toHaveLength(1);
    subscribe("file.wanted", () => Promise.reject(new Error("no")));
    await expect(at(own, (db) => notify(db, "file.wanted", { text: "y" }))).rejects.toThrow("no");
  });
  expect(await at(own, files)).toHaveLength(1);
});

test("the migrations make the tables that tables.ts describes", async () => {
  const text = readFileSync(new URL("../migrations/schema.json", import.meta.url), "utf8");
  const { tables } = JSON.parse(text) as {
    tables: Record<string, { name: string; columns: Record<string, { notNull: boolean }> }>;
  };
  const described = Object.values(tables).flatMap(({ name, columns }) =>
    Object.entries(columns).map(([column, { notNull }]) => `${name}.${column}${notNull ? "" : " or null"}`),
  );
  const { rows } = await all((db) =>
    db.execute<{ it: string }>(sql`
      select table_name || '.' || column_name || case is_nullable when 'YES' then ' or null' else '' end as it
      from information_schema.columns where table_schema = 'public' and table_name <> 'app_migrations'`),
  );
  // One that differs: a migration was lost or changed by hand. What to do after a merge: the top of config/migrate.ts.
  expect(rows.map(({ it }) => it).sort()).toEqual(described.sort());
});

test("migrations run once, and a migration can be tested over rows that are there already", async () => {
  await migrated("0000", async (old, migrate) => {
    expect((await old.query("select to_regclass('users') as users")).rows).toEqual([{ users: null }]);
    await migrate();
    expect((await old.query("select count(*)::int as n from users")).rows).toEqual([{ n: 0 }]);
    expect(await migrate()).toEqual([]);
  });
  expect(await migrateDatabase(localDatabase(settings.databaseName))).toEqual([]);
});
