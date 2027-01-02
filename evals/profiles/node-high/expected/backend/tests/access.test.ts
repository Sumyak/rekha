/** Who gets in, over every route there is: a route that forgets to say who may call it is closed. Written by Rekha. */
import { readdirSync, readFileSync } from "node:fs";

import { expect, test } from "vitest";

import { buildApp } from "#config/app.ts";
import { requireRole, ROLES } from "#modules/accounts/api.ts";
import { organisations, scoped, unscoped } from "#modules/core/api.ts";
import { client, clientAs, organisation } from "#tests/setup.ts";

/** The routes the owner opened to everyone. Another one needs a decision (docs/decisions/README.md). */
const OPEN = [
  "GET /_auth/auth/session",
  "GET /_auth/config",
  "GET /api/health",
  "GET /api/health/jobs",
  "GET /api/openapi.json",
  "DELETE /_auth/auth/session",
  "POST /_auth/auth/login",
];

const app = await buildApp();
const routes = app.allRoutes.filter(({ method }) => method !== "HEAD" && method !== "OPTIONS");
const address = (url: string) => url.replace(/:\w+/g, "1");

test("only these routes are open", () => {
  const open = routes.filter(({ open }) => open).map(({ method, url }) => `${method} ${url}`);
  expect(open.sort()).toEqual([...OPEN].sort());
});

test("every other route refuses somebody who isn't signed in", async () => {
  for (const { method, url, open } of routes) {
    if (open) continue;
    const { status } = await client()[method.toLowerCase() as "get"](address(url));
    expect(status, `${method} ${url}`).toBe(401);
  }
});

test("and a role it isn't for", async () => {
  const own = await organisation();
  for (const role of ROLES) {
    const signedIn = await clientAs(role, own);
    for (const { method, url, open, roles } of routes) {
      if (open || roles.includes(role)) continue;
      const { status } = await signedIn[method.toLowerCase() as "get"](address(url));
      expect(status, `${method} ${url} as ${role}`).toBe(403);
    }
  }
});

test("a change needs the page's own token", async () => {
  const signedIn = await clientAs(ROLES[0], await organisation());
  const answer = await signedIn.post("/_auth/auth/login", {}, { headers: { "x-csrftoken": "another" } });
  expect(answer.status).toBe(422);
  const out = await signedIn.delete("/_auth/auth/session", undefined, { headers: { "x-csrftoken": "another" } });
  expect(out).toMatchObject({ status: 403, body: { detail: "This page is too old. Reload it and try again." } });
});

test("a route reads across organisations only with the owner's decision", () => {
  const folder = new URL("../../docs/decisions/", import.meta.url);
  const said = readdirSync(folder).map((name) => (/^\d/.test(name) ? readFileSync(new URL(name, folder), "utf8") : ""));
  for (const { url, across } of routes) {
    if (!across) continue;
    const yes = `reads across organisations: \`${across}\``;
    expect(
      said.some((text) => text.includes(yes)),
      `${url}: no decision says "${yes}" (docs/decisions/README.md)`,
    ).toBe(true);
  }
});

test("whoever is signed in opens their own organisation only, however the code goes there", async () => {
  const [ours, theirs] = [await organisation("Ours"), await organisation("Theirs")];
  const names = (open: typeof unscoped = unscoped) => open("a test", (db) => db.select().from(organisations));
  const ways = {
    own: () => scoped(ours, (db) => db.select().from(organisations)),
    everyones: () => names(),
    another: () => scoped(theirs, (db) => db.select().from(organisations)),
    inTurn: async () => {
      const found = [];
      for (const id of [ours, theirs]) found.push(...(await scoped(id, (db) => db.select().from(organisations))));
      return found;
    },
  };
  const made = await buildApp(async (app) => {
    for (const [name, way] of Object.entries(ways)) {
      app.post(`/${name}`, { config: requireRole(ROLES[0]) }, way);
      app.post(`/across/${name}`, { config: { ...requireRole(ROLES[0]), across: true } }, way);
      app.post(`/open/${name}`, { config: { open: true } }, way);
    }
  });
  const signedIn = await clientAs(ROLES[0], ours, made);
  const answers = async (where: string) => {
    const all = Object.keys(ways).map((name) => signedIn.post(`/made/${where}${name}`, { a: "body" }));
    return (await Promise.all(all)).map(({ status, body }) => (status === 200 ? (body as unknown[]).length : status));
  };
  expect(await answers("")).toEqual([1, 500, 500, 500]);
  expect(await answers("across/")).toEqual([1, 2, 1, 2]);
  expect(await answers("open/")).toEqual([1, 2, 1, 2]); // nobody to hold it to: the owner opened it
  expect(await names()).toHaveLength(2); // and nothing is left behind for what runs next
});
