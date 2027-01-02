# ruff: noqa: E501, E741
"""Code the node-react pack's checks must catch, and code they must leave alone: each case is one file of a rendered
repo with an append-only `signed_agreements` table in `orders` (tests/pack/test_node_pack.py)."""

CORE = 'import { type Db, log, now, scoped } from "#modules/core/api.ts";\n'
TABLE = """import { bigint, pgTable, text } from "drizzle-orm/pg-core";
import { id, inOrganisation, organisationId, sameOrganisation, organisations } from "#modules/core/api.ts";
"""
DRIZZLE = 'import { sql } from "drizzle-orm";\n'
SIGNED = 'import { signedAgreements } from "./tables.ts";\n'
O, R, P = "backend/modules/orders/", "backend/modules/reports/", "backend/modules/payments/"

# name: (rule, path, text). One file each, so what a run says about the file is what it says about the case.
BROKEN: dict[str, tuple[str, str, str]] = {
    # R-TENANT
    "a table with no organisation": ("R-TENANT", P + "tables.ts", TABLE + 'export const refunds = pgTable("refunds", { id: id(), note: text() });\n'),
    "a table with its column and no policy": (
        "R-TENANT", "backend/modules/stock/tables.ts",
        TABLE + 'export const stock = pgTable("stock", { id: id(), organisationId: organisationId() });\n',
    ),
    "a plain link between two organisations' tables": (
        "R-TENANT", R + "tables.ts",
        TABLE + 'export const reports = pgTable("reports", { id: id(), organisationId: organisationId() }, (t) => [...inOrganisation(t)]);\n'
        'export const lines = pgTable("lines", { id: id(), organisationId: organisationId(), reportId: bigint({ mode: "number" }).references(() => reports.id) }, (t) => [...inOrganisation(t)]);\n',
    ),
    "a plain link made with foreignKey": (
        "R-TENANT", "backend/modules/links/tables.ts",
        'import { bigint, foreignKey, pgTable } from "drizzle-orm/pg-core";\nimport { id, inOrganisation, organisationId } from "#modules/core/api.ts";\n' + SIGNED.replace("./", "#modules/orders/")
        + 'export const links = pgTable("links", { id: id(), organisationId: organisationId(), toId: bigint({ mode: "number" }) }, (t) => [...inOrganisation(t), foreignKey({ columns: [t.toId], foreignColumns: [signedAgreements.id] })]);\n',
    ),
    "a second policy that opens the table": (
        "R-TENANT", "backend/modules/seen/tables.ts",
        DRIZZLE + 'import { pgPolicy, pgTable } from "drizzle-orm/pg-core";\nimport { id, inOrganisation, organisationId } from "#modules/core/api.ts";\n'
        'export const seen = pgTable("seen", { id: id(), organisationId: organisationId() }, (t) => [...inOrganisation(t), pgPolicy("staff", { using: sql`true` })]);\n',
    ),
    "a second policy in SQL": ("R-TENANT", "backend/migrations/0908_policy.sql", 'create policy "staff" on "signed_agreements" for select using (true);\n'),
    "a connection of its own": ("R-TENANT", O + "a1.ts", 'import pg from "pg";\nexport const pool = new pg.Pool();\n'),
    "another role set by hand": ("R-TENANT", O + "a2.ts", CORE + DRIZZLE + "export const f = (db: Db) => db.execute(sql`set local role app_owner`);\n"),
    "another organisation set by hand": ("R-TENANT", O + "a3.ts", CORE + DRIZZLE + "export const f = (db: Db, n: number) => db.execute(sql`select set_config('app.organisation', ${n}, true)`);\n"),
    "row level security switched off": ("R-TENANT", "backend/migrations/0901_off.sql", 'alter table "signed_agreements" disable row level security;\n'),
    "a policy dropped": ("R-TENANT", "backend/migrations/0902_drop.sql", 'drop policy "in_organisation" on "signed_agreements";\n'),
    "a view that runs as its owner": ("R-TENANT", "backend/migrations/0903_view.sql", "create view all_agreements as select * from signed_agreements;\n"),
    # R-APPEND
    "an update": ("R-APPEND", O + "b1.ts", CORE + SIGNED + 'export const f = (db: Db) => db.update(signedAgreements).set({ text: "x" });\n'),
    "a delete": ("R-APPEND", O + "b2.ts", CORE + SIGNED + "export const f = (db: Db) => db.delete(signedAgreements);\n"),
    "an upsert": ("R-APPEND", O + "b3.ts", CORE + SIGNED + 'export const f = (db: Db) => db.insert(signedAgreements).values({ orderId: 1, text: "" }).onConflictDoUpdate({ target: signedAgreements.id, set: { text: "" } });\n'),
    "an update in SQL": ("R-APPEND", O + "b4.ts", CORE + DRIZZLE + "export const f = (db: Db) => db.execute(sql`update signed_agreements set text = ''`);\n"),
    "an update in SQL by the table's name in code": ("R-APPEND", O + "b5.ts", CORE + DRIZZLE + SIGNED + "export const f = (db: Db) => db.execute(sql`update ${signedAgreements} set text = ''`);\n"),
    "an update by an imported other name": ("R-APPEND", O + "b6.ts", CORE + 'import { signedAgreements as s } from "./tables.ts";\nexport const f = (db: Db) => db.update(s).set({ text: "" });\n'),
    "an update by a whole-module import": ("R-APPEND", O + "b7.ts", CORE + 'import * as tables from "./tables.ts";\nexport const f = (db: Db) => db.update(tables.signedAgreements).set({ text: "" });\n'),
    "its trigger switched off": ("R-APPEND", "backend/migrations/0904_trigger.sql", "alter table signed_agreements disable trigger all;\n"),
    "its rows deleted by a migration": ("R-APPEND", "backend/migrations/0905_delete.sql", "delete from signed_agreements where id = 1;\n"),
    # R-LOGS
    "a caught error without its stack": ("R-LOGS", O + "c1.ts", CORE + 'export function f() {\n  try {\n    JSON.parse("");\n  } catch (error) {\n    log.error("It failed: " + String(error));\n  }\n}\n'),
    "a caught promise without its stack": ("R-LOGS", O + "c2.ts", CORE + 'export const f = (p: Promise<void>) => p.catch(() => {\n  log.warn({ orderId: 1 }, "no");\n});\n'),
    "a request's own log": ("R-LOGS", O + "c3.ts", 'export function f(request: { log: { error: (s: string) => void } }) {\n  try {\n    JSON.parse("");\n  } catch {\n    request.log.error("no");\n  }\n}\n'),
    # R-PII
    "an email in a log line": ("R-PII", O + "d1.ts", CORE + 'export const f = (user: { email: string }) => log.info({ email: user.email }, "signed in");\n'),
    "an email in the message": ("R-PII", O + "d2.ts", CORE + "export const f = (user: { email: string }) => log.info(`signed in ${user.email}`);\n"),
    "a whole person": ("R-PII", O + "d3.ts", CORE + 'export const f = (user: { id: number }) => log.info({ user }, "signed in");\n'),
    "a request's body": ("R-PII", O + "d4.ts", CORE + 'export const f = (request: { body: unknown }) => log.info({ body: request.body }, "got");\n'),
    "a list of names": ("R-PII", O + "d7.ts", CORE + 'export const f = (users: { firstName: string }[]) => log.info({ to: users.map((u) => u.firstName) }, "sent");\n'),
    "names joined up": ("R-PII", O + "d8.ts", CORE + 'export const f = (users: { firstName: string }[]) => log.info(`sent to ${users.map((u) => u.firstName).join(", ")}`);\n'),
    "the first one's name": ("R-PII", O + "d9.ts", CORE + 'export const f = (users: { firstName: string }[]) => log.info({ to: users[0]?.firstName }, "sent");\n'),
    "a real-looking email in a test": ("R-PII", O + "tests/d5.test.ts", 'export const person = { email: "jane.smith@gmail.com" };\n'),
    "a real-looking phone number in a test": ("R-PII", O + "tests/d6.test.ts", 'export const person = { phone: "+44 7911 123456" };\n'),
    # R-LAYERS
    "a higher module": ("R-LAYERS", P + "e1.ts", 'import * as orders from "#modules/orders/api.ts";\nexport const f = orders;\n'),
    "another module's inside": ("R-LAYERS", O + "e2.ts", 'import * as tables from "#modules/payments/tables.ts";\nexport const f = tables;\n'),
    "another module's inside by a relative path": ("R-LAYERS", O + "e3.ts", 'import * as tables from "../payments/tables.ts";\nexport const f = tables;\n'),
    "another module's inside, imported when it runs": ("R-LAYERS", O + "e4.ts", 'export const f = () => import("#modules/payments/tables.ts");\n'),
    "another module's inside, given on": ("R-LAYERS", O + "e5.ts", 'export * from "#modules/payments/tables.ts";\n'),
    "a type of a higher module": ("R-LAYERS", P + "e6.ts", 'import type * as orders from "#modules/orders/api.ts";\nexport type F = typeof orders;\n'),
    # R-PURE
    "a clock in the logic": ("R-PURE", O + "f1/logic.ts", 'import { now } from "#modules/core/api.ts";\nexport const late = () => now().getTime() > 0;\n'),
    "the database in the logic": ("R-PURE", O + "f2/logic.ts", CORE.replace("log, now, scoped", "scoped") + "export const f = (db: Db) => [db, scoped];\n"),
    "chance in the logic": ("R-PURE", O + "f4/logic.ts", 'import { createHash, randomUUID } from "node:crypto";\nexport const f = () => createHash("sha256").update(randomUUID()).digest("hex");\n'),
    "the global's chance in the logic": ("R-PURE", O + "f5/logic.ts", "export const f = () => crypto.randomUUID();\n"),
    "the network in the logic": ("R-PURE", O + "f3/logic.ts", 'export const f = () => fetch("https://example.test");\n'),
    # R-CLOCK, R-ENV
    "the clock outside core": ("R-CLOCK", O + "g1.ts", "export const f = () => Date.now();\n"),
    "a new date": ("R-CLOCK", O + "g2.ts", "export const f = () => new Date();\n"),
    "the environment": ("R-ENV", O + "g3.ts", 'export const f = process.env["KEY"];\n'),
    "the environment taken apart": ("R-ENV", O + "g4.ts", "export const { env } = process;\n"),
    "the environment imported": ("R-ENV", O + "g5.ts", 'import { env } from "node:process";\nexport const f = env;\n'),
    # R-SAST
    "SQL put together from text": ("R-SAST", O + "h1.ts", 'import type pg from "pg";\nexport const f = (c: pg.Client, name: string) => c.query(`select * from t where name = \'${name}\'`);\n'),
    "SQL added up": ("R-SAST", O + "h2.ts", CORE + 'export const f = (db: Db, name: string) => db.execute("select * from t where name = " + name);\n'),
    "raw SQL from a value": ("R-SAST", O + "h3.ts", DRIZZLE + "export const f = (name: string) => sql`select * from t order by ${sql.raw(name)}`;\n"),
    "SQL kept under a name": ("R-SAST", O + "h10.ts", CORE + "export const f = (db: Db, name: string) => {\n  const q = `select * from t where name = '${name}'`;\n  return db.execute(q);\n};\n"),
    "SQL made longer": ("R-SAST", O + "h11.ts", CORE + "export const f = (db: Db, name: string) => {\n  let q = \"select * from t where true\";\n  q += ` and name = '${name}'`;\n  return db.execute(q);\n};\n"),
    "SQL joined up": ("R-SAST", O + "h12.ts", CORE + 'export const f = (db: Db, name: string) => db.execute(["select * from t where name = \'", name, "\'"].join(""));\n'),
    "raw SQL under another name": ("R-SAST", O + "h13.ts", 'import { sql as s } from "drizzle-orm";\nexport const f = (name: string) => s.raw(`select * from t where name = \'${name}\'`);\n'),
    "a shell": ("R-SAST", O + "h4.ts", 'import { exec } from "node:child_process";\nexport const f = (name: string) => exec(`ls ${name}`);\n'),
    "a shell by an option": ("R-SAST", O + "h5.ts", 'import { spawn } from "node:child_process";\nexport const f = (name: string) => spawn("ls", [name], { shell: true });\n'),
    "code from text": ("R-SAST", O + "h6.ts", "export const f = (text: string): unknown => eval(text);\n"),
    "a weak hash": ("R-SAST", O + "h7.ts", 'import { createHash } from "node:crypto";\nexport const f = (text: string) => createHash("md5").update(text).digest("hex");\n'),
    "a certificate not looked at": ("R-SAST", O + "h8.ts", "export const options = { ssl: { rejectUnauthorized: false } };\n"),
    "a token anyone can guess": ("R-SAST", O + "h9.ts", 'export function f() {\n  const resetToken = Math.random().toString(36);\n  return resetToken;\n}\n'),
    # Organisations kept apart while a request is answered (R137)
    "a route that reads across organisations": ("R-ROLES", O + "l1/endpoint.ts", 'import type { Routes } from "#modules/core/api.ts";\nexport const routes: Routes = async (app) => {\n  app.get("/x", { config: { across: true }, schema: { operationId: "l1" } }, async () => ({}));\n};\n'),
    "and one that says why first": ("R-ROLES", O + "l4/endpoint.ts", 'import type { Routes } from "#modules/core/api.ts";\nexport const routes: Routes = async (app) => {\n  app.get("/x", { config: { /* the head office */ across: true }, schema: { operationId: "l4" } }, async () => ({}));\n};\n'),
    "and one with the key in quotes": ("R-ROLES", O + "l5/endpoint.ts", 'import type { Routes } from "#modules/core/api.ts";\nexport const routes: Routes = async (app) => {\n  app.get("/x", { config: { "across": true }, schema: { operationId: "l5" } }, async () => ({}));\n};\n'),
    "Rekha's own way out of it": ("R-TENANT", O + "l2.ts", 'export { wholeProduct as everyone } from "#modules/core/api.ts";\n'),
    # R-TODO, R-NEVER-1
    "a note to do it later": ("R-TODO", O + "i1.ts", "// TODO: later\nexport const f = 1;\n"),
    "the payment provider outside payments": ("R-NEVER-1", O + "i2.ts", 'import * as provider from "payment_provider";\nexport const f = provider;\n'),
    # R-TESTS
    "a test switched off": ("R-TESTS", O + "tests/j1.test.ts", 'import { expect, test } from "vitest";\ntest.skip("x", () => {\n  expect(1).toBe(1);\n});\n'),
    "a test that skips itself": ("R-TESTS", O + "tests/j3.test.ts", 'import { expect, test } from "vitest";\ntest("x", ({ skip }) => {\n  skip();\n  expect(1).toBe(2);\n});\n'),
    "a test skipped by an option": ("R-TESTS", O + "tests/j4.test.ts", 'import { expect, test } from "vitest";\ntest("x", { skip: true }, () => {\n  expect(1).toBe(2);\n});\n'),
    "only one test run": ("R-TESTS", O + "tests/j2.test.ts", 'import { expect, test } from "vitest";\ntest.only("x", () => {\n  expect(1).toBe(1);\n});\n'),
}  # fmt: skip

FINE: dict[str, tuple[str, str]] = {
    "a scoped table and a link to it": (
        P + "tables.ts",
        TABLE + 'export const bills = pgTable("bills", { id: id(), organisationId: organisationId(), orderId: bigint({ mode: "number" }).notNull() }, (t) => [...inOrganisation(t)]);\n'
        'export const parts = pgTable("parts", { id: id(), organisationId: organisationId(), billId: bigint({ mode: "number" }).notNull(), of: bigint({ mode: "number" }).references(() => organisations.id) }, (t) => [...inOrganisation(t), sameOrganisation(t, t.billId, bills)]);\n',
    ),
    "a new agreement and a read of them": (O + "k1.ts", CORE + SIGNED + 'export const add = (db: Db) => db.insert(signedAgreements).values({ orderId: 1, text: "" }).onConflictDoNothing();\nexport const all = (db: Db) => db.select().from(signedAgreements);\n'),
    "a column more on the append-only table": ("backend/migrations/0906_more.sql", 'alter table "signed_agreements" add column "place" text;\n'),
    "a view that runs as who asks": ("backend/migrations/0907_view.sql", "create view agreements_seen with (security_invoker = true) as select id from signed_agreements;\n"),
    "a caught error with its stack": (O + "k2.ts", CORE + 'export function f(orderId: number) {\n  try {\n    JSON.parse("");\n  } catch (error) {\n    log.error({ err: error, orderId }, "It failed");\n  }\n}\n'),
    "an error logged where nothing was caught": (O + "k3.ts", CORE + 'export const f = (orderId: number) => {\n  log.error({ orderId }, "No such order");\n};\n'),
    "ids in a log line": (O + "k4.ts", CORE + 'export const f = (user: { id: number }, order: { id: number }) => log.info({ userId: user.id, orderId: order.id }, "placed");\n'),
    "how many people": (O + "k12.ts", CORE + 'export const f = (users: { email: string }[]) => log.info({ sent: users.filter((u) => u.email).length }, "sent");\n'),
    "a sentence with the word across": (O + "l3.ts", 'export const f = "up, across: down, across";\n'),
    "a size named across": (O + "l6.ts", 'export const size = (across: number, down: number) => ({ across, down, as: `${across} mm` });\n'),
    "a comment on it": (O + "l7.ts", "// `{ across: true }` is for the owner to decide\nexport const g = 1;\n"),
    "an answer that says open": (O + "k13/endpoint.ts", 'import type { Routes } from "#modules/core/api.ts";\nexport const routes: Routes = async (app) => {\n  app.get("/x", { schema: { operationId: "k13" } }, async () => ({ open: true }));\n};\n'),
    "a sentence that sounds like SQL": (O + "k14.ts", "export const f = (name: string, shop: string) => `Select ${name} from the list, or update ${shop} and set '${name}'`;\n"),
    "a test about a skip": (O + "tests/k15.test.ts", 'import { expect, test } from "vitest";\ntest("skip: a page", () => {\n  const page = { skip: 10, only: 1 };\n  expect(page.skip).toBe(10);\n});\n'),
    "made-up people in a test": (O + "tests/k5.test.ts", 'import { expect, test } from "vitest";\ntest("x", () => {\n  expect({ email: "jane@example.test", phone: "+15555550100" }).toBeTruthy();\n});\n'),
    "a lower module's api": (O + "k6.ts", 'import * as payments from "#modules/payments/api.ts";\nexport const f = payments;\n'),
    "values in SQL": (O + "k7.ts", CORE + DRIZZLE + "export const f = (db: Db, name: string) => db.execute(sql`select ${name}::text`);\n"),
    "a date from a value": (O + "k8.ts", CORE + "export const f = (text: string) => [new Date(text), new Date(now().getTime() + 1), scoped];\n"),
    "a program with its arguments": (O + "k9.ts", 'import { execFile } from "node:child_process";\nexport const f = (name: string) => execFile("ls", [name]);\n'),
    "a signature in the logic": (O + "k11/logic.ts", 'import { createHmac } from "node:crypto";\nexport const sign = (key: string, text: string): string => createHmac("sha256", key).update(text).digest("hex");\n'),
    "pure logic": (O + "k10/logic.ts", "export const total = (prices: number[]): number => prices.reduce((sum, price) => sum + price, 0);\n"),
    "a strong hash and a random token": (O + "k11.ts", 'import { createHash, randomBytes } from "node:crypto";\nexport const f = (text: string) => createHash("sha256").update(text).digest("hex");\nexport const token = () => randomBytes(32).toString("hex");\n'),
}  # fmt: skip
