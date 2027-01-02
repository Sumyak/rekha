/** The database's migrations: numbered SQL files in backend/migrations, each run once, in the order of their names, in
 * a transaction of its own.
 *
 *     node backend/config/migrate.ts                   run what is new; two at once wait in line (`make dev`, a release)
 *     node backend/config/migrate.ts --new <module>    write the next one from what changed in the tables.ts files; after the
 *                                                      module, what was renamed: orders.text=words, or orders=sales
 *     node backend/config/migrate.ts --new <module> merged   write only schema.json, when the SQL files have it all already
 *     node backend/config/migrate.ts --dry <module>    say what --new would write, as JSON
 *     node backend/config/migrate.ts --empty <module>  start an empty one, for SQL you write yourself: moving data, a rename
 *     node backend/config/migrate.ts --check           fail when a tables.ts changed and no migration has it
 *
 * `make new-migration` runs the three in the middle. migrations/schema.json is the tables as the newest migration leaves
 * them: generated, never edited. Two branches that each changed a table meet in it: keep both SQL files and both changes in
 * tables.ts, and `make new-migration MODULE=... ANSWER=merged` writes it again (tests/database.test.ts checks the three
 * against each other).
 */
import { globSync, readdirSync, readFileSync, writeFileSync } from "node:fs";

import pg from "pg";

import { settings } from "#config/env.ts";
import { statement } from "#modules/core/db.ts";

const FOLDER = new URL("../migrations/", import.meta.url);
const SCHEMA = new URL("schema.json", FOLDER);
const LOCK = 7_265_841; // any number, the same in every process
const MERGED =
  "After a merge whose SQL files have it already, it is only migrations/schema.json that is behind: make new-migration MODULE=... ANSWER=merged";
const names = (): string[] =>
  readdirSync(FOLDER)
    .filter((file) => file.endsWith(".sql"))
    .sort();

/** Run what is new on the database at `url`, as far as the migration `upTo` (for a test of the next one). `after` runs
 * next, while another that came at the same moment still waits. */
export async function migrateDatabase(
  url: string,
  { upTo = "~", after }: { upTo?: string; after?: () => Promise<void> } = {},
): Promise<string[]> {
  const client = new pg.Client({ connectionString: url });
  await client.connect();
  const ran: string[] = [];
  try {
    await client.query("select pg_advisory_lock($1)", [LOCK]);
    await client.query(
      "create table if not exists app_migrations (name text primary key, ran_at timestamptz not null default now())",
    );
    const { rows } = await client.query<{ name: string }>("select name from app_migrations");
    const before = new Set(rows.map((row) => row.name));
    for (const name of names().filter((each) => !before.has(each) && each <= `${upTo}.sql`)) {
      try {
        await client.query("begin");
        await client.query("set local lock_timeout = '10s'"); // rather fail than hold up the live site behind a busy table
        await client.query(readFileSync(new URL(name, FOLDER), "utf8"));
        await client.query("insert into app_migrations (name) values ($1)", [name]);
        await client.query("commit");
      } catch (error) {
        throw new Error(`The migration ${name} failed, and nothing of it was kept: ${(error as Error).message}`, {
          cause: error,
        });
      }
      ran.push(name);
    }
    await after?.();
  } finally {
    await client.end();
  }
  return ran;
}

let released = false;
/** Whether the release step has run for this version. Once it has, nobody asks again. */
export async function isReleased(): Promise<boolean> {
  if (!released) {
    const { rows } = await statement("select name from app_migrations").catch(() => ({ rows: [] }));
    const ran = new Set((rows as { name: string }[]).map(({ name }) => name));
    released = names().every((name) => ran.has(name));
  }
  return released;
}

interface Table {
  name: string;
  columns: Record<string, { name: string }>;
  foreignKeys: Record<string, { tableFrom: string; tableTo: string; columnsFrom: string[]; columnsTo: string[] }>;
  [other: string]: unknown;
}
type Snapshot = Record<string, unknown> & { tables: Record<string, Table> };
/** What is used of drizzle-kit/api, whose own types need packages that aren't here. */
type Kit = {
  generateDrizzleJson: (tables: object, before: string, schemas: undefined, casing: "snake_case") => Snapshot;
  generateMigration: (before: Snapshot, after: Snapshot) => Promise<string[]>;
};

/** `value` with each text that is `from` given as `to`, names of indexes and constraints aside, and the same inside SQL. */
function swapped<T>(value: T, from: string, to: string): T {
  const text = JSON.stringify(value, (key, each: unknown) => {
    if (typeof each !== "string" || key === "name") return each;
    return each === from ? to : each.replaceAll(`"${from}"`, `"${to}"`);
  });
  return JSON.parse(text) as T;
}

/** Take what was renamed (`orders.text=words`, `orders=sales`) into the tables as they were; gives its SQL. */
function rename(before: Snapshot, after: Snapshot, answers: string[]): string[] {
  return answers.map((answer) => {
    const [, was = "", column, now = ""] = /^(\w+)(?:\.(\w+))?=(\w+)$/.exec(answer) ?? [];
    const table = before.tables[`public.${was}`];
    const there = column === undefined ? after.tables[`public.${now}`] : after.tables[`public.${was}`]?.columns[now];
    const old = column === undefined ? table : table?.columns[column];
    if (!table || !old || !there)
      throw new Error(
        `ANSWER=${answer} names nothing that was renamed. Fix: ANSWER=table.old_column=new_column or ANSWER=old_table=new_table, as the database names them; a table's new name first, then its columns.`,
      );
    for (const each of Object.values(before.tables)) {
      for (const key of Object.values(each.foreignKeys)) {
        if (column !== undefined && key.tableTo === was) key.columnsTo = swapped(key.columnsTo, column, now);
        if (column === undefined && key.tableTo === was) key.tableTo = now;
      }
    }
    if (column === undefined) {
      const moved = { ...swapped(table, was, now), name: now };
      before.tables = Object.fromEntries(
        Object.entries(before.tables).map(([key, each]) => (each === table ? [`public.${now}`, moved] : [key, each])),
      );
      return `ALTER TABLE "${was}" RENAME TO "${now}";`;
    }
    const { [column]: moved, ...columns } = table.columns;
    const { foreignKeys, ...rest } = table;
    for (const key of Object.values(foreignKeys)) key.columnsFrom = swapped(key.columnsFrom, column, now);
    before.tables[`public.${was}`] = {
      ...swapped(rest, column, now),
      name: was,
      columns: { ...columns, [now]: { ...moved, name: now } },
      foreignKeys,
    };
    return `ALTER TABLE "${was}" RENAME COLUMN "${column}" TO "${now}";`;
  });
}

/** Refuse what may be a rename: one thing went and another came. drizzle-kit would ask in a terminal. */
function sure(before: Snapshot, after: Snapshot): void {
  const pairs = [["", before.tables, after.tables] as const];
  const both = Object.keys(before.tables).filter((name) => name in after.tables);
  const columns = both.map(
    (name) => [`${name.replace("public.", "")}.`, before.tables[name]!.columns, after.tables[name]!.columns] as const,
  );
  const asks = [...pairs, ...columns].flatMap(([table, old, now]) => {
    const names = (of: object, than: object) =>
      Object.keys(of)
        .filter((name) => !(name in than))
        .map((name) => name.replace("public.", ""));
    const [went, came] = [names(old, now), names(now, old)];
    if (!went.length || !came.length) return [];
    const said = table ? `In ${table.slice(0, -1)}, the columns` : "The tables";
    return [
      `${said} ${went.join(", ")} went and ${came.join(", ")} came. Was one renamed? Then say so: ANSWER=${table}${went[0]}=${came[0]} (two of them: ANSWER="... ...").`,
    ];
  });
  if (asks.length)
    throw new Error(
      `${asks.join("\n")}\nIf nothing was renamed, take the old away first: put the new back out of tables.ts, run \`make new-migration\`, then add the new and run it again.`,
    );
}

function lastSchema(): Partial<Snapshot> {
  try {
    return JSON.parse(readFileSync(SCHEMA, "utf8")) as Partial<Snapshot>;
  } catch {
    throw new Error(`migrations/schema.json can't be read: a merge left its marks in it. ${MERGED}`);
  }
}

/** What the tables.ts files say, and the SQL that takes the newest migration's tables there. */
async function difference(renames: string[] = []): Promise<{ schema: string; statements: string[] }> {
  const { generateDrizzleJson, generateMigration } = (await import("drizzle-kit/api")) as unknown as Kit;
  const tables: Record<string, unknown> = {};
  const backend = new URL("../", import.meta.url);
  for (const file of globSync("modules/*/tables.ts", { cwd: backend }).sort()) {
    const found = (await import(new URL(file, backend).href)) as Record<string, unknown>;
    for (const [name, value] of Object.entries(found)) tables[`${file}:${name}`] = value;
  }
  const none = "00000000-0000-0000-0000-000000000000";
  const empty = generateDrizzleJson({}, none, undefined, "snake_case");
  const after = { ...generateDrizzleJson(tables, none, undefined, "snake_case"), id: none };
  const schema = `${JSON.stringify(sorted(after), null, 1)}\n`;
  if (renames[0] === "merged") return { schema, statements: [] };
  const before = { ...empty, ...lastSchema() };
  const renamed = rename(before, after, renames);
  sure(before, after);
  const changes = await generateMigration(before, after);
  return { schema, statements: [...renamed, ...inOrder(before, withValues(changes))] };
}
/** Refuse a required column with no value for the rows that are there: an empty database takes it, the live one stops. */
function withValues(statements: string[]): string[] {
  const bare = /^ALTER TABLE "(\w+)" ADD COLUMN "(\w+)" (?!.*\b(?:DEFAULT|GENERATED)\b).*\bNOT NULL\b/s;
  const found = statements.flatMap((each) => bare.exec(each) ?? []).filter((_, at) => at % 3 > 0);
  if (found.length)
    throw new Error(
      `${found[0]}.${found[1]} is required, and the rows that are there already have nothing in it: the release would stop. Fix: give it a default, or leave \`.notNull()\` off now, fill it in the next migration (EMPTY=1), and require it after that.`,
    );
  return statements;
}
/** drizzle-kit's statements in an order that runs: a policy goes before the column it reads, a link goes before the key it
 * needs and comes after it, and what goes with a dropped table anyway (its policies, the links to it) isn't dropped once
 * more. A column that changes its type says how its values are read. */
function inOrder(before: Snapshot, changes: string[]): string[] {
  const gone = changes.flatMap((each) => /^DROP TABLE "(\w+)"/.exec(each)?.[1] ?? []);
  const links = Object.values(before.tables).flatMap((table) => Object.entries(table.foreignKeys));
  const dead = links.filter(([, link]) => gone.includes(link.tableTo)).map(([name]) => name);
  const policy = (each: string) => /^DROP POLICY "\w+" ON "(\w+)"/.exec(each)?.[1];
  const link = (each: string) => /^ALTER TABLE "\w+" DROP CONSTRAINT "(\w+)"/.exec(each)?.[1];
  const typed = /^(ALTER TABLE "\w+" ALTER COLUMN ("\w+") SET DATA TYPE ((?:(?! USING )[^;])+));?$/;
  const cast = changes.map((each) => each.replace(typed, "$1 USING $2::$3;")); // or Postgres won't read text as a number
  const left = cast.filter((each) => !gone.includes(policy(each) ?? "") && !dead.includes(link(each) ?? ""));
  const names = links.map(([name]) => name);
  const turn = (each: string) =>
    policy(each) ? 0 : names.includes(link(each) ?? "") ? 1 : /^ALTER TABLE .* ADD CONSTRAINT .* FOREIGN KEY/.test(each) ? 3 : 2;
  return left.toSorted((a, b) => turn(a) - turn(b));
}
/** What keeps organisations apart in the database. The first migration has it, or the one that brings organisations to an
 * app that had none: then the tables that are there already are opened to the role too. */
const ORGANISATIONS = `\
-- The role the app is while it works for one organisation (modules/core/db.ts). It owns no table, so row level security
-- holds it to that organisation's rows.
do $$ begin
  create role app_scoped nologin;
exception when duplicate_object or unique_violation then null; -- another database of this server made it
end $$;
do $$ begin execute format('grant app_scoped to %I', current_user); end $$;
grant usage on schema public to app_scoped;
alter default privileges in schema public grant select, insert, update, delete on tables to app_scoped;

-- The organisation in scope. With none it stops, so a forgotten scope never looks like an empty list.
create function app_organisation() returns bigint language plpgsql stable as $$
begin
  if coalesce(current_setting('app.organisation', true), '') = '' then
    raise exception 'No organisation is in scope. Fix: work inside scoped(...), or write organisationId out inside unscoped(...).';
  end if;
  return current_setting('app.organisation')::bigint;
end $$;
grant select, insert, update, delete on all tables in schema public to app_scoped;
revoke all on sessions, sign_in_failures from app_scoped;
`;
/** A table that is there gets its organisation: a row of it has none in scope, so somebody has to say which. */
function withOrganisations(statements: string[]): string[] {
  const column = /^ALTER TABLE ("\w+") ADD COLUMN ("\w+") (\w+) DEFAULT app_organisation\(\) NOT NULL/;
  const filled = statements.map((each) => {
    const [, table, name, type] = column.exec(each) ?? [];
    if (!table) return each;
    return `ALTER TABLE ${table} ADD COLUMN ${name} ${type};
-- To write: the organisation that the rows already in ${table} belong to. Ask the owner. Left like this, it stops where there are rows.
UPDATE ${table} SET ${name} = null;
ALTER TABLE ${table} ALTER COLUMN ${name} SET DEFAULT app_organisation(), ALTER COLUMN ${name} SET NOT NULL;`;
  });
  const has = (name: string) => readFileSync(new URL(name, FOLDER), "utf8").includes("function app_organisation(");
  const known = names().length === 0 || names().some(has);
  return known || !filled.some((each) => each.includes("app_organisation()")) ? filled : [ORGANISATIONS, ...filled];
}
/** What the SQL is about, for the file's name: the tables it makes or takes away, the columns, or else its indexes. */
function about(statements: string[]): string {
  const names = (of: RegExp) => statements.flatMap((each) => of.exec(each)?.[1] ?? []);
  const tables = names(/^(?:(?:CREATE|DROP) TABLE|ALTER TABLE "\w+" \w+ COLUMN) "(\w+)"/);
  const named = tables.length > 0 ? tables : names(/^(?:CREATE(?: UNIQUE)?|DROP) INDEX "(\w+)"/);
  return [...new Set(named)].join("_").slice(0, 40).replace(/_+$/, "") || "change";
}
const sorted = (value: unknown): unknown =>
  value === null || typeof value !== "object" || Array.isArray(value)
    ? value
    : Object.fromEntries(
        Object.entries(value)
          .sort(([a], [b]) => (a < b ? -1 : 1))
          .map(([key, each]) => [key, sorted(each)]),
      );

async function main([what, name = "", ...renames]: string[]): Promise<void> {
  if (what === undefined) {
    const { loadModules } = await import("#config/modules.ts");
    const { prepareQueues } = await import("#modules/core/jobs.ts");
    await loadModules();
    const ran = await migrateDatabase(settings.databaseUrl, { after: prepareQueues });
    console.log(ran.length ? `Ran ${ran.join(", ")}.` : "The database is up to date.");
    return;
  }
  const number = String(Number(names().at(-1)?.slice(0, 4) ?? 0) + 1).padStart(4, "0");
  if (what === "--empty") {
    const file = `${number}_${name}_by_hand.sql`;
    writeFileSync(
      new URL(file, FOLDER),
      "-- Write the SQL here. Rows that are there already must come out right too: test it with `migrated` (tests/setup.ts).\n",
    );
    console.log(`backend/migrations/${file}`);
    return;
  }
  const { schema, statements: changes } = await difference(renames);
  const statements = withOrganisations(changes);
  if (what === "--check") {
    if (statements.length)
      throw new Error(
        `A tables.ts changed and no migration has it:\n${statements.join("\n")}\nFix: make new-migration MODULE=... ${MERGED}`,
      );
    if (schema !== readFileSync(SCHEMA, "utf8"))
      throw new Error("migrations/schema.json isn't what the tables.ts files say. Fix: make new-migration MODULE=...");
  } else if (what === "--new" || what === "--dry") {
    const file = `${number}_${name}_${about(statements)}.sql`;
    const text = `${statements.join("\n").replaceAll("--> statement-breakpoint", "").trim()}\n`;
    if (what === "--dry") {
      console.log(JSON.stringify(statements.length ? { file: `backend/migrations/${file}`, text } : {}));
      return;
    }
    writeFileSync(SCHEMA, schema);
    if (statements.length) {
      writeFileSync(new URL(file, FOLDER), text);
      console.log(`backend/migrations/${file}`);
    }
  } else throw new Error(`There is no ${what}: see the top of backend/config/migrate.ts.`);
}

if (import.meta.main) {
  try {
    await main(process.argv.slice(2));
    process.exit(0);
  } catch (error) {
    console.error((error as Error).message);
    process.exit(1);
  }
}
