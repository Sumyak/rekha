/** Who gets in, over every route there is: a route that forgets to say who may call it is closed. Written by Rekha. */
import { expect, test } from "vitest";

import { buildApp } from "#config/app.ts";
import { ROLES } from "#modules/accounts/api.ts";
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
